#!/bin/bash
# S21 Ultra cameras: power the two S5K3J1 telephotos one at a time, read who they are (s21cam=1) and see them count frames
# (s21cam=2, with the tables of 0272), then have the chip's own MIPI receiver count the same frames (s21cam=3, once per s21camrun).
# dxb runs patches/*.sh from the XNU source root before applying *.patch.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/sweet_camera.c <<'EOF_SWEET_SRC'
/*
 * S21 Ultra (SM-G998B, board p3s) cameras: the two S5K3J1 telephoto sensors.
 *
 * For each sensor: rails on, master clock on, sensor out of reset, read model and revision over I2C, and put
 * everything back as it was. With s21cam=2 the sensor also gets its tables (1824x1368, 30 a second), streams for
 * 0.6 s while its own frame counter is read, and is stopped. The MIPI receiver is not touched in either: with s21cam=3
 * it is brought up around that same stream (CSIS power domain, clock, D-PHY, CSIS v5.4) and its frame counter and error
 * bits are read too. No DMA: no picture reaches memory.
 *
 *              I2C (0x2D)      reset     master clock              analog 2.8 V    core 1.05 V    CSIS
 *   3x  tele1  gpm6 (hsi2c44)  gpm19-0   gpg1-0, CIS_CLK0 26 MHz   gpp11-2 (LDO)   S2MPB02 LDO4   3
 *   10x tele2  gpm7 (hsi2c45)  gpm20-0   gpg1-2, CIS_CLK2 26 MHz   gpp11-0 (LDO)   S2MPB02 LDO5   4
 * Both: I/O 1.8 V = S2MPB02 LDO6, and BUCK2 (1.3 V) feeds the core LDOs. The buck-boost (3.5 V) feeds the chip's rails:
 * Android turns it on at boot, we found it and BUCK2 (at 0.8 V) off (log 134). S2MPB02 = 0x59 on gpm0 (hsi2c38).
 * The autofocus and stabiliser rails stay off: they are not needed to answer on I2C.
 *
 * These are facts read in Samsung's GPL source for this phone (p3s_eur_openx_w01_r22.dts, s2mpb02-regulator.c,
 * cmucal-sfr.c, pinctrl-exynos-arm64.c, is-hw-csi-v5_4.c, phy-exynos-mipi.c); the code is ours. The register tables in sweet_camera_3j1.h are
 * Samsung's (GPL-2.0). docs/camera.md has the full map.
 *
 * Boot-args: s21cam=1, 2 or 3 turns it on (default off: nothing is touched), s21camwait=N seconds after boot (default 20).
 *
 * s21cam=3 froze the phone in test 4 and left no line (log 150), so now: the receiver comes up in numbered steps, first with the
 * sensors off; each step is written to a file of the iOS root (CM_FILE) and read back from the flash before it starts; a run number
 * (s21camrun=N, default 1) whose file exists, whatever is in it, is not run again; and while a step touches the block, a second CPU waits for it and resets the phone into
 * the recovery if it does not come back, which keeps the log. A panic during the run is logged and ends the same way.
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/fcntl.h>
#include <sys/kauth.h>
#include <sys/mount.h>
#include <sys/proc.h>
#include <sys/ubc.h>
#include <sys/uio.h>
#include <sys/vnode.h>
#include <sys/vnode_if.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <kern/startup.h>
#include <mach/mach_time.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>
#include <stdarg.h>
#include "sweet_camera_3j1.h"

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern void sweet_mali_log_str(const char *s);
extern int s21_pmic_rd(unsigned speedy, unsigned type, unsigned reg, uint8_t *val);
extern int s21_pmic_wr(unsigned speedy, unsigned type, unsigned reg, uint8_t value);
extern void (*s21_panic_hook)(const char *fmt, va_list *args);  /* 0274, called first in a panic */

#define CM_CMGP     0x14E30000U
#define CM_PERIC1   0x10730000U
#define CM_CMU_TOP  0x1A330000U
#define CM_PMU      0x15860000U
#define CM_CMU_CSIS 0x17000000U
#define CM_SYS_CSIS 0x17020000U
#define CM_CSIS3    0x17060000U
#define CM_CSIS4    0x17070000U
#define CM_DCPHY    0x170A0000U

static vm_offset_t cm_cmgp, cm_peric1, cm_top;
static vm_offset_t cm_pmu, cm_cmu, cm_sys, cm_csi[2], cm_phy;   /* the receiver, s21cam=3 */
static int cm_chan;

static void
cm_log(const char *fmt, ...)
{
	char b[200];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static void
cm_wait(unsigned ms)
{
	uint64_t dl;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &dl);
	(void)assert_wait_deadline(&cm_chan, THREAD_UNINT, dl);
	thread_block(THREAD_CONTINUE_NULL);
}

static uint64_t
cm_ms(void)
{
	uint64_t t, ns;

	clock_get_uptime(&t);
	absolutetime_to_nanoseconds(t, &ns);
	return ns / NSEC_PER_MSEC;
}

