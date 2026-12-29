#!/usr/bin/env python3
"""Kit 125 host tests: the power-off sequence of patch 0250 against a made-up APM, and the light sensor driver of
0251 against a made-up TSL2510. Both compile the kernel's own source with stand-in headers. Needs git and a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCHES = os.path.join(ROOT, 'xnu/patches')
CC = os.environ.get('CC', 'cc')
KEYS = 'bsd/dev/sweet_s21keys.c'

STUB = r'''
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <assert.h>
typedef uintptr_t vm_offset_t; typedef size_t vm_size_t; typedef int wait_result_t; typedef void *thread_t;
typedef uint64_t clock_sec_t; typedef int lck;
#define LCK_GRP_DECLARE(n, s) int n
#define LCK_MTX_DECLARE(n, g) int n
#define lck_mtx_lock(l) (void)(l)
#define lck_mtx_unlock(l) (void)(l)
#define NSEC_PER_MSEC 1000000
#define THREAD_UNINT 0
#define THREAD_CONTINUE_NULL 0
#define KERN_SUCCESS 0
void delay(int us);
static void clock_interval_to_deadline(uint32_t a, uint32_t b, uint64_t *d) { *d = (uint64_t)a * b; }
static int assert_wait_deadline(void *e, int f, uint64_t d) { (void)e; (void)f; delay((int)(d / 1000)); return 0; }
static void thread_block(int c) { (void)c; }
static int kernel_thread_start(void (*f)(void *, wait_result_t), void *a, thread_t *t) { (void)f; (void)a; *t = 0; return 0; }
static void thread_deallocate(thread_t t) { (void)t; }
int PE_parse_boot_argn(const char *n, void *v, int s);
static void clock_set_calendar_microtime(clock_sec_t s, int u) { (void)s; (void)u; }
'''

# the APM: answers on channel 2, only listens on channel 4; every PMIC write is recorded
APM = r'''
#include "stub.h"
#include "keys.c"
static uint32_t ram[SK_SRAM_SIZE / 4], mbox[0x400];
static uint8_t pg[256][256];
static char rec[4000];
static uint64_t now_us;
static int dead, wfi_seen;
vm_offset_t ml_io_map(vm_offset_t p, vm_size_t s) { static uint32_t gpio[0x400]; (void)s;
	return (vm_offset_t)(p == SK_SRAM ? ram : p == SK_MBOX ? mbox : gpio); }
void sweet_hid_key(int k, int d) { (void)k; (void)d; }
void sweet_reboot_recovery_ext(const char *w) { (void)w; }
void sweet_threadwatch_start(void) {}
void s21_tsl2510_start(void) {}
void s21_sound_start(void) {}
static char last_log[400];
void sweet_mali_log_str(const char *s) { if (strstr(s, "S21OFF125")) { strcpy(last_log, s); } }
static int arg_off = -1, arg_acok = -1;
int PE_parse_boot_argn(const char *n, void *v, int s) { (void)s;
	if (!strcmp(n, "s21off") && arg_off >= 0) { *(int *)v = arg_off; return 1; }
	if (!strcmp(n, "s21offacok") && arg_acok >= 0) { *(int *)v = arg_acok; return 1; }
	return 0; }
#define R(o) ram[(o) / 4]
void delay(int us)
{
	now_us += (uint64_t)us;
	if (dead) { return; }
	if ((mbox[SK_INTGR0 / 4] >> 16) & (1U << 2)) {
		while (R(0x100) != R(0x104)) {
			uint32_t t = 0x1000 + 16 * R(0x100), c0 = R(t), c1 = R(t + 4), a = 0x2000 + 16 * R(0x10c);
			uint8_t page = (c0 >> 8) & 0xff, reg = c0 & 0xff;
			if ((c1 & 0xff) == 1) {
				pg[page][reg] = (uint8_t)(c1 >> 8);
				sprintf(rec + strlen(rec), "%02x:%02x=%02x ", page, reg, (c1 >> 8) & 0xff);
			} else { assert((c1 & 0xff) == 0); }
			R(a) = c0; R(a + 4) = (uint32_t)pg[page][reg] << 8;
			R(0x10c) = (R(0x10c) + 1) % 5;
			R(0x100) = (R(0x100) + 1) % 5;
		}
	}
	if ((mbox[SK_INTGR0 / 4] >> 16) & (1U << 4) && R(0x200) != R(0x204)) {
		uint32_t t = 0x3000 + 16 * R(0x200);
		assert((R(t) & ~0x3f0000U) == 1U << 22 && !R(t + 4) && !R(t + 8) && !R(t + 12));
		wfi_seen++; R(0x200) = (R(0x200) + 1) % 5; strcat(rec, "wfi");
	}
}
static void chan(int i, uint32_t id, uint32_t p, uint32_t tx, uint32_t rx)
{
	uint32_t e = 0x9000 + (uint32_t)i * 72;
	R(e) = id; R(e + 12) = 1; R(e + 16) = p; R(e + 20) = p + 4; R(e + 24) = tx;
	R(e + 40) = p + 8; R(e + 44) = p + 12; R(e + 48) = rx; R(e + 52) = 5; R(e + 56) = 16;
}
int main(int argc, char **argv)
{
	(void)argc;
	const char *t = argv[1];
	R(SK_INIT + 8) = 0x9000; R(SK_INIT + 24) = 2;
	chan(0, 2, 0x100, 0x1000, 0x2000);
	chan(1, strcmp(t, "nowfi") ? 4 : 7, 0x200, 0x3000, 0x3800);
	pg[0][0x0d] = strcmp(t, "rev0") ? 0x21 : 0x20;
	pg[1][0x15] = 0xe3; pg[1][0x17] = strcmp(t, "guard") ? 0x00 : 0x10;
	pg[1][0x1b] = 0xd2; pg[2][0x01] = 0xc5; pg[0x11][0x18] = 0xd6;
	if (!strcmp(t, "off0")) { arg_off = 0; }
	if (!strcmp(t, "acok")) { arg_acok = 1; }
	sweet_s21keys_start();
	assert(kq_up && last_log[0]);
	rec[0] = 0;             /* start-up writes only the RTC's read request; from here on, the halt */
	if (!strcmp(t, "dead")) { dead = 1; }
	if (!strcmp(t, "busy")) { kq_busy = 1; }
	uint64_t t0 = now_us;
	int r = s21_pmic_halt();
	delay(1);
	printf("%d %llu %s\n", r, (unsigned long long)(now_us - t0), rec);
	return 0;
}
'''

# a TSL2510 on two open-drain wires; the wires are looked at in every delay()
SENSOR = r'''
#include "stub.h"
#define TS_SCL 0U
#define TS_SDA 1U
#define TS_ADDR 0x29U
static uint32_t con = 0x22, dat = 3; static volatile uint32_t *ts_con = &con, *ts_dat = &dat;
int PE_parse_boot_argn(const char *n, void *v, int s) { (void)n; (void)v; (void)s; return 0; }
static void ts_wait(unsigned ms) { delay((int)ms * 1000); }
#include "tsl.c"
static uint8_t reg[256]; static int scl = 1, sda = 1, drive0, bit, state, ptr, first, held; static uint8_t sh;
enum { IDLE, ADDR, WRITE, READ };
void delay(int us)
{
	(void)us;
	int c = held ? 0 : (con & 0xf) != 1, m = ((con >> 4) & 0xf) != 1, d = m && !drive0;
	if (c && scl && d != sda) {                     /* start or stop */
		state = d ? IDLE : ADDR; bit = 0; drive0 = 0; sh = 0;
	} else if (c && !scl) {                         /* rising: sample */
		if (state != IDLE && bit < 8 && state != READ) { sh = (uint8_t)(sh << 1 | d); }
		if (state == READ && bit == 8 && d) { state = IDLE; }        /* not acknowledged: the last byte */
		if (state != IDLE) { bit++; }
	} else if (!c && scl && state != IDLE) {        /* falling: change */
		if (bit == 8 && state != READ) {
			drive0 = state == ADDR ? (sh >> 1) == 0x29 : 1;
			if (!drive0) { state = IDLE; }
		} else if (bit == 9 || (bit == 0 && state == READ)) {
			int was = state;
			drive0 = 0; bit = 0;
			if (was == ADDR) { state = sh & 1 ? READ : WRITE; first = 1; }
			else if (was == WRITE) { if (first) { ptr = sh; first = 0; } else { reg[ptr++ & 255] = sh; } }
			else { ptr++; }
			sh = 0;
		} else { drive0 = 0; }
		if (state == READ && bit < 8) { drive0 = !((reg[ptr & 255] >> (7 - bit)) & 1); }
	}
	d = m && !drive0; scl = c; sda = d;
	dat = (dat & ~3U) | (uint32_t)c | (uint32_t)d << 1;
}
static void put(uint16_t a, uint16_t b, uint8_t st, uint8_t g)
{ reg[0x95] = (uint8_t)a; reg[0x96] = a >> 8; reg[0x97] = (uint8_t)b; reg[0x98] = b >> 8; reg[0x94] = st; reg[0x9b] = g; }
int main(void)
{
	struct ts_sample s; uint8_t v[3];
	ts_rel(0); ts_rel(1); delay(1);
	reg[0x90] = 0xa1; reg[0x91] = 0x5a; reg[0x92] = 0x5c;
	assert(!ts_rd(0x90, v, 3) && v[0] == 0xa1 && v[1] == 0x5a && v[2] == 0x5c);
	reg[0xdf] = 0x05; reg[0xe1] = 0x0a; reg[0xe6] = 0x81; reg[0xa9] = 0x37;
	assert(!ts_configure());
	assert(reg[0x80] == 3 && reg[0xb1] == 8 && reg[0xdc] == 6 && reg[0x83] == 0x32 && reg[0x84] == 2 && reg[0x85] == 0x3e);
	assert(reg[0xd4] == 0x44 && reg[0xdf] == 0xf5 && reg[0xe1] == 0xfa && reg[0xe6] == 0xa1 && reg[0xa9] == 0xc7 && reg[0xac] == 19);
	assert(ts_sample(&s) == 1);
	reg[0x9d] = 0x40;
	put(0x1234, 0xabcd, 0, 0x21); assert(!ts_sample(&s) && s.raw0 == 0x1234 && s.raw1 == 0xabcd && s.gains == 0x21);
	put(0, 500, 0, 0); assert(!ts_sample(&s) && s.lux == 0);
	/* 1000 counts on each at gain index 1: 16000 x (61 + 45) / 1024 = 1656.25 lux */
	put(1000, 1000, 0, 0x11); assert(!ts_sample(&s) && s.lux == 1656 && s.clear == 16000 && s.wide == 16000);
	/* the chip has divided both by 16: the same light */
	put(1000, 1000, 6, 0x11); assert(!ts_sample(&s) && s.lux == 104 && s.clear == 1000);
	/* bit 2 is the clear channel's, bit 1 the wideband's */
	put(16000, 1000, 4, 0x11); assert(!ts_sample(&s) && s.clear == 16000 && s.wide == 16000);
	put(1000, 16000, 2, 0x11); assert(!ts_sample(&s) && s.clear == 16000 && s.wide == 16000);
	/* four gain steps = 16 times the counts; the ratio stops at 15; the largest reading does not overflow */
	put(1000, 1000, 0, 0x55); assert(!ts_sample(&s) && s.lux == 104);
	put(1000, 1, 0, 0x11); assert(!ts_sample(&s) && s.lux == 15000);
	put(1000, 0, 0, 0x11); assert(!ts_sample(&s) && s.lux == 15000);
	put(65535, 0, 0, 0); assert(!ts_sample(&s) && s.lux > 1966000 && s.lux < 1966100);
	put(65535, 65535, 0, 0xff); assert(!ts_sample(&s) && s.lux < 100);
	uint8_t id = reg[0x92];
	held = 1; assert(ts_sample(&s) == -1); held = 0; delay(1); assert(!ts_sample(&s));    /* a held clock ends */
	assert(id == 0x5c && reg[0x92] == 0x5c);
	puts("sensor ok");
	return 0;
}
'''


def sh(*a, **k):
    p = subprocess.run(a, capture_output=True, text=True, **k)
    assert p.returncode == 0, ' '.join(a) + '\n' + p.stdout + p.stderr
    return p.stdout


with tempfile.TemporaryDirectory() as d:
    def w(name, text):
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(text)

    w('stub.h', STUB)
    # the keys driver as the kernel build gets it: 0125's file with every later patch to it
    for name in ('0125-s21-keys.sh', '0251-s21-tsl2510.sh'):
        text = open(os.path.join(PATCHES, name)).read()
        path, body = re.search(r"cat > (bsd/dev/\S+) <<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", text, re.S).groups()
        w(path, body + '\n')
    sh('git', 'init', '-q', d)
    n = 0
    for name in sorted(os.listdir(PATCHES)):
        if name.endswith('.patch') and 'a/' + KEYS in open(os.path.join(PATCHES, name), errors='replace').read():
            sh('git', 'apply', '--include=' + KEYS, os.path.join(PATCHES, name), cwd=d)
            n += 1
    assert n >= 3, n

    def portable(path):
        t = open(os.path.join(d, path)).read()
        t = re.sub(r'(?m)^#include <.*\n', '', t).replace('__asm__ volatile ("dsb sy" ::: "memory")', '__sync_synchronize()')
        return t.replace('#if defined(ARM64_BOARD_CONFIG_SWEET)', '#if 1')

    w('keys.c', portable(KEYS))
    whole = portable('bsd/dev/sweet_tsl2510.c')
    w('whole.c', '#include "stub.h"\n' + whole)
    w('tsl.c', whole.split('/* HOST-TEST-BEGIN', 1)[1].split('*/\n', 1)[1].split('/* HOST-TEST-END', 1)[0])
    w('apm.c', APM)
    w('sensor.c', SENSOR)
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-variable', '-fsanitize=undefined',
             '-fno-sanitize-recover=all', '-I', d]
    sh(CC, *flags, '-c', os.path.join(d, 'whole.c'), '-o', os.path.join(d, 'whole.o'))
    for name in ('apm', 'sensor'):
        sh(CC, *flags, os.path.join(d, name + '.c'), '-o', os.path.join(d, name))

    def halt(case):
        r, us, rec = (sh(os.path.join(d, 'apm'), case).rstrip('\n').split(' ', 2) + [''])[:3]
        return int(r), int(us), rec.split()

    clear = ['02:01=05', '11:18=d2']                            # RTC WTSR/SMPL, sub PMIC WTSR
    unlock = ['01:15=f0', '01:17=20', '01:d8=04']
    off = ['01:bb=81', '01:bc=00', '01:bd=a0', '01:be=50']
    for case, want in (('rev1', clear + unlock + off + ['wfi']), ('guard', clear + off + ['wfi']),
                       ('rev0', clear + ['wfi']), ('nowfi', clear + unlock + off), ('busy', clear + unlock + off + ['wfi']),
                       ('acok', clear[:1] + ['01:1b=d6'] + clear[1:] + unlock + off + ['wfi'])):
        r, us, got = halt(case)
        assert (r, got) == (1, want), (case, r, got)
        assert us < 200000, (case, us)
    assert halt('off0') == (0, 1, [])
    r, us, got = halt('dead')                                   # the APM is gone: nothing sent, over in 20 ms
    assert (r, got) == (0, []) and us < 20000, (r, us, got)
    assert sh(os.path.join(d, 'sensor')) == 'sensor ok\n'
print('kit 125: ok')
