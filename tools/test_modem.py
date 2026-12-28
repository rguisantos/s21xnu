#!/usr/bin/env python3
"""Modem stage 1 host tests: the reader of patch 0280 and the radio partition read of 0281 against a made-up disk, PMU and
ECT. Compiles the kernel's own source and checks that it has no way to write. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')

C = r'''
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uintptr_t vm_offset_t;
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define UFS_BLOCK 4096u
#define BOUNCE_SIZE (1u << 20)
#define DMA_BOUNCE 0
#define lck_mtx_lock(l) (assert(!locked), locked = 1)
#define lck_mtx_unlock(l) (assert(locked), locked = 0)
static int locked, fail_at = -1, reads;
static char logs[8000];
static struct { vm_offset_t dma; bool ready; uint64_t first_block, nblocks; } su;
static uint8_t bounce[BOUNCE_SIZE], *disk;
#define DISK_BLOCKS 4096u
static int ufs_read_blocks(uint64_t lba, uint32_t n)
{
	assert(locked && n && n <= BOUNCE_SIZE / UFS_BLOCK && lba + n <= DISK_BLOCKS);
	if (reads++ == fail_at) { return EIO; }
	memcpy(bounce, disk + lba * UFS_BLOCK, (size_t)n * UFS_BLOCK);
	return 0;
}
#include "radio.c"
static void cp_log(const char *f, ...) { va_list a; size_t n = strlen(logs); char b[190]; va_start(a, f);
	int l = vsnprintf(b, sizeof(b), f, a); va_end(a); assert(l < (int)sizeof(b)); assert(!strncmp(b, "cp:", 3));
	snprintf(logs + n, sizeof(logs) - n, "%s\n", b); }
static void cp_wait(unsigned ms) { assert(ms && !locked); }
static uint32_t crc32(uint32_t c, const void *p, size_t n)
{
	const uint8_t *b = p; c = ~c;
	while (n--) { c ^= *b++; for (int i = 0; i < 8; i++) { c = c >> 1 ^ (0xEDB88320u & -(c & 1)); } }
	return ~c;
}
#include "modem.c"

static void w32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) { p[i] = (uint8_t)(v >> 8 * i); } }
#define RADIO 1000u
#define RBLOCKS 600u
static void gpt(int i, const char *name, uint64_t a, uint64_t b)
{
	uint8_t *e = disk + 2 * UFS_BLOCK + i * 128;
	memset(e, 0, 128); memcpy(e + 32, &a, 8); memcpy(e + 40, &b, 8);
	for (int k = 0; name[k]; k++) { e[56 + 2 * k] = (uint8_t)name[k]; }
}
static void part(int i, const char *n, uint32_t off, uint32_t dst, uint32_t size, int crc)
{
	uint8_t *r = disk + RADIO * UFS_BLOCK, *t = r + i * 32;
	memset(t, 0, 32); strcpy((char *)t, n); w32(t + 12, off); w32(t + 16, dst); w32(t + 20, size);
	w32(t + 24, crc ? crc32(0, r + off, size) : 0);
}
static uint32_t str(uint8_t *e, uint32_t at, const char *s)
{
	uint32_t n = (uint32_t)strlen(s);
	w32(e + at, n); strcpy((char *)e + at + 4, s);
	return at + 4 + ((n + 4) & ~3u);
}
static uint32_t domain(uint8_t *e, uint32_t at, uint32_t mode, const uint32_t *lv, uint32_t n)
{
	w32(e + at + 16, mode); w32(e + at + 20, 2); w32(e + at + 24, n);
	at += 28;
	if (mode == 1) { at = str(e, at, "CLK_A"); at = str(e, at, "CLKLONG"); } else { at += 8; }
	for (uint32_t i = 0; i < n; i++) { w32(e + at + 8 * i, lv[i]); }
	return at + 8 * n;
}
static int has(const char *s) { return strstr(logs, s) != NULL; }

int main(void)
{
	static uint8_t buf[CP_CHUNK], one[UFS_BLOCK * 2];
	static uint32_t pmu[0x1000], chip[0x400];
	uint64_t total = 0;
	disk = malloc((size_t)DISK_BLOCKS * UFS_BLOCK);
	for (uint32_t i = 0; i < DISK_BLOCKS * UFS_BLOCK; i++) { disk[i] = (uint8_t)(i * 2654435761u >> 24); }
	su.dma = (vm_offset_t)bounce; su.first_block = 77; su.nblocks = 5;
	/* not before the disk is up */
	assert(sweet_ufs_radio_read(0, one, 1, &total) == EINVAL);
	su.ready = true;
	uint8_t *h = disk + UFS_BLOCK;
	uint64_t el = 2;
	memcpy(h, "EFI PART", 8); memcpy(h + 72, &el, 8); w32(h + 80, 64); w32(h + 84, 128);
	memset(disk + 2 * UFS_BLOCK, 0, 64 * 128);
	gpt(0, "efs", 10, 20); gpt(1, "radio2", 30, 40); gpt(2, "radi", 41, 42); gpt(3, "userdata", 2000, 3000);
	assert(sweet_ufs_radio_read(0, one, 1, &total) == ENOENT);      /* no name that merely starts like it */
	gpt(4, "radio", RADIO, RADIO + RBLOCKS - 1);
	assert(sweet_ufs_radio_read(3, one, 2, &total) == 0 && total == RBLOCKS);
	assert(!memcmp(one, disk + (RADIO + 3) * UFS_BLOCK, sizeof(one)));
	/* never past either end */
	assert(sweet_ufs_radio_read(RBLOCKS - 1, one, 1, NULL) == 0);
	assert(sweet_ufs_radio_read(RBLOCKS - 1, one, 2, NULL) == EINVAL);
	assert(sweet_ufs_radio_read(RBLOCKS, one, 1, NULL) == EINVAL);
	assert(sweet_ufs_radio_read(UINT64_MAX, one, 2, NULL) == EINVAL);
	assert(sweet_ufs_radio_read(0, one, 0, NULL) == EINVAL && sweet_ufs_radio_read(0, one, 257, NULL) == EINVAL);
	for (int k = 0; k < 3; k++) { fail_at = reads + k; assert(sweet_ufs_radio_read(0, one, 1, NULL) == EIO && !locked); }
	fail_at = -1;
	assert(su.first_block == 77 && su.nblocks == 5);                /* the root stays where it was */

	/* the index: good, wrong, and outside */
	memset(disk + RADIO * UFS_BLOCK, 0, 512);
	part(1, "BOOT", 0x420, 0x40000000, 0x3b3c, 1);
	part(2, "MAIN", 0x3f60, 0x40010000, 0x9ddf5, 1);
	part(3, "VSS", 0xa1d60, 0x4d000000, 0x5474, 1);
	part(4, "NV", 0, 0x49a00000, 0x100000, 0);
	part(5, "INFO", RBLOCKS * UFS_BLOCK - 4, 0, 8, 0);
	w32(disk + RADIO * UFS_BLOCK + 5 * 32 + 24, 1);
	part(0, "TOC", 0, 0x40008000, 0x410, 0); w32(disk + RADIO * UFS_BLOCK + 28, 6);
	disk[RADIO * UFS_BLOCK + 0xa1d60 + 0x5473] ^= 1;
	cp_toc(buf);
	assert(has("600 blocks, TOC count 6") && has("part TOC off 0 to 40008000 size 410, no CRC"));
	assert(has("part BOOT off 420 to 40000000 size 3b3c") && has("part MAIN off 3f60 to 40010000 size 9ddf5"));
	char *m = strstr(logs, "part BOOT"), *v = strstr(logs, "part VSS");
	assert(strstr(m, " ok\n") < strstr(m, "part MAIN") && strstr(strstr(logs, "part MAIN"), " ok\n") < v && strstr(v, "WRONG"));
	assert(has("part NV off 0 to 49a00000 size 100000, no CRC") && has("part INFO") && has("outside the partition"));
	logs[0] = 0; fail_at = reads + 5; cp_toc(buf); fail_at = -1;
	assert(has("part BOOT read error 5") && !locked);
	logs[0] = 0; disk[RADIO * UFS_BLOCK] = 'X'; cp_toc(buf); assert(has("no TOC, error 0"));

	/* state */
	logs[0] = 0; chip[4] = 0x00100000; pmu[0x3904 / 4] = 1; pmu[0x3900 / 4] = 1;
	cp_state((vm_offset_t)chip, (vm_offset_t)pmu);
	assert(has("EVT1.0, power-up order known") && has("modem powered: conf 00000001 status 00000001"));
	logs[0] = 0; chip[4] = 0; pmu[0x3904 / 4] = 0; cp_state((vm_offset_t)chip, (vm_offset_t)pmu);
	assert(has("EVT0.0, power-up order NOT known, stop here") && has("modem off"));

	/* ECT */
	static const uint32_t mif[13] = { 421000, 546000, 676000, 845000, 1014000, 1352000, 1539000, 1716000, 2028000, 2288000, 2535000,
		2730000, 3172000 }, cp[3] = { 490000, 491000, 492000 }, cpu[2] = { 300000, 1599000 };
	static uint8_t ect[0x4000], cut[0x4000];
	uint32_t at = 16, D = 0x400;
	memcpy(ect, "PARA", 4); w32(ect + 12, 2);
	at = str(ect, at, "PLL"); w32(ect + at, 0x3000); at = str(ect, at + 4, "DVFS"); w32(ect + at, D);
	w32(ect + D, 3); w32(ect + D + 8, 4); at = D + 12;
	at = str(ect, at, "MIF"); w32(ect + at, 0x200); at = str(ect, at + 4, "INT"); w32(ect + at, 0xFFFFFFF0u);
	at = str(ect, at + 4, "CP_CPU"); w32(ect + at, 0x400); at = str(ect, at + 4, "CP"); w32(ect + at, 0x600);
	domain(ect, D + 0x200, 1, mif, 13); domain(ect, D + 0x400, 2, cpu, 2);
	uint32_t end = domain(ect, D + 0x600, 1, cp, 3);
	logs[0] = 0; cp_ect(ect, sizeof(ect));
	assert(has("clock MIF, 13 levels (MHz): 421 546 676 845 1014 1352 1539 1716 2028 2288 2535 2730 3172\n"));
	assert(has("clock CP_CPU, 2 levels (MHz): 300 1599\n") && has("clock CP, 3 levels (MHz): 490 491 492\n") && !has("INT"));
	/* cut anywhere, or with any word made huge, it must not read outside its copy (the sanitizer watches) */
	for (uint32_t s = 16; s <= end; s += 4) {
		uint8_t *x = malloc(s); memcpy(x, ect, s); logs[0] = 0; cp_ect(x, s); free(x);
	}
	for (uint32_t i = 4; i < end; i += 4) {
		for (int k = 0; k < 3; k++) {
			uint8_t *x = malloc(sizeof(cut)); memcpy(x, ect, sizeof(cut));
			w32(x + i, (uint32_t[]){ 0xFFFFFFFFu, 0xFFFFFFFCu, 0x3FFC }[k]); logs[0] = 0; cp_ect(x, sizeof(cut)); free(x);
		}
	}
	memset(ect, 0, 4); logs[0] = 0; cp_ect(ect, sizeof(ect)); assert(has("no ECT"));
	puts("modem stage 1: disk, index, state and clock tables ok");
	return 0;
}
'''


def main():
    sh = open(os.path.join(ROOT, 'xnu/patches/0280-s21-modem.sh')).read()
    src = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", sh, re.S)[1]
    patch = open(os.path.join(ROOT, 'xnu/patches/0281-s21-p3s-modem-radio-read.patch')).read()
    ufs = '\n'.join(l[1:] for l in patch.split('diff --git a/bsd/dev/sweet_ufs.c')[1].splitlines()
                    if l.startswith('+') and not l.startswith('+++'))
    radio = ufs[ufs.index('int sweet_ufs_radio_read('):]
    code = re.sub(r'/\*.*?\*/', '', src, flags=re.S)

    # read only: no volatile store, no monitor call, no write command, no CP memory, nothing removed from the disk driver
    for m in re.finditer(r'[^\n]*volatile[^\n]*', code):
        assert 'return *(const volatile uint32_t *)(base + off);' in m[0], m[0]
    for bad in ('smc', 'asm', 'ml_io_write', 'ufs_write', 'AP2CP', '0x88', '0x89', '0x1402'):
        assert bad not in code, bad
    for bad in ('write', 'scsi_out', 'su.first_block', 'su.nblocks', 'su_mw', 'xfer'):
        assert bad not in re.sub(r'/\*.*?\*/', '', radio, flags=re.S), bad
    assert not re.search(r'^-(?!--)', patch, re.M), 'the patch takes lines away'
    assert re.findall(r'ml_io_map\((CP_\w+)', code) == ['CP_CHIPID', 'CP_PMU', 'CP_ECT']
    assert 'if (on != 1) {\n\t\treturn;' in code

    body = src[src.index('/* HOST-TEST-BEGIN'):src.index('/* HOST-TEST-END')]
    defs = '\n'.join(re.findall(r'^#define CP_\w+ .*$', src, re.M))
    with tempfile.TemporaryDirectory() as d:
        for n, t in (('modem.c', defs + '\n' + body), ('radio.c', radio[:radio.rindex('\n}') + 2]), ('t.c', C)):
            open(os.path.join(d, n), 'w').write(t + '\n')
        exe = os.path.join(d, 't')
        subprocess.run([CC, '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-o', exe, os.path.join(d, 't.c')], check=True)
        subprocess.run([exe], check=True)


main()