/* EL3, SMC_CMD_PREAPRE_PD_ONOFF for the CSIS domain: on = 1 after it is powered, 0 before it is cut. 0 = done */
static uint64_t
cm_smc(uint64_t on)
{
	register uint64_t x0 __asm__("x0") = 0x82000410ULL;
	register uint64_t x1 __asm__("x1") = on;
	register uint64_t x2 __asm__("x2") = 0x17010204ULL;
	register uint64_t x3 __asm__("x3") = 2;

	__asm__ volatile ("dsb sy\n smc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3) : :
	    "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "cc", "memory");
	return x0;
}

/* what the run needs from below: the file on the flash and the second CPU */
#define CM_FILE     "/private/var/.s21cam-%d"   /* one for each s21camrun */
#define CM_LINE     128                 /* the file is one line of this length, always written whole */
static int cm_file_read(char line[CM_LINE]);
static int cm_file_write(const char line[CM_LINE], int create);
static int cm_watched(int (*fn)(void));

/* HOST-TEST-BEGIN: tools/test_camera.py compiles from here to HOST-TEST-END against a made-up PMIC and sensors */
#define CM_PMIC     0x59U
#define CM_SENSOR   0x2DU
#define CM_MODEL    0x30A1U

/* S2MPB02 registers. An LDO is one byte: bit 7 on, bits 6:0 the voltage from 0.6 V */
#define PB_BB       0x0FU           /* buck-boost control: bits 7:6 on; next register: 2.6 V + 12.5 mV a step */
#define PB_BB_LO    0x40U           /* 3.4 V; found at 0x48, 3.5 V. We never write its voltage */
#define PB_BB_HI    0x50U           /* 3.6 V */
#define PB_BUCK2    0x0DU           /* control: bits 7:6 on; the voltage is the next register */
#define PB_BUCK2_V  0x90U           /* 1.3 V */
#define PB_LDO4     0x21U
#define PB_LDO5     0x22U
#define PB_LDO6     0x23U
#define PB_REGS     0x33U
#define PB_1V05     0x24U           /* LDO4, LDO5: 12.5 mV a step */
#define PB_1V8      0x30U           /* LDO6: 25 mV a step */

struct cm_bus { vm_offset_t bank; uint8_t addr; };      /* a CMGP bank: pin 0 SCL, pin 1 SDA */
struct cm_pin { vm_offset_t bank; uint32_t pin, con, dat, pud; };

struct cm_cam {
	const char *name;
	uint32_t i2c, rst;              /* CMGP banks */
	uint32_t vana, mclk;            /* gpp11 pin, gpg1 pin = clock number */
	uint8_t core;                   /* S2MPB02 LDO */
	uint8_t rx;                     /* receiver: 0 = CSIS3, 1 = CSIS4 */
};

static const struct cm_cam cm_cams[2] = {
	{ "tele 3x",  0xC0, 0x260, 2, 0, PB_LDO4, 0 },
	{ "tele 10x", 0xE0, 0x280, 0, 2, PB_LDO5, 1 },
};

static int cm_level = 1;                /* s21cam */
static int cm_rx_turn;                  /* s21cam=3, second time round: the receiver too; third: the other receiver */
static int cm_rx_blind;                 /* the last try: the sensor streamed, the receiver was up and saw nothing */

#define CM_GPP11    0x40U
#define CM_GPG1     0xE0U
#define R32(a)      (*(volatile uint32_t *)(a))

static void
cm_func(vm_offset_t bank, uint32_t pin, uint32_t f)
{
	R32(bank) = (R32(bank) & ~(0xFU << (pin * 4))) | (f << (pin * 4));
}

static void
cm_low(vm_offset_t bank, uint32_t pin)
{
	R32(bank + 4) &= ~(1U << pin);
	cm_func(bank, pin, 1);
}

static void
cm_high(vm_offset_t bank, uint32_t pin)
{
	R32(bank + 4) |= 1U << pin;
	cm_func(bank, pin, 1);
}

static int
cm_get(vm_offset_t bank, uint32_t pin)
{
	return (int)((R32(bank + 4) >> pin) & 1U);
}

static void
cm_save(struct cm_pin *s, vm_offset_t bank, uint32_t pin)
{
	s->bank = bank;
	s->pin = pin;
	s->con = (R32(bank) >> (pin * 4)) & 0xFU;
	s->dat = (R32(bank + 4) >> pin) & 1U;
	s->pud = (R32(bank + 8) >> (pin * 4)) & 0xFU;
}

/* an output gets its level back before its function */
static void
cm_restore(const struct cm_pin *s)
{
	if (s->con == 1) {
		R32(s->bank + 4) = (R32(s->bank + 4) & ~(1U << s->pin)) | (s->dat << s->pin);
	}
	R32(s->bank + 8) = (R32(s->bank + 8) & ~(0xFU << (s->pin * 4))) | (s->pud << (s->pin * 4));
	cm_func(s->bank, s->pin, s->con);
}

static int
cm_scl_hi(const struct cm_bus *b)
{
	cm_func(b->bank, 0, 0);
	for (int i = 0; i < 100; i++) {
		delay(3);
		if (cm_get(b->bank, 0)) {
			return 0;
		}
	}
	return -1;
}

static int
cm_start(const struct cm_bus *b)
{
	cm_func(b->bank, 1, 0);
	delay(3);
	if (cm_scl_hi(b) || !cm_get(b->bank, 1)) {
		return -1;
	}
	cm_low(b->bank, 1);
	delay(3);
	cm_low(b->bank, 0);
	delay(3);
	return 0;
}

static void
cm_stop(const struct cm_bus *b)
{
	cm_low(b->bank, 0);
	cm_low(b->bank, 1);
	delay(3);
	(void)cm_scl_hi(b);
	cm_func(b->bank, 1, 0);
	delay(3);
}

/* one bit out, the bit on the wire back; -1 = the clock is held */
static int
cm_bit(const struct cm_bus *b, int out)
{
	if (out) {
		cm_func(b->bank, 1, 0);
	} else {
		cm_low(b->bank, 1);
	}
	delay(3);
	if (cm_scl_hi(b)) {
		return -1;
	}
	int in = cm_get(b->bank, 1);
	cm_low(b->bank, 0);
	delay(2);
	return in;
}

static int
cm_tx(const struct cm_bus *b, uint8_t v)
{
	for (int i = 7; i >= 0; i--) {
		if (cm_bit(b, (v >> i) & 1) < 0) {
			return -1;
		}
	}
	return cm_bit(b, 1) == 0 ? 0 : -1;      /* acknowledged */
}

/* wn bytes out, then rn bytes in after a repeated start; 0 = every byte was acknowledged */
static int
cm_xfer(const struct cm_bus *b, const uint8_t *w, int wn, uint8_t *r, int rn)
{
	int ret = -1;

	if (cm_start(b) || cm_tx(b, (uint8_t)(b->addr << 1))) {
		goto out;
	}
	for (int k = 0; k < wn; k++) {
		if (cm_tx(b, w[k])) {
			goto out;
		}
	}
	if (rn && (cm_start(b) || cm_tx(b, (uint8_t)((b->addr << 1) | 1U)))) {
		goto out;
	}
	for (int k = 0; k < rn; k++) {
		uint8_t v = 0;
		for (int i = 0; i < 8; i++) {
			int in = cm_bit(b, 1);
			if (in < 0) {
				goto out;
			}
			v = (uint8_t)((v << 1) | in);
		}
		if (cm_bit(b, k == rn - 1) < 0) {
			goto out;
		}
		r[k] = v;
	}
	ret = 0;
out:
	cm_stop(b);
	return ret;
}

/* takes both pins as inputs; 0 = they were free or I2C, and the bus is idle */
static int
cm_bus_take(const struct cm_bus *b, struct cm_pin s[2])
{
	cm_save(&s[0], b->bank, 0);
	cm_save(&s[1], b->bank, 1);
	for (int i = 0; i < 2; i++) {           /* 0xF = interrupt input, as free as 0 */
		if (s[i].con == 1 || (s[i].con > 3 && s[i].con != 0xF)) {
			return -1;
		}
	}
	cm_func(b->bank, 0, 0);
	cm_func(b->bank, 1, 0);
	R32(b->bank + 8) &= ~0xFFU;             /* no internal pulls: the idle setting pulls down */
	delay(50);
	if (!cm_get(b->bank, 0) || !cm_get(b->bank, 1)) {
		R32(b->bank + 8) |= 0x33U;      /* no resistor on the board pulls it up: ours */
		delay(100);
	}
	return cm_get(b->bank, 0) && cm_get(b->bank, 1) ? 0 : -1;
}

static struct cm_bus pb = { 0, CM_PMIC };

static int
pb_rd(uint8_t reg, uint8_t *v)
{
	return cm_xfer(&pb, &reg, 1, v, 1);
}

static int
pb_wr(uint8_t reg, uint8_t v)
{
	uint8_t w[2] = { reg, v };

	return cm_xfer(&pb, w, 2, NULL, 0);
}

struct cm_rail { uint8_t reg, was, was_v, touched; };

/*
 * Turns a rail on: its voltage first, its on bits after (a buck keeps the voltage in the next register). A rail that
 * is already on is left alone when it is right, and refused when it is not: somebody else is using it.
 * Bits 1:0 of a buck's control are the chip's own: the buck-boost read 0xDA after 0xD8 (log 137).
 */
#define PB_BUCK_OURS 0xFCU
static int
cm_rail_on(struct cm_rail *r, uint8_t reg, uint8_t sel)
{
	int buck = reg == PB_BUCK2 || reg == PB_BB;
	uint8_t on = buck ? 0xC0U : 0x80U, ours = buck ? PB_BUCK_OURS : 0xFFU, now = 0, v;

	r->reg = reg;
	if (pb_rd(reg, &r->was) || (buck && pb_rd(reg + 1, &r->was_v))) {
		return -1;
	}
	v = buck ? r->was_v : r->was & 0x7FU;
	if (r->was & on) {
		if (v == sel) {
			return 0;
		}
		cm_log("cam: S21CAM1 rail %02x is on at %02x, not %02x: left alone", reg, v, sel);
		return -1;
	}
	r->touched = 1;                 /* before the write: one without an answer may still have landed */
	if (v != sel && (pb_wr(buck ? reg + 1 : reg, sel) || pb_rd(buck ? reg + 1 : reg, &now) || now != sel)) {
		cm_log("cam: S21CAM1 rail %02x did not take its voltage (%02x -> %02x)", reg, v, now);
		return -1;
	}
	v = (uint8_t)((buck ? r->was : sel) | on);
	if (pb_wr(reg, v) || pb_rd(reg, &now) || ((now ^ v) & ours)) {
		cm_log("cam: S21CAM1 rail %02x did not turn on (%02x -> %02x)", reg, r->was, now);
		return -1;
	}
	return 0;
}

static int
cm_rail_off(struct cm_rail *r)
{
	int buck = r->reg == PB_BUCK2 || r->reg == PB_BB;
	uint8_t ours = buck ? PB_BUCK_OURS : 0xFFU, now = 0, v = 0;

	if (!r->touched) {
		return 0;
	}
	for (int i = 0; i < 3; i++) {
		if (!pb_wr(r->reg, r->was) && !pb_rd(r->reg, &now) && !((now ^ r->was) & ours) &&
		    (!buck || (!pb_rd(r->reg + 1, &v) && (v == r->was_v || (!pb_wr(r->reg + 1, r->was_v) &&
		    !pb_rd(r->reg + 1, &v) && v == r->was_v))))) {
			r->touched = 0;
			return 0;
		}
		delay(100);
	}
	cm_log("cam: S21CAM1 rail %02x NOT restored (%02x/%02x, was %02x/%02x)", r->reg, now, v, r->was, r->was_v);
	return -1;
}

/* CIS_CLKn: mux, divider, gate, dummy Q-channel. 26 MHz = the oscillator, not divided */
static const uint32_t cm_clk[4] = { 0x1018, 0x1814, 0x201C, 0x3004 };

static int
cm_mclk_on(uint32_t n, uint32_t was[4])
{
	vm_offset_t r[4];

	for (int i = 0; i < 4; i++) {
		r[i] = cm_top + cm_clk[i] + 4 * n;
		was[i] = R32(r[i]);
	}
	R32(r[0]) = was[0] & ~1U;
	R32(r[1]) = was[1] & ~0x1FU;
	R32(r[2]) = was[2] | (3U << 20);        /* by hand, open */
	R32(r[3]) = (was[3] & ~1U) | 6U;        /* asked for by software */
	for (int i = 0; i < 100; i++) {
		if (!((R32(r[0]) | R32(r[1])) & (1U << 16))) {
			return 0;
		}
		delay(10);
	}
	return -1;
}

static void
cm_mclk_off(uint32_t n, const uint32_t was[4])
{
	for (int i = 3; i >= 0; i--) {
		R32(cm_top + cm_clk[i] + 4 * n) = was[i];
	}
}

/* 3J1 registers, page 0x4000 */
#define SN_COUNT    0x0005U         /* frames since the stream started, 8 bits; 0xFF = stopped (seen on the S20) */
#define SN_STREAM   0x0100U
#define SN_EMBED    0x0118U
#define SN_LINES    0x0340U
#define SN_WIDTH    0x034CU
#define SN_PAGE     0xFCFCU
#define CM_COUNT(t) (sizeof(t) / sizeof((t)[0]))

static int
sn_wr(const struct cm_bus *b, uint32_t reg, uint32_t v, int bytes)
{
	uint8_t w[4] = { (uint8_t)(reg >> 8), (uint8_t)reg, (uint8_t)(v >> 8), (uint8_t)v };

	if (bytes == 1) {
		w[2] = (uint8_t)v;
	}
	/* once more on no answer: every one of these can be written twice */
	return cm_xfer(b, w, 2 + bytes, NULL, 0) && cm_xfer(b, w, 2 + bytes, NULL, 0) ? -1 : 0;
}

static int
sn_rd(const struct cm_bus *b, uint32_t reg, uint8_t *v, int n)
{
	uint8_t w[2] = { (uint8_t)(reg >> 8), (uint8_t)reg };

	return cm_xfer(b, w, 2, v, n);
}

static int
sn_table(const struct cm_cam *c, const struct cm_bus *b, const char *what, const struct cm_reg *t, unsigned n)
{
	cm_wait(3);
	for (unsigned i = 0; i < n; i++) {
		if (!t[i].bytes) {
			cm_wait((t[i].data + 999U) / 1000U);
		} else if (sn_wr(b, t[i].addr, t[i].data, t[i].bytes)) {
			cm_log("cam: S21CAM2 %s: %s table stopped at %u of %u (%04x)", c->name, what, i, n, t[i].addr);
			return -1;
		}
	}
	return 0;
}

/* ---- the steps of s21cam=3 ---- */
#define CM_NOWATCH  (-100)              /* the second CPU never showed up: the step did not run */
static int cm_runid = 1;                /* s21camrun */
static int cm_stepno;

/* the step about to start: in the log and, flushed, in the file; -1 = the file did not take it */
static int
cm_note(const char *who, const char *what)
{
	char line[CM_LINE] = { 0 };

	snprintf(line, sizeof(line), "run %d step %d %s: %s", cm_runid, ++cm_stepno, who, what);
	cm_log("cam: S21CAM4 %s", line);
	return cm_file_write(line, cm_stepno == 1);
}

/* 0 = this run number is new and its file works; anything else = nothing may be touched. That the file exists is what counts */
static int
cm_once(void)
{
	char line[CM_LINE] = { 0 };
	int e = cm_file_read(line);

	if (e < 0) {
		cm_log("cam: S21CAM4 the file of run %d is not readable: the receiver test does not run", cm_runid);
		return -1;
	}
	line[CM_LINE - 1] = 0;
	if (e == 0) {
		cm_log("cam: S21CAM4 already done once, not again. It got to: %s", line[0] ? line : "nothing readable");
		return 1;
	}
	if (cm_note("all", "begin")) {
		cm_log("cam: S21CAM4 the file of run %d did not take the first step: the receiver test does not run", cm_runid);
		return -1;
	}
	return 0;
}

/* one step on the way up, watched: a step that cannot be recorded or watched does not happen */
static int
cm_step(const char *who, const char *what, int (*fn)(void))
{
	int e;

	if (cm_note(who, what)) {
		cm_log("cam: S21CAM4 %s: step not recorded, not done", who);
		return -1;
	}
	e = cm_watched(fn);
	if (e == CM_NOWATCH) {
		cm_log("cam: S21CAM4 %s: nobody to watch the step, not done", who);
	}
	return e;
}

/* one step on the way down: undoing goes on whatever happens */
static int
cm_undo(const char *who, const char *what, int (*fn)(void))
{
	int e;

	(void)cm_note(who, what);
	e = cm_watched(fn);
	return e == CM_NOWATCH ? fn() : e;
}

/* ---- the receiver (s21cam=3) ---- */
#define PD_CONF     0x1E80U         /* PMU: CSIS domain, bit 0 */
#define PD_STAT     0x1E84U
#define PMU_PHYISO  0x0710U         /* bit 0 = the camera PHYs are not isolated */
#define SYS_PHYRST  0x0500U         /* bit 3 CSIS3, bit 4 CSIS4: 1 = out of reset */
#define TOP_MUX     0x104CU         /* CMU_TOP to CSIS: 1 = PLL_SHARED4 (663 MHz) */
#define TOP_DIV     0x1848U
#define TOP_PLL4    0x028CU
#define CMU_USER    0x0600U         /* CMU_CSIS: bit 4 = the clock of CMU_TOP, not the oscillator */
#define CMU_BUSP    0x1800U
#define CMU_QCH     0x31B4U
#define PHY_BIAS    0x1000U
#define CS_CTRL     0x004U          /* 0 on, 1 reset, 9:8 lanes - 1, 11:10 interleave, 20 Q-channel, 21 C-PHY */
#define CS_MSK0     0x010U
#define CS_SRC0     0x014U
#define CS_MSK1     0x018U
#define CS_SRC1     0x01CU
#define CS_COUNT    0x500U
#define CS_PHYCTRL  0x704U          /* 0 clock lane, 4:1 data lanes */
#define CS_ERR0     0x00FFF07FU     /* start of transmission per lane, overflow (4), configuration (3), ECC, CRC, ID (0) */
#define CS_ERR1     0x00000078U     /* lines (6) or width (5) not as announced, lost start (4) or end (3) of a frame */

static struct {
	struct { uint8_t reg, was, touched; } ldo[2];
	uint32_t iso, rst, qch, user, busp, mux, div, bias[3];
	uint32_t src0, src1, late0, late1, frames, ch1, ms_first;
	int pd, clocks, iso_on, held, phy, core;
	uint32_t pll, ctrl, phystat;
} rx;
static const struct cm_cam *rx_c;       /* whose receiver: the steps take no arguments */
#define RX_CSI      (cm_csi[rx_c->rx])
#define RX_PHY      (cm_phy + 0x2B00U + 0x800U * rx_c->rx)
#define RX_BIT      (8U << rx_c->rx)

/* a clock register and its busy bit */
static int
rx_clk(vm_offset_t r, uint32_t v)
{
	R32(r) = v;
	for (int i = 0; i < 100; i++) {
		delay(10);
		if (!(R32(r) & (1U << 16))) {
			return 0;
		}
	}
	return -1;
}

/*
 * The PHY's two supplies on the main PMIC, the low one first. Only the on bits are written, never a voltage: the owner's
 * phone has LDO13 on at 0.80 V when we come (c6, log 148), inside the 0.725 to 1.3 V of Samsung's device tree.
 */
static int
rx_ldos(const char *who)
{
	static const struct { uint8_t reg, lo, hi; } want[2] = {
		{ 0x50, 0x04, 0x0C },           /* LDO13: 0.775 to 0.875 V */
		{ 0x57, 0x28, 0x30 },           /* LDO19: 1.7 to 1.9 V */
	};

	for (int i = 0; i < 2; i++) {
		uint8_t v = 0, now = 0;

		rx.ldo[i].reg = want[i].reg;
		if (s21_pmic_rd(0, 1, want[i].reg, &v)) {
			cm_log("cam: S21CAM3 %s: PHY supply %02x not readable", who, want[i].reg);
			return -1;
		}
		rx.ldo[i].was = v;
		if ((v & 0x3FU) < want[i].lo || (v & 0x3FU) > want[i].hi) {
			cm_log("cam: S21CAM3 %s: PHY supply %02x is at %02x, not what we expect: left alone", who, want[i].reg, v);
			return -1;
		}
		if (v & 0xC0U) {
			continue;
		}
		rx.ldo[i].touched = 1;
		if (s21_pmic_wr(0, 1, want[i].reg, v | 0xC0U) || s21_pmic_rd(0, 1, want[i].reg, &now) || now != (v | 0xC0U)) {
			cm_log("cam: S21CAM3 %s: PHY supply %02x did not turn on (%02x -> %02x)", who, want[i].reg, v, now);
			return -1;
		}
		delay(100);
	}
	cm_log("cam: S21CAM3 %s: PHY supplies found at %02x and %02x", who, rx.ldo[0].was, rx.ldo[1].was);
	return 0;
}

/* D-PHY v5.4, 4 lanes at 1807 Mbps, settle 9: values and order of Samsung's __set_phy_cfg_0504_0000_dcphy */
static void
rx_phy_set(vm_offset_t p, int dc)
{
	vm_offset_t b = cm_phy + PHY_BIAS;

	for (uint32_t i = 0; i <= 4; i++) {
		R32(p + i * 0x100) = 0;
	}
	delay(200);
	R32(b) = 0x10;
	R32(b + 4) = 0x110;
	R32(b + 8) = 0x3223;
	R32(p + 0x04) = 0x1450;
	R32(p + 0x08) = 1;
	R32(p + 0x0C) = 0xEA40;
	R32(p + 0x10) = 2;
	R32(p + 0x14) = 0x8600;
	R32(p + 0x18) = 0x4000;
	R32(p + 0x30) = 0x301;
	R32(p) = 1;
	for (uint32_t i = 0; i < 4; i++) {
		vm_offset_t l = p + 0x100 + i * 0x100;

		R32(l + 0x04) = 0x1450;
		R32(l + 0x08) = 1;
		R32(l + 0x0C) = 0xEA40;
		R32(l + 0x10) = 0x304;          /* skew delay 3: 1500 to 2000 Mbps */
		R32(l + 0x14) = 0x8600;
		R32(l + 0x18) = 0x4000;
		if (dc && i < 3) {
			R32(l + 0x24) = 0x40;   /* CSIS3's lanes can also be C-PHY */
		}
		R32(l + 0x30) = (R32(l + 0x30) & ~0x1FFU) | 9U;
		R32(l + 0x34) = 3;
		R32(l + 0x40) |= 1U;
		R32(l + 0x50) = 0x81A;
		R32(l) = 1;
	}
	delay(200);
}

/*
 * The steps. Each one only touches registers and takes well under a millisecond (15 ms is the limit of cm_watched), except for
 * waits that fail. The order is Samsung's: supplies, isolation off, receiver reset, PHY held in reset, PHY settings, PHY released,
 * receiver settings, receiver on. The version for test 4 read the PHY's bias registers while the PHY was still isolated.
 */
static int
st_power(void)
{
	if (R32(cm_pmu + PD_STAT) & 1U) {
		return 0;
	}
	rx.pd = 1;
	R32(cm_pmu + PD_CONF) |= 1U;
	for (int i = 0; i < 1000 && !(R32(cm_pmu + PD_STAT) & 1U); i++) {
		delay(10);
	}
	if (!(R32(cm_pmu + PD_STAT) & 1U)) {
		R32(cm_pmu + PD_CONF) &= ~1U;
		rx.pd = 0;
		cm_log("cam: S21CAM3 %s: the CSIS domain did not power up", rx_c->name);
		return -1;
	}
	return 0;
}

/* 663 MHz / 2: four lanes at 1807 Mbps need 181 MHz at four pixels a clock */
static int
st_clock(void)
{
	uint32_t v = R32(cm_top + TOP_PLL4);

	rx.pll = (v >> 8) & 0x3FU ? (26U * ((v >> 16) & 0x3FFU) / ((v >> 8) & 0x3FU)) >> (v & 7U) : 0;
	if (!(v & (1U << 29)) || rx.pll < 400 || rx.pll > 700) {
		cm_log("cam: S21CAM3 %s: PLL_SHARED4 is not ready (%08x)", rx_c->name, v);
		return -1;
	}
	rx.user = R32(cm_cmu + CMU_USER);
	rx.busp = R32(cm_cmu + CMU_BUSP);
	rx.qch = R32(cm_cmu + CMU_QCH + 4 * rx_c->rx);
	rx.mux = R32(cm_top + TOP_MUX);
	rx.div = R32(cm_top + TOP_DIV);
	rx.clocks = 1;
	if (rx_clk(cm_cmu + CMU_USER, rx.user & ~(1U << 4)) || rx_clk(cm_top + TOP_DIV, (rx.div & ~0xFU) | 1U) ||
	    rx_clk(cm_top + TOP_MUX, (rx.mux & ~7U) | 1U) || rx_clk(cm_cmu + CMU_BUSP, (rx.busp & ~7U) | 3U) ||
	    rx_clk(cm_cmu + CMU_USER, rx.user | (1U << 4))) {
		cm_log("cam: S21CAM3 %s: the receiver clock stayed busy", rx_c->name);
		return -1;
	}
	R32(cm_cmu + CMU_QCH + 4 * rx_c->rx) = (rx.qch & ~7U) | 1U;
	return 0;
}

static int
st_version(void)
{
	uint32_t v = R32(RX_CSI), k = R32(RX_CSI + CS_CTRL);

	if ((v >> 24) != 5 || (k & 1U)) {
		cm_log("cam: S21CAM3 %s: receiver version %08x control %08x, left alone", rx_c->name, v, k);
		return -1;
	}
	return 0;
}

static int
st_iso(void)
{
	rx.iso = R32(cm_pmu + PMU_PHYISO);
	rx.iso_on = 1;
	R32(cm_pmu + PMU_PHYISO) = rx.iso | 1U;
	delay(100);
	if (!(R32(cm_pmu + PMU_PHYISO) & 1U)) {
		cm_log("cam: S21CAM3 %s: the PHY stayed isolated (%08x)", rx_c->name, R32(cm_pmu + PMU_PHYISO));
		return -1;
	}
	return 0;
}

static int
st_reset(void)
{
	vm_offset_t s = RX_CSI;

	rx.core = 1;
	R32(s + CS_CTRL) |= 1U << 1;
	for (int i = 0; i < 20 && (R32(s + CS_CTRL) & (1U << 1)); i++) {
		delay(10);
	}
	if (R32(s + CS_CTRL) & (1U << 1)) {
		cm_log("cam: S21CAM3 %s: the receiver stayed in reset", rx_c->name);
		return -1;
	}
	return 0;
}

static int
st_hold(void)
{
	rx.rst = R32(cm_sys + SYS_PHYRST);
	rx.held = 1;
	R32(cm_sys + SYS_PHYRST) = rx.rst & ~RX_BIT;
	return 0;
}

/* the first time the PHY is touched, and only read */
static int
st_phy_read(void)
{
	for (uint32_t i = 0; i < 3; i++) {
		rx.bias[i] = R32(cm_phy + PHY_BIAS + i * 4);
	}
	return 0;
}

static int
st_phy_set(void)
{
	rx.phy = 1;
	rx_phy_set(RX_PHY, rx_c->rx == 0);
	return 0;
}

static int
st_release(void)
{
	R32(cm_sys + SYS_PHYRST) |= RX_BIT;
	delay(10);
	return 0;
}

/* four lanes, D-PHY, channels told apart by virtual channel; 0 = the image, 1 = the focus pixels */
static int
st_config(void)
{
	vm_offset_t s = RX_CSI;

	R32(s + CS_CTRL) = (R32(s + CS_CTRL) & ~((1U << 21) | (1U << 20) | (3U << 10) | (3U << 8) | (1U << 3))) |
	    (2U << 10) | (3U << 8);
	R32(s + CS_PHYCTRL) = (R32(s + CS_PHYCTRL) & ~0x1FU) | (0xFU << 1);
	R32(s + 0x40) = (0U << 16) | (2U << 12) | (0x2BU << 2);         /* RAW10, four pixels a clock */
	R32(s + 0x44) = (1368U << 16) | 1824U;
	R32(s + 0x50) = (1U << 16) | (2U << 12) | (0x2BU << 2);
	R32(s + 0x54) = (342U << 16) | 1824U;
	R32(s + 0x600) &= ~(1U << 31);
	R32(s + 0x690) |= 1U << 23;
	R32(s + CS_COUNT) = 0;
	R32(s + CS_COUNT + 4) = 0;
	R32(s + CS_SRC0) = 0xFFFFFFFFU;
	R32(s + CS_SRC1) = 0xFFFFFFFFU;
	R32(s + CS_MSK0) = 0x00FFF07FU;                                 /* the lines go nowhere: nobody took the interrupt */
	R32(s + CS_MSK1) = 0x7FU;
	return 0;
}

static int
st_enable(void)
{
	vm_offset_t s = RX_CSI;

	R32(s + 0x0C) = 0xFU;
	R32(s + CS_PHYCTRL) |= 1U;
	R32(s + CS_CTRL) |= 1U;
	delay(100);
	return 0;
}

/* every register that is read while the sensor runs, once here, where a stuck one is noticed */
static int
st_look(void)
{
	static const uint16_t r[] = { CS_SRC0, CS_SRC1, CS_COUNT, CS_COUNT + 4, 0x614, 0x61C, 0x624, 0x62C };
	vm_offset_t s = RX_CSI;

	for (unsigned i = 0; i < CM_COUNT(r); i++) {
		(void)R32(s + r[i]);
	}
	rx.ctrl = R32(s + CS_CTRL);
	rx.phystat = R32(s + 0x700);
	return 0;
}

static int
un_receiver(void)
{
	vm_offset_t s = RX_CSI;

	R32(s + CS_PHYCTRL) &= ~0x1FU;
	R32(s + CS_CTRL) &= ~1U;
	R32(s + CS_MSK0) = 0;
	R32(s + CS_MSK1) = 0;
	R32(s + CS_CTRL) |= 1U << 1;
	delay(100);
	R32(s + CS_CTRL) |= 1U << 20;
	return 0;
}

static int
un_phy(void)
{
	if (rx.phy) {
		for (uint32_t i = 0; i <= 4; i++) {
			R32(RX_PHY + i * 0x100) = 0;
		}
		for (uint32_t i = 0; i < 3; i++) {
			R32(cm_phy + PHY_BIAS + i * 4) = rx.bias[i];
		}
	}
	R32(cm_sys + SYS_PHYRST) = (R32(cm_sys + SYS_PHYRST) & ~RX_BIT) | (rx.rst & RX_BIT);
	delay(10);
	return 0;
}

static int
un_iso(void)
{
	R32(cm_pmu + PMU_PHYISO) = rx.iso;
	delay(10);
	return 0;
}

/* the block runs on the oscillator while its source changes back */
static int
un_clock(void)
{
	R32(cm_cmu + CMU_QCH + 4 * rx_c->rx) = rx.qch;
	if (rx_clk(cm_cmu + CMU_USER, rx.user & ~(1U << 4)) || rx_clk(cm_top + TOP_DIV, rx.div) ||
	    rx_clk(cm_top + TOP_MUX, rx.mux) || rx_clk(cm_cmu + CMU_BUSP, rx.busp) || rx_clk(cm_cmu + CMU_USER, rx.user)) {
		cm_log("cam: S21CAM3 the receiver clock NOT restored");
		return -1;
	}
	return 0;
}

static int
un_power(void)
{
	R32(cm_cmu + 0x30C0) = (R32(cm_cmu + 0x30C0) & ~7U) | 4U;
	R32(cm_cmu + 0x31C4) = (R32(cm_cmu + 0x31C4) & ~7U) | 4U;
	R32(cm_cmu + 0x31C0) = (R32(cm_cmu + 0x31C0) & ~7U) | 4U;
	R32(cm_cmu + 0x0800) &= ~(1U << 24);
	R32(cm_pmu + PD_CONF) &= ~1U;
	for (int i = 0; i < 1000 && (R32(cm_pmu + PD_STAT) & 1U); i++) {
		delay(10);
	}
	if (R32(cm_pmu + PD_STAT) & 1U) {
		cm_log("cam: S21CAM3 the CSIS domain did NOT power down");
		return -1;
	}
	return 0;
}

/* puts back what rx_on() did, as far as it got; -1 = something stayed changed */
static int
rx_off(const struct cm_cam *c)
{
	const char *n = c->name;
	int bad = 0;

	rx_c = c;
	if (rx.core) {
		bad |= cm_undo(n, "receiver off", un_receiver);
	}
	if (rx.held) {
		bad |= cm_undo(n, "PHY off", un_phy);
	}
	if (rx.iso_on) {
		bad |= cm_undo(n, "PHY isolated", un_iso);
	}
	for (int i = 1; i >= 0; i--) {
		uint8_t now = 0;

		if (!rx.ldo[i].touched) {
			continue;
		}
		(void)cm_note(n, i ? "PHY supply 57 off" : "PHY supply 50 off");
		if (s21_pmic_wr(0, 1, rx.ldo[i].reg, rx.ldo[i].was) || s21_pmic_rd(0, 1, rx.ldo[i].reg, &now) ||
		    now != rx.ldo[i].was) {
			cm_log("cam: S21CAM3 PHY supply %02x NOT restored (%02x, was %02x)", rx.ldo[i].reg, now, rx.ldo[i].was);
			bad = -1;
		}
		delay(1000);
	}
	if (rx.clocks) {
		bad |= cm_undo(n, "clock back", un_clock);
	}
	if (rx.pd == 2) {                       /* we powered the domain and EL3 opened it */
		uint64_t e;

		(void)cm_note(n, "EL3 closes the domain");
		e = cm_smc(0);
		if (e) {
			cm_log("cam: S21CAM3 EL3 refused the power down (%llx): the domain stays on", (unsigned long long)e);
			return -1;
		}
		bad |= cm_undo(n, "domain off", un_power);
	}
	return bad;
}

/* the receiver, ready and waiting for the sensor; 0 = up. On a failure it is already undone, unless rx_bad says so */
static int rx_bad;

static int
rx_on(const struct cm_cam *c)
{
	const char *n = c->name;
	uint64_t e;

	if (rx_bad) {
		return -1;
	}
	bzero(&rx, sizeof(rx));
	rx_c = c;
	/* power, then the secure side opens the registers: nothing in the block is touched before both */
	if (cm_step(n, "domain on", st_power)) {
		return -1;
	}
	if (cm_note(n, "EL3 opens the domain")) {
		return -1;                      /* powered and idle, as after a refusal */
	}
	e = cm_smc(1);
	if (e) {
		/* powering down needs the same registers: the domain stays on, idle */
		cm_log("cam: S21CAM3 %s: EL3 did not open the CSIS domain (%llx)%s", n, (unsigned long long)e,
		    rx.pd ? ", left powered" : "");
		return -1;
	}
	if (rx.pd) {
		rx.pd = 2;
	}
	if (cm_step(n, "clock", st_clock) || cm_step(n, "receiver version", st_version) || cm_note(n, "PHY supplies") || rx_ldos(n) ||
	    cm_step(n, "PHY isolation off", st_iso) || cm_step(n, "receiver reset", st_reset) ||
	    cm_step(n, "PHY held in reset", st_hold) || cm_step(n, "PHY first read", st_phy_read)) {
		goto fail;
	}
	cm_log("cam: S21CAM3 %s: PHY answers, bias %x %x %x, isolation was %x, resets were %x", n, rx.bias[0], rx.bias[1], rx.bias[2],
	    rx.iso, rx.rst);
	if (cm_step(n, "PHY settings", st_phy_set) || cm_step(n, "PHY out of reset", st_release) ||
	    cm_step(n, "receiver settings", st_config) || cm_step(n, "receiver on", st_enable) ||
	    cm_step(n, "receiver look", st_look)) {
		goto fail;
	}
	cm_log("cam: S21CAM3 %s: receiver up at %u MHz, control %08x, PHY %08x (domain was %s, clock was %x/%x)", n, rx.pll / 2,
	    rx.ctrl, rx.phystat, rx.pd ? "off" : "on", rx.mux & 7U, rx.div & 0xFU);
	return 0;
fail:
	rx_bad |= rx_off(c);
	return -1;
}

/* the error bits since the last call; ms since the stream was asked for */
static void
rx_poll(const struct cm_cam *c, unsigned ms)
{
	vm_offset_t s = cm_csi[c->rx];
	uint32_t a = R32(s + CS_SRC0), b = R32(s + CS_SRC1);

	R32(s + CS_SRC0) = a;
	R32(s + CS_SRC1) = b;
	rx.src0 |= a;
	rx.src1 |= b;
	if (ms >= 200) {
		rx.late0 |= a;
		rx.late1 |= b;
	}
	rx.frames = R32(s + CS_COUNT);
	rx.ch1 = R32(s + CS_COUNT + 4);
	if (rx.frames && !rx.ms_first) {
		rx.ms_first = ms ? ms : 1;
	}
}

static void
rx_report(const struct cm_cam *c, unsigned sensor, unsigned ms)
{
	vm_offset_t s = cm_csi[c->rx];
	const char *said = "NO frame got in";

	cm_rx_blind = sensor >= 5 && !rx.frames;
	if (rx.frames >= 5) {
		said = (rx.late0 & CS_ERR0) || (rx.late1 & CS_ERR1) ? "frames WITH errors" : "receiving";
	}
	cm_log("cam: S21CAM3 %s: %u frames of the sensor's %u in %u ms, focus %u, first at %u ms = %s", c->name, rx.frames, sensor,
	    ms, rx.ch1, rx.ms_first, said);
	cm_log("cam: S21CAM3 %s: int %08x/%08x, after 200 ms %08x/%02x, lost %x/%x, size %x/%x, PHY %08x", c->name, rx.src0, rx.src1,
	    rx.late0, rx.late1, R32(s + 0x614), R32(s + 0x61C), R32(s + 0x624), R32(s + 0x62C), R32(s + 0x700));
}

/*
 * Tables in, stream on, 0.6 s of the sensor's own frame counter, stream off. How 0 = alone, as Samsung starts these
 * two on this phone; how 1 = the plain start of the global table, for a sensor that waits for a partner in how 0.
 * Samsung leaves page 0x2000 selected before the stream write; we go back to 0x4000, where the register is.
 * Returns 0 = frames counted, 1 = none, -1 = the sensor stopped answering.
 */
static int
cm_stream(const struct cm_cam *c, const struct cm_bus *b, int how)
{
	uint8_t v[4] = { 0 }, n[2] = { 0 }, prev = 0xFF, cur = 0xFF, first = 0xFF;
	unsigned frames = 0, lost = 0, ms;
	uint64_t t0;
	int ret = -1, off, got = 0;

	if (sn_table(c, b, "global", cm_3j1_global, CM_COUNT(cm_3j1_global)) ||
	    sn_table(c, b, "mode", cm_3j1_1824x1368, CM_COUNT(cm_3j1_1824x1368)) || sn_wr(b, SN_EMBED, 0, 1)) {
		return -1;
	}
	if (sn_rd(b, SN_WIDTH, v, 4) || sn_rd(b, SN_LINES, n, 2)) {
		cm_log("cam: S21CAM2 %s: no answer after the tables", c->name);
		return -1;
	}
	cm_log("cam: S21CAM2 %s: tables in, %ux%u, %u lines a frame", c->name, v[0] << 8 | v[1], v[2] << 8 | v[3],
	    n[0] << 8 | n[1]);
	cm_wait(8);
	if (how == 0 && (sn_table(c, b, "single", cm_3j1_single, CM_COUNT(cm_3j1_single)) || sn_wr(b, SN_PAGE, 0x4000, 2))) {
		return -1;
	}
	got = cm_rx_turn && !rx_on(c);       /* without it the sensor's own count still says something */
	if (how == 0 ? sn_wr(b, SN_STREAM, 0x0103, 2) : sn_wr(b, SN_STREAM, 1, 1)) {
		cm_log("cam: S21CAM2 %s: stream on was refused", c->name);
		goto stop;                      /* it may have landed all the same */
	}
	t0 = cm_ms();
	do {
		cm_wait(10);
		if (got) {
			rx_poll(c, (unsigned)(cm_ms() - t0));
		}
		if (sn_rd(b, SN_COUNT, &cur, 1)) {
			lost++;
			continue;
		}
		if (cur == 0xFF) {
			continue;
		}
		if (prev == 0xFF) {
			first = cur;
		} else {
			frames += (uint8_t)(cur - prev);
		}
		prev = cur;
	} while (cm_ms() - t0 < 600);
	ms = (unsigned)(cm_ms() - t0);
	ret = frames >= 5 ? 0 : 1;
	cm_log("cam: S21CAM2 %s: start %d, %u frames in %u ms (counter %02x to %02x, %u reads lost)%s", c->name, how, frames,
	    ms, first, cur, lost, ret ? ", NOT streaming" : " = streaming");
	if (got) {
		rx_poll(c, ms);
		rx_report(c, frames, ms);
	}
stop:
	off = sn_wr(b, SN_STREAM, 0, 1);
	cur = 0;
	for (int i = 0; i < 20 && cur != 0xFF; i++) {
		cm_wait(10);
		(void)sn_rd(b, SN_COUNT, &cur, 1);
	}
	cm_log("cam: S21CAM2 %s: stream off%s (counter %02x)", c->name, off ? " refused" : cur == 0xFF ? "" : " not seen", cur);
	if (got) {
		rx_bad |= rx_off(c);
	}
	return ret;
}

/* 0 = the sensor answered and is a 3J1; 1 = something else; -1 = no answer; -2 = not everything was put back */
static int
cm_probe(const struct cm_cam *c, int *streams)
{
	struct cm_rail buck = { 0 }, io = { 0 }, core = { 0 };
	struct cm_pin rst, vana, mclk, wire[2];
	struct cm_bus bus = { cm_cmgp + c->i2c, CM_SENSOR };
	const uint8_t model_reg[2] = { 0x00, 0x00 };
	uint32_t was[4];
	uint8_t d[6] = { 0 };
	int ret = -1, bad = 0;

	cm_save(&rst, cm_cmgp + c->rst, 0);
	cm_save(&vana, cm_peric1 + CM_GPP11, c->vana);
	cm_save(&mclk, cm_peric1 + CM_GPG1, c->mclk);
	if ((rst.con > 1 && rst.con != 0xF) || (vana.con > 1 && vana.con != 0xF) || (mclk.con > 2 && mclk.con != 0xF)) {
		cm_log("cam: S21CAM1 %s: pins in other use (%x %x/%x %x), left alone", c->name, rst.con, vana.con,
		    vana.dat, mclk.con);
		return -1;
	}
	cm_low(rst.bank, 0);
	if (cm_rail_on(&buck, PB_BUCK2, PB_BUCK2_V)) {
		goto off;
	}
	delay(200);
	cm_high(vana.bank, vana.pin);
	if (cm_rail_on(&io, PB_LDO6, PB_1V8) || cm_rail_on(&core, c->core, PB_1V05)) {
		goto off;
	}
	cm_wait(2);
	if (cm_bus_take(&bus, wire)) {
		cm_log("cam: S21CAM1 %s: its I2C is not idle (con %08x dat %x)", c->name, R32(bus.bank), R32(bus.bank + 4) & 3U);
		goto wires;
	}
	cm_high(rst.bank, 0);
	cm_wait(2);
	cm_func(mclk.bank, mclk.pin, 2);
	if (cm_mclk_on(c->mclk, was)) {
		cm_log("cam: S21CAM1 %s: clock busy", c->name);
	}
	cm_wait(15);
	for (int i = 0; i < 3 && ret < 0; i++) {
		if (!cm_xfer(&bus, model_reg, 2, d, 6)) {
			ret = (uint32_t)(d[0] << 8 | d[1]) == CM_MODEL ? 0 : 1;
		} else {
			cm_wait(5);
		}
	}
	if (ret < 0) {
		cm_log("cam: S21CAM1 %s: no answer at %02x (dat %x)", c->name, CM_SENSOR, R32(bus.bank + 4) & 3U);
	} else {
		cm_log("cam: S21CAM1 %s: model %02x%02x rev %02x%s (%02x %02x %02x)", c->name, d[0], d[1], d[2],
		    ret ? ", NOT a 3J1" : " = S5K3J1", d[3], d[4], d[5]);
	}
	if (ret == 0 && cm_level >= 2) {
		int e = cm_stream(c, &bus, 0);

		if (e == 1) {
			e = cm_stream(c, &bus, 1);
		}
		*streams = e == 0;
	}
	bad |= rx_bad;
	cm_mclk_off(c->mclk, was);
	cm_restore(&mclk);
	cm_low(rst.bank, 0);
	cm_wait(2);
wires:
	cm_restore(&wire[1]);
	cm_restore(&wire[0]);
off:
	bad |= cm_rail_off(&core);
	cm_restore(&vana);
	bad |= cm_rail_off(&io);
	bad |= cm_rail_off(&buck);
	cm_restore(&rst);
	return bad ? -2 : ret;
}

static void
cm_run(void)
{
	struct cm_pin wire[2];
	struct cm_rail bb = { 0 };
	uint8_t v[PB_REGS] = { 0 };
	int streams[2] = { 0, 0 }, blind[2] = { 0, 0 }, bad = 0;

	if (cm_level >= 3) {
		int up = 0;

		if (cm_once()) {
			return;
		}
		/* both receivers by themselves, every sensor off */
		for (int i = 0; i < 2 && !rx_bad; i++) {
			if (!rx_on(&cm_cams[i])) {
				up++;
				rx_bad |= rx_off(&cm_cams[i]);
			}
		}
		cm_log("cam: S21CAM4 receivers alone: %d of 2 came up%s", up, rx_bad ? ", something was not put back" : "");
		if (!up || rx_bad) {
			(void)cm_note("all", "stopped before the sensors");
			return;
		}
	}
	pb.bank = cm_cmgp;
	if (cm_bus_take(&pb, wire)) {
		cm_log("cam: S21CAM1 camera PMIC bus in use or not idle (con %08x dat %x)", R32(pb.bank), R32(pb.bank + 4) & 3U);
		goto out;
	}
	for (uint8_t i = 0; i < PB_REGS; i++) {
		if (pb_rd(i, &v[i])) {
			cm_log("cam: S21CAM1 no S2MPB02 at %02x (register %02x)", CM_PMIC, i);
			goto out;
		}
	}
	for (unsigned i = 0; i < PB_REGS; i += 17) {
		char line[80];
		int n = 0;
		for (unsigned k = i; k < i + 17 && k < PB_REGS; k++) {
			n += snprintf(line + n, sizeof(line) - (size_t)n, " %02x", v[k]);
		}
		cm_log("cam: S21CAM1 S2MPB02 %02x:%s", i, line);
	}
	if (v[PB_BB + 1] < PB_BB_LO || v[PB_BB + 1] > PB_BB_HI) {
		cm_log("cam: S21CAM1 the camera supply is set to %02x, not about 3.5 V: stopping here", v[PB_BB + 1]);
		goto out;
	}
	if (cm_rail_on(&bb, PB_BB, v[PB_BB + 1])) {
		goto off;
	}
	cm_wait(2);
	cm_log("cam: S21CAM1 camera supply on (was %s)", bb.touched ? "off" : "on");
	/*
	 * s21cam=3: straight to the sensors with their receivers (they streamed by themselves in log 148). Which telephoto is on
	 * which receiver comes from Samsung's device tree; one whose receiver saw nothing at all gets the other receiver once.
	 */
	for (cm_rx_turn = cm_level >= 3 ? 1 : 0; cm_rx_turn <= (cm_level >= 3 ? 2 : 0) && !bad; cm_rx_turn++) {
		for (int i = 0; i < 2 && !bad; i++) {
			struct cm_cam c = cm_cams[i];

			if (cm_rx_turn == 2 && !(streams[i] && blind[i])) {
				continue;
			}
			if (cm_level >= 3) {
				(void)cm_note(c.name, cm_rx_turn == 2 ? "sensor again" : "sensor on");
			}
			if (cm_rx_turn == 2) {
				c.rx ^= 1;
				cm_log("cam: S21CAM3 %s: now with the other receiver, CSIS%d", c.name, 3 + c.rx);
			}
			cm_rx_blind = 0;
			if (cm_probe(&c, &streams[i]) == -2) {
				cm_log("cam: S21CAM1 stopping: something was not put back");
				bad = 1;
			}
			blind[i] = cm_rx_blind;
			cm_wait(20);
		}
	}
off:
	(void)cm_rail_off(&bb);
	if (cm_level >= 3) {
		(void)cm_note("all", bad ? "stopped" : "end");
	}
	cm_log("cam: S21CAM1 done");
out:
	cm_restore(&wire[1]);
	cm_restore(&wire[0]);
}
/* HOST-TEST-END */

/*
 * ---- the file ----
 * One line in the iOS root, which HFS+ (journaled) allocates like any file; sweet_ufs.c refuses every write outside the root's
 * window at the end of userdata, past Android's f2fs. Written in place, one block. hfs_fsync() does not report a failed data
 * write, so the page is dropped and the line is read again from the flash: only that counts as written.
 */
static int
cm_file_rw(vnode_t vp, enum uio_rw rw, char *b, vfs_context_t ctx)
{
	int resid = 0;
	int e = vn_rdwr(rw, vp, (caddr_t)b, CM_LINE, 0, UIO_SYSSPACE, IO_NOAUTH | IO_UNIT, vfs_context_ucred(ctx), &resid,
	    vfs_context_proc(ctx));

	return e ? e : resid ? EIO : 0;
}

/* 0 = there is one, read as far as it goes; 1 = there is none; -1 = trouble */
static int
cm_file_read(char line[CM_LINE])
{
	vfs_context_t ctx = vfs_context_kernel();
	vnode_t vp = NULLVP;
	char path[40];
	int e;

	snprintf(path, sizeof(path), CM_FILE, cm_runid);
	e = vnode_open(path, FREAD | O_NOFOLLOW, 0, 0, &vp, ctx);
	if (e) {
		return e == ENOENT ? 1 : -1;
	}
	(void)cm_file_rw(vp, UIO_READ, line, ctx);
	(void)vnode_close(vp, FREAD, ctx);
	return 0;
}

static int
cm_file_write(const char line[CM_LINE], int create)
{
	vfs_context_t ctx = vfs_context_kernel();
	vnode_t vp = NULLVP;
	char path[40], b[CM_LINE];
	int fl = FREAD | FWRITE, e, at = 1;

	snprintf(path, sizeof(path), CM_FILE, cm_runid);
	memcpy(b, line, sizeof(b));
	e = vnode_open(path, fl | O_NOFOLLOW | (create ? O_CREAT | O_EXCL : 0), 0600, 0, &vp, ctx);
	if (!e) {
		at = 2;
		e = cm_file_rw(vp, UIO_WRITE, b, ctx);
		if (!e) {
			at = 3;
			e = ubc_msync(vp, 0, CM_LINE, NULL, UBC_PUSHALL | UBC_SYNC);
		}
		if (!e) {
			at = 4;
			e = VNOP_FSYNC(vp, MNT_WAIT, ctx);
		}
		if (!e) {
			at = 5;
			e = VNOP_IOCTL(vp, F_FULLFSYNC, (caddr_t)NULL, 0, ctx);         /* the journal and the flash's cache */
		}
		if (!e) {
			at = 6;
			e = ubc_msync(vp, 0, CM_LINE, NULL, UBC_INVALIDATE);
		}
		if (!e) {
			at = 7;
			bzero(b, sizeof(b));
			e = cm_file_rw(vp, UIO_READ, b, ctx);
		}
		if (!e && memcmp(b, line, sizeof(b))) {
			at = 8;
			e = EIO;
		}
		(void)vnode_close(vp, fl, ctx);
	}
	if (e) {
		cm_log("cam: S21CAM4 the file did not take it: part %d, error %d", at, e);
	}
	return e ? -1 : 0;
}

/* straight into the recovery, as swd_reset_now() of 0111 does: the log's memory survives */
static void __attribute__((noreturn))
cm_reset(void)
{
	R32(cm_pmu + 0x808) = (R32(cm_pmu + 0x808) & ~0x00FF0000U) | 0x004E0000U;
	R32(cm_pmu + 0x80C) = 0x12345604U;
	R32(cm_pmu + 0x810) = 0xFFU;
	__asm__ volatile ("dsb sy" ::: "memory");
	R32(cm_pmu + 0x3C00) = 2U;
	__asm__ volatile ("dsb sy" ::: "memory");
	for (;;) {
		__asm__ volatile ("wfe");
	}
}

static uint64_t
cm_us(void)
{
	uint64_t ns;

	absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
	return ns / NSEC_PER_USEC;
}

/* HOST-GUARD-BEGIN: tools/test_camera.py runs from here to HOST-GUARD-END with two real threads */
/*
 * The second CPU. cm_guard() sits on one, interrupts off, while cm_watched() runs the step on another, interrupts off too, so
 * nothing but the step itself can make it late. A load that the bus never answers stops only the CPU that asked: the other one
 * still reaches the PMU. The kernel panics after about 33 ms with interrupts off, so both limits together stay under that.
 */
#define GD_OPEN_US  6000U               /* the guard offers itself this long */
#define GD_STEP_US  15000U              /* and gives the step this long */
enum { GD_IDLE, GD_WATCHING, GD_RUNNING, GD_DONE };
static volatile int gd_state, gd_want, gd_quit;

static void
gd_look(void)
{
	boolean_t ints = ml_set_interrupts_enabled(FALSE);
	uint64_t t = cm_us();

	__atomic_store_n(&gd_state, GD_WATCHING, __ATOMIC_SEQ_CST);
	while (__atomic_load_n(&gd_state, __ATOMIC_SEQ_CST) == GD_WATCHING) {
		if (cm_us() - t > GD_OPEN_US && __sync_bool_compare_and_swap(&gd_state, GD_WATCHING, GD_IDLE)) {
			break;
		}
	}
	t = cm_us();
	while (__atomic_load_n(&gd_state, __ATOMIC_SEQ_CST) == GD_RUNNING) {
		if (cm_us() - t > GD_STEP_US) {
			cm_log("cam: S21CAM4 step %d did not come back in %u ms: reset into the recovery", cm_stepno, GD_STEP_US / 1000U);
			cm_reset();
		}
	}
	__atomic_store_n(&gd_state, GD_IDLE, __ATOMIC_SEQ_CST);
	ml_set_interrupts_enabled(ints);
}

static void
cm_guard(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	while (!__atomic_load_n(&gd_quit, __ATOMIC_SEQ_CST)) {
		if (__atomic_load_n(&gd_want, __ATOMIC_SEQ_CST)) {
			gd_look();
		}
		cm_wait(1);
	}
}

static int
cm_watched(int (*fn)(void))
{
	int r = CM_NOWATCH, ran = 0;

	__atomic_store_n(&gd_want, 1, __ATOMIC_SEQ_CST);
	for (int i = 0; i < 60 && !ran; i++) {
		uint64_t t;

		cm_wait(1);                     /* the guard may need this very CPU to get going */
		t = cm_us();
		while (!ran && cm_us() - t < 12000) {
			if (__atomic_load_n(&gd_state, __ATOMIC_SEQ_CST) != GD_WATCHING) {
				continue;
			}
			boolean_t ints = ml_set_interrupts_enabled(FALSE);
			if (__sync_bool_compare_and_swap(&gd_state, GD_WATCHING, GD_RUNNING)) {
				r = fn();
				__asm__ volatile ("dsb sy" ::: "memory");
				ran = 1;
				__atomic_store_n(&gd_want, 0, __ATOMIC_SEQ_CST);
				__atomic_store_n(&gd_state, GD_DONE, __ATOMIC_SEQ_CST);
			}
			ml_set_interrupts_enabled(ints);
		}
	}
	__atomic_store_n(&gd_want, 0, __ATOMIC_SEQ_CST);
	return r;
}
/* HOST-GUARD-END */

/* a panic while the test runs, a refused access for one: what it says, then the same reset */
static void
cm_panicked(const char *fmt, va_list *args)
{
	static volatile int once;
	static char b[1400];
	va_list ap;

	if (__sync_lock_test_and_set(&once, 1)) {
		return;
	}
	cm_log("cam: S21CAM4 panic at step %d", cm_stepno);
	if (fmt && args) {
		va_copy(ap, *args);
		vsnprintf(b, sizeof(b), fmt, ap);
		va_end(ap);
		for (char *p = b; *p; p++) {
			if (*p < ' ') {
				*p = ' ';
			}
		}
		for (size_t i = 0, n = strlen(b); i < n; i += 150) {
			cm_log("cam: panic: %.150s", b + i);
		}
	}
	cm_reset();
}

static void
cm_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	int secs = 20;
	thread_t th;

	PE_parse_boot_argn("s21camwait", &secs, sizeof(secs));
	if (secs < 1 || secs > 600) {
		secs = 20;
	}
	cm_wait((unsigned)secs * 1000);
	cm_pmu = ml_io_map(CM_PMU, 0x4000);
	cm_cmgp = ml_io_map(CM_CMGP, 0x1000);
	cm_peric1 = ml_io_map(CM_PERIC1, 0x1000);
	cm_top = ml_io_map(CM_CMU_TOP, 0x4000);
	if (!cm_pmu || !cm_cmgp || !cm_peric1 || !cm_top) {
		return;
	}
	if (cm_level >= 3) {
		cm_cmu = ml_io_map(CM_CMU_CSIS, 0x4000);
		cm_sys = ml_io_map(CM_SYS_CSIS, 0x4000);
		cm_csi[0] = ml_io_map(CM_CSIS3, 0x1000);
		cm_csi[1] = ml_io_map(CM_CSIS4, 0x1000);
		cm_phy = ml_io_map(CM_DCPHY, 0x4000);
		if (!cm_cmu || !cm_sys || !cm_csi[0] || !cm_csi[1] || !cm_phy) {
			return;
		}
		PE_parse_boot_argn("s21camrun", &cm_runid, sizeof(cm_runid));
		if (kernel_thread_start(cm_guard, NULL, &th) != KERN_SUCCESS) {
			return;
		}
		thread_deallocate(th);
		s21_panic_hook = cm_panicked;
	}
	/* the receiver's power domain, only read here */
	cm_log("cam: S21CAM1 start, step %d, CSIS domain %x/%x", cm_level, R32(cm_pmu + PD_CONF), R32(cm_pmu + PD_STAT));
	cm_run();
	s21_panic_hook = NULL;
	__atomic_store_n(&gd_quit, 1, __ATOMIC_SEQ_CST);
}

static void
s21_camera_start(void)
{
	int on = 0;
	thread_t th;

	PE_parse_boot_argn("s21cam", &on, sizeof(on));
	if (on < 1 || on > 3) {
		return;
	}
	cm_level = on;
	if (kernel_thread_start(cm_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
STARTUP(EARLY_BOOT, STARTUP_RANK_MIDDLE, s21_camera_start);
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/sweet_camera.c' bsd/conf/files || printf 'bsd/dev/sweet_camera.c\t\tstandard\n' >> bsd/conf/files
