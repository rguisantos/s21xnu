#!/bin/bash
# S21 Ultra modem (Shannon S5123), second step: power on for a moment, read the state, power off. Started by 0283.
# dxb runs patches/*.sh from the XNU source root before applying *.patch.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/sweet_modem_power.c <<'EOF_SWEET_SRC'
/*
 * S21 Ultra (SM-G998B, board p3s) modem, stage 2: power on for a moment, read the power state, power off.
 *
 * No firmware is loaded, so the modem runs nothing and there is no radio. No partition is read or written, and the CP
 * memory (0x880000000, 0x890000000) and AP2CP_CFG (0x14020000) are not touched.
 *
 * The order is the EVT1 one of Samsung's released kernel, taken as facts (S21-baremetal docs/modem-s5123-p3s.md); the
 * code is ours. CP_CONFIGURATION bit 0 without the steps before it hangs the power firmware (APM), which also serves the
 * PMIC, the RTC and the power key, until a reboot. So every step has to succeed before the next one, every wait ends
 * after 200 ms, and nothing is written unless
 *   - the chip is EVT1 and the modem is off;
 *   - the APM answers a PMIC register read (a read only, before, during and after).
 *
 * As in Samsung's power off, SYSTEM_OUT bit 9, CP_OUT bit 22 and CP_CTRL_S bit 3 stay set until the next reboot.
 *
 * Boot-args: s21cp=2 turns it on (default off: nothing is read or written), s21cpwait=N seconds before it starts
 * (default 30, 1-600). It runs once per boot.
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
extern int s21_pmic_rd(unsigned speedy, unsigned type, unsigned reg, uint8_t *val);
void s21_modem_power_start(void);

#define PW_PMU          0x15860000U
#define PW_CHIPID       0x10000000U

#define PW_VGPIO        0x0A10U         /* bit 29: the modem's supplies are up */
#define PW_CONF         0x3900U         /* bit 0: power request */
#define PW_STATUS       0x3904U         /* bit 0: powered */
#define PW_OUT          0x3920U         /* bit 22: needed before the request; bit 16: dump option, off */
#define PW_IN           0x3924U         /* bit 4: the modem's side is ready */
#define PW_SYSOUT       0x3C20U         /* bit 9: asks for the supplies */

/* CP_CTRL_S is only reachable through the secure monitor */
#define PW_SMC          0x82000700ULL
#define PW_SMC_READ     3ULL
#define PW_SMC_WRITE    4ULL
#define PW_SMC_CTRL_S   0ULL

#define PW_WAIT_US      200000U
#define PW_POLL_US      20U
#define PW_ON_MS        50U

static vm_offset_t pw_pmu, pw_chipid;
static int pw_chan;

static void
pw_log(const char *fmt, ...)
{
	char b[190];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static void
pw_sleep(unsigned ms)
{
	uint64_t dl;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &dl);
	(void)assert_wait_deadline(&pw_chan, THREAD_UNINT, dl);
	thread_block(THREAD_CONTINUE_NULL);
}

static uint32_t
pw_rd(uint32_t off)
{
	return *(const volatile uint32_t *)(pw_pmu + off);
}

static uint32_t
pw_chip_rev(void)
{
	return *(const volatile uint32_t *)(pw_chipid + 0x10);
}

static void
pw_wr(uint32_t off, uint32_t val)
{
	*(volatile uint32_t *)(pw_pmu + off) = val;
	__builtin_arm_dsb(0xf);
}

static uint64_t
pw_smc(uint64_t a1, uint64_t a2, uint64_t a3)
{
	register uint64_t x0 __asm__("x0") = PW_SMC;
	register uint64_t x1 __asm__("x1") = a1;
	register uint64_t x2 __asm__("x2") = a2;
	register uint64_t x3 __asm__("x3") = a3;
	register uint64_t x4 __asm__("x4") = 0;
	register uint64_t x5 __asm__("x5") = 0;
	register uint64_t x6 __asm__("x6") = 0;
	register uint64_t x7 __asm__("x7") = 0;
	__asm__ volatile ("smc #0"
	    : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3), "+r"(x4), "+r"(x5), "+r"(x6), "+r"(x7)
	    :: "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "memory");
	return x0;
}

/* HOST-TEST-BEGIN: tools/test_modem_power.py compiles from here to HOST-TEST-END */
static void
pw_state(const char *when)
{
	pw_log("cp: S21CP2 %s: conf %08x status %08x out %08x in %08x sysout %08x vgpio %08x", when, pw_rd(PW_CONF),
	    pw_rd(PW_STATUS), pw_rd(PW_OUT), pw_rd(PW_IN), pw_rd(PW_SYSOUT), pw_rd(PW_VGPIO));
}

/* does the power firmware still answer? A read of the S2MPS23's revision; 0 = yes */
static int
pw_apm(const char *when)
{
	uint8_t v = 0;
	int e = s21_pmic_rd(0, 0, 0x0D, &v);

	pw_log("cp: S21CP2 %s: power firmware %s (%d, %02x)", when, e ? "DOES NOT ANSWER" : "answers", e, v);
	return e;
}

/* the line goes out before the store, so that the log of a hang names the step */
static void
pw_set(const char *name, uint32_t off, uint32_t mask, uint32_t val)
{
	uint32_t old = pw_rd(off), new = (old & ~mask) | val;

	pw_log("cp: S21CP2 write %s %08x -> %08x", name, old, new);
	pw_wr(off, new);
}

