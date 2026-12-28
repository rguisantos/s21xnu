#!/bin/bash
# S21 Ultra modem (Shannon S5123), first step: read its state, never write. Reads the radio partition through 0281.
# dxb runs patches/*.sh from the XNU source root before applying *.patch.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/sweet_modem.c <<'EOF_SWEET_SRC'
/*
 * S21 Ultra (SM-G998B, board p3s) modem, stage 1: what is there, by reading only.
 *
 * The modem (CP) is inside the Exynos 2100. This file does not turn it on: it has no register store, no secure monitor
 * call and no disk write. It logs
 *   - the SoC revision, because the power-up order differs between EVT0 and EVT1;
 *   - the modem's power bits in the PMU, as the bootloader left them;
 *   - the clock levels in the bootloader's ECT that the modem has to be told later;
 *   - the index (TOC) of the firmware in the radio partition and whether each part's CRC-32 is right.
 * The CP memory (0x880000000, 0x890000000) and AP2CP_CFG (0x14020000) are not touched: an access with the modem's power
 * off can bring the phone down. Nothing that identifies the phone or the SIM is read: that is in the EFS, not here.
 *
 * Addresses and layouts are facts from Samsung's released kernel source and from the phone's own DTB, DTBO and TOC
 * (S21-baremetal docs/modem-s5123-p3s.md); the code is ours.
 *
 * Boot-args: s21cp=1 turns it on (default off: nothing is read), s21cpwait=N seconds before it starts (default 30, 1-600).
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <kern/kalloc.h>
#include <libkern/crc.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>
#include <stdarg.h>

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern void sweet_mali_log_str(const char *s);
extern int sweet_ufs_radio_read(uint64_t block, void *dst, uint32_t nblocks, uint64_t *total);
void s21_modem_start(void);

#define CP_PMU          0x15860000U
#define CP_CHIPID       0x10000000U
#define CP_ECT          0x90000000U
#define CP_ECT_SIZE     0x3A000U        /* the DTB's reserved region */
#define CP_BLOCK        4096U
#define CP_CHUNK        (256U * 1024U)
#define CP_TOC_ENTRIES  17U

static int cp_chan;

static void
cp_log(const char *fmt, ...)
{
	char b[190];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static void
cp_wait(unsigned ms)
{
	uint64_t dl;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &dl);
	(void)assert_wait_deadline(&cp_chan, THREAD_UNINT, dl);
	thread_block(THREAD_CONTINUE_NULL);
}

/* HOST-TEST-BEGIN: tools/test_modem.py compiles from here to HOST-TEST-END */
static inline uint32_t
cp_rd(vm_offset_t base, uint32_t off)
{
	return *(const volatile uint32_t *)(base + off);
}

static uint32_t
cp_le32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void
cp_state(vm_offset_t chipid, vm_offset_t pmu)
{
	uint32_t rev = cp_rd(chipid, 0x10);
	uint32_t conf = cp_rd(pmu, 0x3900), st = cp_rd(pmu, 0x3904), out = cp_rd(pmu, 0x3920), in = cp_rd(pmu, 0x3924);
	uint32_t sys = cp_rd(pmu, 0x3C20), vgpio = cp_rd(pmu, 0x0A10);

	cp_log("cp: S21CP1 chip rev %08x: EVT%u.%u, power-up order %s", rev, (rev >> 20) & 0xF, (rev >> 16) & 0xF,
	    ((rev >> 20) & 0xF) == 1 ? "known" : "NOT known, stop here");
	cp_log("cp: S21CP1 modem %s: conf %08x status %08x out %08x in %08x sysout %08x vgpio %08x",
	    (st & 1) ? "powered" : "off", conf, st, out, in, sys, vgpio);
}

/* one u32 of the ECT copy; past the end reads as all ones and raises *bad */
static uint32_t
ect_u32(const uint8_t *e, uint32_t size, uint32_t off, int *bad)
{
	if (off > size - 4 || (off & 3)) {
		*bad = 1;
		return 0xFFFFFFFFU;
	}
	return cp_le32(e + off);
}

