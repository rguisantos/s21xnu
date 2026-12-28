#!/bin/bash
# S21 Ultra cameras: power the two S5K3J1 telephotos one at a time, read who they are (s21cam=1) and see them count frames
# (s21cam=2, with the tables of 0272).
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
 * 0.6 s while its own frame counter is read, and is stopped. The MIPI receiver is not touched in either.
 *
 *              I2C (0x2D)      reset     master clock              analog 2.8 V    core 1.05 V    CSIS
 *   3x  tele1  gpm6 (hsi2c44)  gpm19-0   gpg1-0, CIS_CLK0 26 MHz   gpp11-2 (LDO)   S2MPB02 LDO4   3
 *   10x tele2  gpm7 (hsi2c45)  gpm20-0   gpg1-2, CIS_CLK2 26 MHz   gpp11-0 (LDO)   S2MPB02 LDO5   4
 * Both: I/O 1.8 V = S2MPB02 LDO6, and BUCK2 (1.3 V) feeds the core LDOs. S2MPB02 = 0x59 on gpm0 (hsi2c38).
 * The autofocus and stabiliser rails stay off: they are not needed to answer on I2C.
 *
 * These are facts read in Samsung's GPL source for this phone (p3s_eur_openx_w01_r22.dts, s2mpb02-regulator.c,
 * cmucal-sfr.c, pinctrl-exynos-arm64.c); the code is ours. The register tables in sweet_camera_3j1.h are
 * Samsung's (GPL-2.0). docs/camera.md has the full map.
 *
 * Boot-args: s21cam=1 or 2 turns it on (default off: nothing is touched), s21camwait=N seconds after boot (default 20).
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <kern/startup.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>
#include <stdarg.h>
#include "sweet_camera_3j1.h"

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern void sweet_mali_log_str(const char *s);

#define CM_CMGP     0x14E30000U
#define CM_PERIC1   0x10730000U
#define CM_CMU_TOP  0x1A330000U
#define CM_PMU      0x15860000U

static vm_offset_t cm_cmgp, cm_peric1, cm_top;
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

/* HOST-TEST-BEGIN: tools/test_camera.py compiles from here to HOST-TEST-END against a made-up PMIC and sensors */
#define CM_PMIC     0x59U
#define CM_SENSOR   0x2DU
#define CM_MODEL    0x30A1U

/* S2MPB02 registers. An LDO is one byte: bit 7 on, bits 6:0 the voltage from 0.6 V */
#define PB_BB       0x0FU           /* buck-boost control: bits 7:6 on */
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
};

static const struct cm_cam cm_cams[2] = {
	{ "tele 3x",  0xC0, 0x260, 2, 0, PB_LDO4 },
	{ "tele 10x", 0xE0, 0x280, 0, 2, PB_LDO5 },
};

static int cm_level = 1;                /* s21cam */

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
	if (s[0].con == 1 || s[0].con > 3 || s[1].con == 1 || s[1].con > 3) {
		return -1;
	}
	cm_func(b->bank, 0, 0);
	cm_func(b->bank, 1, 0);
	R32(b->bank + 8) &= ~0xFFU;             /* no internal pulls: the idle setting pulls down */
	delay(50);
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

struct cm_rail { uint8_t reg, was, touched; };

/*
 * Turns a rail on. An LDO gets its voltage first and its on bit after; BUCK2 only its on bits. A rail that is
 * already on is left alone when it is right, and refused when it is not: somebody else is using it.
 */
static int
cm_rail_on(struct cm_rail *r, uint8_t reg, uint8_t sel)
{
	uint8_t on = reg == PB_BUCK2 ? 0xC0U : 0x80U, v = 0, now = 0;

	r->reg = reg;
	if (pb_rd(reg, &r->was)) {
		return -1;
	}
	v = r->was;
	if (reg == PB_BUCK2) {
		if (pb_rd(reg + 1, &now) || now != sel) {
			cm_log("cam: S21CAM1 BUCK2 voltage is %02x, not %02x: left alone", now, sel);
			return -1;
		}
	}
	if (v & on) {
		if (reg == PB_BUCK2 || (v & 0x7FU) == sel) {
			return 0;
		}
		cm_log("cam: S21CAM1 rail %02x is on at %02x, not %02x: left alone", reg, v & 0x7FU, sel);
		return -1;
	}
	r->touched = 1;                 /* before the write: one without an answer may still have landed */
	if (reg != PB_BUCK2) {
		v = sel;
		if (pb_wr(reg, v)) {
			return -1;
		}
	}
	v |= on;
	if (pb_wr(reg, v) || pb_rd(reg, &now) || now != v) {
		cm_log("cam: S21CAM1 rail %02x did not turn on (%02x -> %02x)", reg, r->was, now);
		return -1;
	}
	return 0;
}