static int
pw_until(const char *name, uint32_t off, uint32_t mask, uint32_t val)
{
	uint32_t v = 0;

	for (uint32_t us = 0; us <= PW_WAIT_US; us += PW_POLL_US) {
		v = pw_rd(off);
		if ((v & mask) == val) {
			pw_log("cp: S21CP2 wait %s %08x ok, about %u us", name, v, us);
			return 0;
		}
		delay(PW_POLL_US);
	}
	pw_log("cp: S21CP2 wait %s %08x TIMED OUT", name, v);
	return -1;
}

static int
pw_ctrl_read(uint32_t *val)
{
	uint64_t lo = pw_smc(PW_SMC_READ, 0, PW_SMC_CTRL_S), hi;

	if (lo & 0xFFFF) {
		pw_log("cp: S21CP2 CP_CTRL_S low half refused, %llx", (unsigned long long)lo);
		return -1;
	}
	hi = pw_smc(PW_SMC_READ, 1, PW_SMC_CTRL_S);
	if (hi & 0xFFFF) {
		pw_log("cp: S21CP2 CP_CTRL_S high half refused, %llx", (unsigned long long)hi);
		return -1;
	}
	*val = (uint32_t)((hi >> 16) & 0xFFFF) << 16 | (uint32_t)((lo >> 16) & 0xFFFF);
	return 0;
}

/* CP_CTRL_S bit 3 = 1, and it must read back */
static int
pw_ctrl_set(void)
{
	uint32_t old, now;
	uint64_t r;

	if (pw_ctrl_read(&old)) {
		return -1;
	}
	pw_log("cp: S21CP2 write CP_CTRL_S %08x -> %08x", old, old | 8);
	r = pw_smc(PW_SMC_WRITE, old | 8, PW_SMC_CTRL_S);
	if (r) {
		pw_log("cp: S21CP2 CP_CTRL_S write refused, %llx", (unsigned long long)r);
		return -1;
	}
	if (pw_ctrl_read(&now) || !(now & 8)) {
		pw_log("cp: S21CP2 CP_CTRL_S did not keep bit 3");
		return -1;
	}
	return 0;
}

/* 0 = powered. On an error the power request is never left set; before the request there is nothing to take back. */
static int
pw_on(void)
{
	pw_set("CP_OUT", PW_OUT, 1U << 16, 0);
	if (pw_ctrl_set()) {
		return -1;
	}
	pw_set("SYSTEM_OUT", PW_SYSOUT, 1U << 9, 1U << 9);
	if (pw_until("VGPIO", PW_VGPIO, 1U << 29, 1U << 29)) {
		return -1;
	}
	delay(280);
	pw_set("CP_OUT", PW_OUT, 1U << 22, 1U << 22);
	if (!(pw_rd(PW_SYSOUT) & 1U << 9) || !(pw_rd(PW_OUT) & 1U << 22)) {
		pw_log("cp: S21CP2 a register did not keep its bit: no power request");
		return -1;
	}
	pw_set("CP_CONFIGURATION", PW_CONF, 1, 1);
	if (pw_until("CP_STATUS", PW_STATUS, 1, 1) || pw_until("CP_IN", PW_IN, 1U << 4, 1U << 4)) {
		return -1;
	}
	return 0;
}

static int
pw_off(void)
{
	pw_set("CP_OUT", PW_OUT, 1U << 16, 0);
	pw_set("CP_CONFIGURATION", PW_CONF, 1, 0);
	return pw_until("CP_STATUS", PW_STATUS, 1, 0);
}

static void
pw_run(void)
{
	uint32_t rev = pw_chip_rev();
	int on, off = 0, apm;

	pw_log("cp: S21CP2 chip rev %08x", rev);
	pw_state("before");
	if (((rev >> 20) & 0xF) != 1) {
		pw_log("cp: S21CP2 stop: not EVT1, nothing was written");
		return;
	}
	if ((pw_rd(PW_CONF) & 1) || (pw_rd(PW_STATUS) & 1)) {
		pw_log("cp: S21CP2 stop: the modem is already on, nothing was written");
		return;
	}
	if (pw_apm("before")) {
		pw_log("cp: S21CP2 stop: no power firmware, nothing was written");
		return;
	}

	on = pw_on();
	pw_state(on ? "power on FAILED" : "on");
	if (!on) {
		(void)pw_apm("on");
		pw_sleep(PW_ON_MS);
		pw_state("on, later");
	}
	if (!on || (pw_rd(PW_CONF) & 1)) {
		off = pw_off();
	}
	pw_state("after");
	apm = pw_apm("after");
	pw_log("cp: S21CP2 done: power on %s, power off %s, power firmware %s", on ? "FAILED" : "ok", off ? "FAILED" : "ok",
	    apm ? "FAILED" : "ok");
}
/* HOST-TEST-END */

static void
pw_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	int secs = 30;

	PE_parse_boot_argn("s21cpwait", &secs, sizeof(secs));
	if (secs < 1 || secs > 600) {
		secs = 30;
	}
	pw_sleep((unsigned)secs * 1000);

	pw_chipid = ml_io_map(PW_CHIPID, 0x1000);
	pw_pmu = ml_io_map(PW_PMU, 0x4000);
	if (!pw_chipid || !pw_pmu) {
		pw_log("cp: S21CP2 no memory");
		return;
	}
	pw_run();
}

/* from the disk driver's start (0283) */
void
s21_modem_power_start(void)
{
	int on = 0;
	thread_t th;

	PE_parse_boot_argn("s21cp", &on, sizeof(on));
	if (on != 2) {
		return;
	}
	if (kernel_thread_start(pw_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/sweet_modem_power.c' bsd/conf/files || printf 'bsd/dev/sweet_modem_power.c\t\tstandard\n' >> bsd/conf/files