/* a string is its length, the bytes and a NUL, padded to 4; returns the offset after it, 0 if it does not fit */
static uint32_t
ect_str(const uint8_t *e, uint32_t size, uint32_t off, const char **s, int *bad)
{
	uint32_t n = ect_u32(e, size, off, bad);

	if (*bad || n > 64 || off + 4 + ((n + 4) & ~3U) > size || e[off + 4 + n] != 0) {
		*bad = 1;
		return 0;
	}
	*s = (const char *)(e + off + 4);
	return off + 4 + ((n + 4) & ~3U);
}

static int
ect_domain(const uint8_t *e, uint32_t size, uint32_t off, uint32_t ver, const char *name)
{
	int bad = 0;
	uint32_t mode = 1, clocks, levels;
	char line[170];
	size_t at;

	off += 8;                               /* highest and lowest frequency */
	if (ver >= 2) {
		off += 8;                       /* level at boot and at resume */
	}
	if (ver >= 3) {
		mode = ect_u32(e, size, off, &bad);
		off += 4;
	}
	clocks = ect_u32(e, size, off, &bad);
	levels = ect_u32(e, size, off + 4, &bad);
	off += 8;
	if (bad || clocks > 256 || levels > 64 || (mode != 1 && mode != 2)) {
		return -1;
	}
	for (uint32_t i = 0; i < clocks; i++) {
		const char *s;
		off = mode == 2 ? off + 4 : ect_str(e, size, off, &s, &bad);
		if (bad) {
			return -1;
		}
	}
	snprintf(line, sizeof(line), "cp: S21CP1 clock %s, %u levels (MHz):", name, levels);
	for (uint32_t i = 0; i < levels; i++) {
		uint32_t khz = ect_u32(e, size, off + 8 * i, &bad);
		if (bad) {
			return -1;
		}
		at = strlen(line);
		snprintf(line + at, sizeof(line) - at, " %u", khz / 1000);
	}
	cp_log("%s", line);
	return 0;
}

static void
cp_ect(const uint8_t *e, uint32_t size)
{
	int bad = 0;
	uint32_t n, dvfs = 0, ver, at = 16;
	const char *s = "";

	if (memcmp(e, "PARA", 4) != 0) {
		cp_log("cp: S21CP1 no ECT, starts with %08x", cp_le32(e));
		return;
	}
	n = cp_le32(e + 12);
	for (uint32_t i = 0; i < n && i < 64 && !bad; i++) {
		at = ect_str(e, size, at, &s, &bad);
		uint32_t o = bad ? 0 : ect_u32(e, size, at, &bad);
		at += 4;
		if (!bad && strcmp(s, "DVFS") == 0) {
			dvfs = o;
			break;
		}
	}
	if (bad || !dvfs || dvfs > size - 12 || (dvfs & 3)) {
		cp_log("cp: S21CP1 ECT without a readable DVFS block (%u blocks, at %x)", n, dvfs);
		return;
	}
	ver = cp_le32(e + dvfs);
	n = cp_le32(e + dvfs + 8);
	at = dvfs + 12;
	for (uint32_t i = 0; i < n && i < 64; i++) {
		at = ect_str(e, size, at, &s, &bad);
		uint32_t o = bad ? 0 : ect_u32(e, size, at, &bad);
		at += 4;
		if (bad) {
			break;
		}
		if (strcmp(s, "MIF") && strcmp(s, "CP_CPU") && strcmp(s, "CP")) {
			continue;
		}
		if (o > size - dvfs || ect_domain(e, size, dvfs + o, ver, s)) {
			cp_log("cp: S21CP1 clock %s not readable", s);
		}
	}
	if (bad) {
		cp_log("cp: S21CP1 ECT domain list not readable");
	}
}