static int
cm_rail_off(struct cm_rail *r)
{
	uint8_t now = 0;

	if (!r->touched) {
		return 0;
	}
	for (int i = 0; i < 3; i++) {
		if (!pb_wr(r->reg, r->was) && !pb_rd(r->reg, &now) && now == r->was) {
			r->touched = 0;
			return 0;
		}
		delay(100);
	}
	cm_log("cam: S21CAM1 rail %02x NOT restored (%02x, was %02x)", r->reg, now, r->was);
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
	int ret = -1, off;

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
	if (how == 0 ? sn_wr(b, SN_STREAM, 0x0103, 2) : sn_wr(b, SN_STREAM, 1, 1)) {
		cm_log("cam: S21CAM2 %s: stream on was refused", c->name);
		goto stop;                      /* it may have landed all the same */
	}
	t0 = cm_ms();
	do {
		cm_wait(10);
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
stop:
	off = sn_wr(b, SN_STREAM, 0, 1);
	cur = 0;
	for (int i = 0; i < 20 && cur != 0xFF; i++) {
		cm_wait(10);
		(void)sn_rd(b, SN_COUNT, &cur, 1);
	}
	cm_log("cam: S21CAM2 %s: stream off%s (counter %02x)", c->name, off ? " refused" : cur == 0xFF ? "" : " not seen", cur);
	return ret;
}

/* 0 = the sensor answered and is a 3J1; 1 = something else; -1 = no answer; -2 = not everything was put back */
static int
cm_probe(const struct cm_cam *c)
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
	if (rst.con > 1 || vana.con > 1 || mclk.con > 2) {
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
	if (ret == 0 && cm_level == 2 && cm_stream(c, &bus, 0) == 1) {
		(void)cm_stream(c, &bus, 1);
	}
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
	uint8_t v[PB_REGS] = { 0 };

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
	if (!(v[PB_BB] & 0xC0U)) {
		cm_log("cam: S21CAM1 the camera supply (BB %02x) is off, stopping here", v[PB_BB]);
		goto out;
	}
	for (int i = 0; i < 2; i++) {
		int r = cm_probe(&cm_cams[i]);

		if (r == -2) {
			cm_log("cam: S21CAM1 stopping: a rail was not put back");
			break;
		}
		cm_wait(20);
	}
	cm_log("cam: S21CAM1 done");
out:
	cm_restore(&wire[1]);
	cm_restore(&wire[0]);
}
/* HOST-TEST-END */

static void
cm_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	int secs = 20;

	PE_parse_boot_argn("s21camwait", &secs, sizeof(secs));
	if (secs < 1 || secs > 600) {
		secs = 20;
	}
	cm_wait((unsigned)secs * 1000);
	vm_offset_t pmu = ml_io_map(CM_PMU, 0x4000);
	cm_cmgp = ml_io_map(CM_CMGP, 0x1000);
	cm_peric1 = ml_io_map(CM_PERIC1, 0x1000);
	cm_top = ml_io_map(CM_CMU_TOP, 0x4000);
	if (!pmu || !cm_cmgp || !cm_peric1 || !cm_top) {
		return;
	}
	/* the receiver's power domain, only read: the next step needs it on */
	cm_log("cam: S21CAM1 start, step %d, CSIS domain %x/%x", cm_level, R32(pmu + 0x1E80), R32(pmu + 0x1E84));
	cm_run();
}

static void
s21_camera_start(void)
{
	int on = 0;
	thread_t th;

	PE_parse_boot_argn("s21cam", &on, sizeof(on));
	if (on != 1 && on != 2) {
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
