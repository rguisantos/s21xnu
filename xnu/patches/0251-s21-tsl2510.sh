#!/bin/bash
# S21 Ultra rear ambient light sensor (ams TSL2510 on hsi2c_6) -> SweetHIDALS (0213, 0252).
# dxb runs patches/*.sh from the XNU source root before applying *.patch.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/sweet_tsl2510.c <<'EOF_SWEET_SRC'
/*
 * S21 Ultra (SM-G998B, board p3s) rear ambient light sensor: ams TSL2510 at I2C 0x29.
 *
 * Bus: hsi2c_6 = gpp3-0 SCL / gpp3-1 SDA in pinctrl@10430000 (PERIC0, bank +0x60), no internal pulls. Bit-banged
 * like the other S21 buses (0123, 0227). NFC (0x2b) is on the same wires and has no driver here.
 * Power: S2MPS23 LDO27 (vdd, 0x5F) and LDO26 (vddio, 0x5E), both 1.8 V: bits 7:6 = 3 is on, bits 5:0 the voltage,
 * 0.7 V + 25 mV a step. Only the on bits are ever written, and only when the voltage already reads 1.8 V.
 *
 * Registers, start-up values and the lux formula are facts read in omnipha/linux-samsung-s21-exynos2100
 * (GPL-2.0, drivers/iio/light/tsl2510.c, which works on the same phone); the code is ours.
 *
 * The phone's front light sensor is behind Samsung's sensor hub and stays unused: this one looks out of the back,
 * so a phone lying on a table reads dark.
 *
 * Boot-args: s21als=1 turns it on (default off: nothing is touched), s21alsms=N the period (default 500, 100-10000).
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>
#include <stdarg.h>

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern void sweet_mali_log_str(const char *s);
extern void sweet_hid_als(unsigned level, unsigned ch0, unsigned ch1, unsigned ch2, unsigned ch3);
extern int s21_pmic_rd(unsigned speedy, unsigned type, unsigned reg, uint8_t *val);
extern int s21_pmic_wr(unsigned speedy, unsigned type, unsigned reg, uint8_t value);
void s21_tsl2510_start(void);

#define TS_PERIC0   0x10430000U
#define TS_GPP3     0x60U
#define TS_SCL      0U
#define TS_SDA      1U
#define TS_ADDR     0x29U
#define TS_LDO_1V8  0x2CU

static volatile uint32_t *ts_con, *ts_dat;
static uint32_t ts_ms = 500;
static int ts_chan;

static void
ts_log(const char *fmt, ...)
{
	char b[200];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static void
ts_wait(unsigned ms)
{
	uint64_t dl;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &dl);
	(void)assert_wait_deadline(&ts_chan, THREAD_UNINT, dl);
	thread_block(THREAD_CONTINUE_NULL);
}

/* HOST-TEST-BEGIN: tools/test_kit125.py compiles from here to HOST-TEST-END against a made-up sensor */
static void
ts_low(uint32_t pin)
{
	*ts_dat &= ~(1U << pin);
	*ts_con = (*ts_con & ~(0xFU << (pin * 4))) | (1U << (pin * 4));
}

static void
ts_rel(uint32_t pin)
{
	*ts_con &= ~(0xFU << (pin * 4));
}

static int
ts_get(uint32_t pin)
{
	return (int)((*ts_dat >> pin) & 1U);
}

static int
ts_scl_hi(void)
{
	ts_rel(TS_SCL);
	for (int i = 0; i < 100; i++) {
		delay(2);
		if (ts_get(TS_SCL)) {
			return 0;
		}
	}
	return -1;
}

static int
ts_start(void)
{
	ts_rel(TS_SDA);
	delay(2);
	if (ts_scl_hi() || !ts_get(TS_SDA)) {
		return -1;
	}
	ts_low(TS_SDA);
	delay(2);
	ts_low(TS_SCL);
	delay(2);
	return 0;
}

static void
ts_stop(void)
{
	ts_low(TS_SCL);
	ts_low(TS_SDA);
	delay(2);
	(void)ts_scl_hi();
	ts_rel(TS_SDA);
	delay(2);
}

/* one bit out, the bit on the wire back; -1 = the clock is held */
static int
ts_bit(int out)
{
	if (out) {
		ts_rel(TS_SDA);
	} else {
		ts_low(TS_SDA);
	}
	delay(2);
	if (ts_scl_hi()) {
		return -1;
	}
	int in = ts_get(TS_SDA);
	ts_low(TS_SCL);
	delay(1);
	return in;
}

static int
ts_tx(uint8_t v)
{
	for (int i = 7; i >= 0; i--) {
		if (ts_bit((v >> i) & 1) < 0) {
			return -1;
		}
	}
	return ts_bit(1) == 0 ? 0 : -1;         /* acknowledged */
}