/* CRC-32 of [off, off + size) of the radio partition */
static int
cp_crc(uint64_t off, uint64_t size, uint8_t *buf, uint32_t *crc)
{
	uint32_t c = 0;

	while (size) {
		uint32_t skip = (uint32_t)(off % CP_BLOCK);
		uint32_t n = (uint32_t)MIN(size, (uint64_t)(CP_CHUNK - skip));
		int e = sweet_ufs_radio_read(off / CP_BLOCK, buf, (skip + n + CP_BLOCK - 1) / CP_BLOCK, NULL);
		if (e) {
			return e;
		}
		c = crc32(c, buf + skip, n);
		off += n;
		size -= n;
		cp_wait(5);                     /* the root is on the same disk */
	}
	*crc = c;
	return 0;
}

static void
cp_toc(uint8_t *buf)
{
	uint8_t toc[CP_TOC_ENTRIES * 32];
	uint64_t blocks = 0;
	int e = sweet_ufs_radio_read(0, buf, 1, &blocks);

	if (e || memcmp(buf, "TOC", 4) != 0) {
		cp_log("cp: S21CP1 radio: no TOC, error %d", e);
		return;
	}
	memcpy(toc, buf, sizeof(toc));
	uint32_t n = cp_le32(toc + 28);
	cp_log("cp: S21CP1 radio %llu blocks, TOC count %u", (unsigned long long)blocks, n);
	for (uint32_t i = 0; i < CP_TOC_ENTRIES; i++) {
		const uint8_t *t = toc + i * 32;
		char name[13];
		uint32_t k = 0, off = cp_le32(t + 12), dst = cp_le32(t + 16), size = cp_le32(t + 20), want = cp_le32(t + 24), got;
		while (k < 12 && t[k] > ' ' && t[k] < 0x7F) {
			name[k] = (char)t[k];
			k++;
		}
		name[k] = 0;
		if (!k) {
			break;
		}
		if (!want) {                    /* TOC, NV and OFFSET carry none */
			cp_log("cp: S21CP1 part %s off %x to %x size %x, no CRC", name, off, dst, size);
			continue;
		}
		if ((uint64_t)off + size > blocks * CP_BLOCK) {
			cp_log("cp: S21CP1 part %s off %x size %x is outside the partition", name, off, size);
			continue;
		}
		e = cp_crc(off, size, buf, &got);
		if (e) {
			cp_log("cp: S21CP1 part %s read error %d", name, e);
			continue;
		}
		cp_log("cp: S21CP1 part %s off %x to %x size %x crc %08x %s", name, off, dst, size, got, got == want ? "ok" : "WRONG");
	}
}
/* HOST-TEST-END */

static void
cp_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	int secs = 30;

	PE_parse_boot_argn("s21cpwait", &secs, sizeof(secs));
	if (secs < 1 || secs > 600) {
		secs = 30;
	}
	cp_wait((unsigned)secs * 1000);

	vm_offset_t chipid = ml_io_map(CP_CHIPID, 0x1000), pmu = ml_io_map(CP_PMU, 0x4000);
	uint8_t *buf = kalloc_data(CP_CHUNK, Z_WAITOK | Z_ZERO);
	if (!chipid || !pmu || !buf) {
		cp_log("cp: S21CP1 no memory");
		return;
	}
	cp_state(chipid, pmu);
	cp_toc(buf);

	vm_offset_t ect = ml_io_map(CP_ECT, CP_ECT_SIZE);
	if (ect) {
		for (uint32_t i = 0; i < CP_ECT_SIZE; i += 4) {
			uint32_t v = cp_rd(ect, i);
			memcpy(buf + i, &v, 4);
		}
		cp_ect(buf, CP_ECT_SIZE);
	}
	kfree_data(buf, CP_CHUNK);
	cp_log("cp: S21CP1 done, nothing was written");
}

/* from the disk driver's start (0281), once the disk answers */
void
s21_modem_start(void)
{
	int on = 0;
	thread_t th;

	PE_parse_boot_argn("s21cp", &on, sizeof(on));
	if (on != 1) {
		return;
	}
	if (kernel_thread_start(cp_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/sweet_modem.c' bsd/conf/files || printf 'bsd/dev/sweet_modem.c\t\tstandard\n' >> bsd/conf/files