static int
ts_rd(uint8_t reg, uint8_t *buf, int n)
{
	int r = -1;

	if (ts_start() || ts_tx(TS_ADDR << 1) || ts_tx(reg) || ts_start() || ts_tx((TS_ADDR << 1) | 1U)) {
		goto out;
	}
	for (int k = 0; k < n; k++) {
		uint8_t v = 0;
		for (int i = 0; i < 8; i++) {
			int b = ts_bit(1);
			if (b < 0) {
				goto out;
			}
			v = (uint8_t)((v << 1) | b);
		}
		if (ts_bit(k == n - 1) < 0) {
			goto out;
		}
		buf[k] = v;
	}
	r = 0;
out:
	ts_stop();
	return r;
}

static int
ts_wr(uint8_t reg, uint8_t v)
{
	int r = (ts_start() || ts_tx(TS_ADDR << 1) || ts_tx(reg) || ts_tx(v)) ? -1 : 0;

	ts_stop();
	return r;
}

/* start-up: register, bits to change, value; 0xFF = the whole register, 0 = wait that many ms */
static const uint8_t ts_setup[][3] = {
	{ 0x80, 0xFF, 0x01 },   /* power on */
	{ 0xB1, 0xFF, 0x08 },   /* soft reset */
	{ 0x00, 0x00, 2 },
	{ 0xDC, 0xFF, 0x06 }, { 0xDD, 0xFF, 0x00 },     /* step 0: one clear and one wideband diode */
	{ 0x83, 0xFF, 0x32 }, { 0x84, 0xFF, 0x02 },     /* sample time 781 us ... */
	{ 0x85, 0xFF, 0x3E }, { 0x86, 0xFF, 0x00 },     /* ... x 63 = about 50 ms */
	{ 0xD4, 0xFF, 0x44 },                           /* first gain 8x, both */
	{ 0xDF, 0xF0, 0xF0 }, { 0xE1, 0xF0, 0xF0 },     /* automatic gain: saturation and prediction */
	{ 0xE4, 0xFF, 0x01 }, { 0xE6, 0x20, 0x20 },
	{ 0xA9, 0xF0, 0xC0 },                           /* highest gain index 12 */
	{ 0xAC, 0xFF, 19 }, { 0xAD, 0xFF, 0x00 },
	{ 0x80, 0xFF, 0x03 },   /* measure */
};

static int
ts_configure(void)
{
	for (unsigned i = 0; i < sizeof(ts_setup) / sizeof(ts_setup[0]); i++) {
		const uint8_t *s = ts_setup[i];
		uint8_t v = 0;

		if (s[1] == 0) {
			ts_wait(s[2]);
			continue;
		}
		if (s[1] != 0xFF && ts_rd(s[0], &v, 1)) {
			return -1;
		}
		if (ts_wr(s[0], (uint8_t)((v & ~s[1]) | s[2]))) {
			return -1;
		}
	}
	return 0;
}

/* counts at gain index 1, 11 fractional bits. scaled = the chip has already divided the count by 16 (0x94) */
static uint64_t
ts_norm(uint32_t raw, int scaled, uint32_t gain)
{
	uint64_t v = scaled ? raw : (uint64_t)raw << 4;

	return (v << 12) >> (gain > 12 ? 12 : gain);
}

/* millilux = clear x (61 x clear/wideband + 45) / 1024, the ratio held at 15 */
static uint64_t
ts_millilux(uint64_t clear, uint64_t wide)
{
	uint64_t ratio = 15U << 10;

	if (clear == 0) {
		return 0;
	}
	if (wide != 0 && (clear << 10) / wide < ratio) {
		ratio = (clear << 10) / wide;
	}
	return ((clear * (61U * ratio + (45U << 10))) >> 8) * 125U >> 20;
}

struct ts_sample { uint32_t lux, clear, wide; uint8_t status, gains; uint16_t raw0, raw1; };

/* 0 = a sample, 1 = none ready yet, -1 = bus error */
static int
ts_sample(struct ts_sample *o)
{
	uint8_t v, d[4];

	if (ts_rd(0x9D, &v, 1)) {
		return -1;
	}
	if (!(v & 0x40)) {
		return 1;
	}
	if (ts_rd(0x94, &o->status, 1) || ts_rd(0x9B, &o->gains, 1) || ts_rd(0x95, d, 4)) {
		return -1;
	}
	o->raw0 = (uint16_t)(d[0] | d[1] << 8);
	o->raw1 = (uint16_t)(d[2] | d[3] << 8);
	uint64_t c = ts_norm(o->raw0, o->status & 0x04, o->gains & 0x0FU);
	uint64_t w = ts_norm(o->raw1, o->status & 0x02, o->gains >> 4);

	o->lux = (uint32_t)((ts_millilux(c, w) + 500U) / 1000U);
	o->clear = (uint32_t)(c >> 11);
	o->wide = (uint32_t)(w >> 11);
	return 0;
}
/* HOST-TEST-END */

/* 0 = both rails are on at 1.8 V */
static int
ts_power(void)
{
	static const uint8_t ldo[2] = { 0x5E, 0x5F };   /* LDO26, LDO27 */

	for (int i = 0; i < 2; i++) {
		uint8_t v = 0, now = 0;

		if (s21_pmic_rd(0, 1, ldo[i], &v) != 0) {
			ts_log("als: S21ALS125 LDO%d not readable", 26 + i);
			return -1;
		}
		now = v;
		if ((v & 0x3FU) != TS_LDO_1V8) {
			ts_log("als: S21ALS125 LDO%d is %02x, not 1.8 V: left alone, no sensor", 26 + i, v);
			return -1;
		}
		if ((v & 0xC0U) != 0xC0U &&
		    (s21_pmic_wr(0, 1, ldo[i], v | 0xC0U) != 0 || s21_pmic_rd(0, 1, ldo[i], &now) != 0 ||
		    now != (v | 0xC0U))) {
			ts_log("als: S21ALS125 LDO%d did not turn on (%02x -> %02x)", 26 + i, v, now);
			return -1;
		}
		ts_log("als: S21ALS125 LDO%d %02x -> %02x", 26 + i, v, now);
	}
	return 0;
}

static int
ts_attach(void)
{
	uint8_t id[3] = { 0 };

	if (ts_power()) {
		return -1;
	}
	ts_wait(5);
	vm_offset_t m = ml_io_map(TS_PERIC0, 0x1000);
	if (!m) {
		return -1;
	}
	ts_con = (volatile uint32_t *)(m + TS_GPP3);
	ts_dat = (volatile uint32_t *)(m + TS_GPP3 + 4);
	uint32_t con = *ts_con, pud = *(volatile uint32_t *)(m + TS_GPP3 + 8);
	/* input or the I2C function (2) on both pins; anything else = not the bus we think */
	for (uint32_t p = 0; p < 2; p++) {
		uint32_t f = (con >> (p * 4)) & 0xFU;
		if (f != 0 && f != 2) {
			ts_log("als: S21ALS125 gpp3 con %08x: pins in other use, left alone", con);
			return -1;
		}
	}
	ts_rel(TS_SCL);
	ts_rel(TS_SDA);
	delay(20);
	if (!ts_get(TS_SCL) || !ts_get(TS_SDA)) {
		ts_log("als: S21ALS125 bus not idle, con %08x dat %02x pud %08x", con, *ts_dat & 0xFFU, pud);
		*ts_con = con;
		return -1;
	}
	if (ts_rd(0x90, id, 3) || id[2] != 0x5C) {
		ts_log("als: S21ALS125 no TSL2510 (aux %02x rev %02x id %02x, con %08x)", id[0], id[1], id[2], con);
		*ts_con = con;
		return -1;
	}
	ts_log("als: S21ALS125 TSL2510 id %02x rev %02x aux %02x", id[2], id[1], id[0]);
	return 0;
}

static void
ts_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	uint32_t sent = 0, quiet = 0, n = 0, late = 0, fails = 0;
	int have = 0;

	ts_wait(3000);
	if (ts_attach() || ts_configure()) {
		ts_log("als: S21ALS125 off, SweetHIDALS keeps its fixed level");
		return;         /* ends the thread */
	}
	for (;;) {
		struct ts_sample s = { 0 };

		ts_wait(ts_ms);
		int r = ts_sample(&s);
		if (r > 0 && ++late < 10) {
			continue;
		}
		if (r != 0) {           /* bus error, or no sample in ten periods */
			late = 0;
			if (++fails > 20) {
				ts_log("als: S21ALS125 stopped after %u errors", fails);
				return;
			}
			ts_log("als: S21ALS125 %s (%u), starting it again", r > 0 ? "no samples" : "bus error", fails);
			ts_wait(1000);
			(void)ts_configure();
			continue;
		}
		late = 0;
		fails = 0;
		n++;
		if (n <= 5 || n % 600 == 0) {
			ts_log("als: S21ALS125 #%u %u lux (raw %u/%u status %02x gains %02x)", n, s.lux, s.raw0, s.raw1,
			    s.status, s.gains);
		}
		/* to iOS when it moved by more than 5% and 1 lux, and every 10 s */
		uint32_t d = s.lux > sent ? s.lux - sent : sent - s.lux;
		quiet += ts_ms;
		if (!have || d > sent / 20 + 1 || quiet >= 10000) {
			sweet_hid_als(s.lux, s.clear, s.wide, 0, 0);
			sent = s.lux;
			quiet = 0;
			have = 1;
		}
	}
}

void
s21_tsl2510_start(void)
{
	int on = 0;
	thread_t th;

	PE_parse_boot_argn("s21als", &on, sizeof(on));
	if (on != 1) {
		return;
	}
	PE_parse_boot_argn("s21alsms", &ts_ms, sizeof(ts_ms));
	if (ts_ms < 100 || ts_ms > 10000) {
		ts_ms = 500;
	}
	if (kernel_thread_start(ts_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/sweet_tsl2510.c' bsd/conf/files || printf 'bsd/dev/sweet_tsl2510.c\t\tstandard\n' >> bsd/conf/files
