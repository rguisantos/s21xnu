#!/bin/bash
# S21 Ultra hardware video codec (Exynos 2100 MFC core 0): first steps, up to a short test video decoded at boot.
# dxb runs patches/*.sh from the XNU source root before applying *.patch; 0259 brings the headers, 0261 starts it.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/s21_mfc.c <<'EOF_SWEET_SRC'
/*
 * Exynos 2100 video codec (Samsung MFC, IP version 1500010c), core 0 of two: the steps up to a test video decoded.
 * It gives user space nothing; iOS goes on decoding in software whatever happens here.
 *
 * Boot-arg s21mfc=N runs the steps up to N, 25 s after the root is mounted. Without it nothing is mapped or touched.
 *   1  look     the power domain and its clocks in CMU_TOP, read only
 *   2  block    the domain powered, its clock chosen, the clocks requested; the codec's and the SysMMUs' registers read
 *   3  firmware /usr/bin/mfc_fw.bin (the phone's own /vendor/firmware/mfc_fw.bin; never in git) copied to memory, its
 *               signature checked by the hypervisor, the codec's processor started, SYS_INIT, its version
 *   4  decode   two short built-in videos, H.264 and HEVC, six frames of 176x144 each; every frame's CRC-32 against ffmpeg's
 * A step that fails ends it until the next boot. Every wait is bounded. Log lines: "mfc: S21MFC".
 *
 * Hardware facts were read in Samsung's GPL-2.0 kernel for the Exynos 2100 (GoRhanHee/android_kernel_samsung_exynos2100_o1s
 * 5fdc9b765eb3: exynos2100.dts, drivers/media/platform/exynos/mfc, drivers/soc/samsung/{imgloader,exynos-s2mpu,
 * exynos-pd,exynos-pd_el3}.c, cal-if/exynos2100); the code is ours. Not taken from there: the choice of memory.
 * The decode session and the test videos are the Scion Project's (hakios.mfc_*.h, MIT-0, THIRD_PARTY_SCION.md), written for the
 * Galaxy S9's older codec; its registers and commands are at the same addresses in the Exynos 2100's.
 *
 * Memory: 0xA0000000, in the low bank's System RAM of Android's /proc/iomem (92200000-b89fffff), where XNU has nothing. The
 * codec's addresses are 32 bits wide and the SysMMUs are left off, so it sees physical addresses. The firmware gets
 * 1 MB of its own: the hypervisor may take it away from the processor once checked, so it is not touched again.
 * The session (the firmware's context, stream, scratch, motion vectors) and the pictures come after it, up to 16 MB.
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/fcntl.h>
#include <sys/vnode.h>
#include <sys/vnode_internal.h>
#include <sys/proc.h>
#include <sys/uio.h>
#include <kern/kalloc.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <machine/machine_routines.h>
#include <vm/memory_types.h>
#include <pexpert/pexpert.h>
#include <stdarg.h>
#include <libkern/crc.h>
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Weverything"
#include "hakios.mfc_session.h"
#include "hakios.mfc_selftest.h"
#pragma clang diagnostic pop

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern vm_offset_t ml_io_map_unmappable(vm_offset_t phys_addr, vm_size_t size, unsigned int flags);
extern void sweet_mali_log_str(const char *s);
void s21_mfc_start(void);

#define MF_REGS         0x186D0000UL
#define MF_REGS_SIZE    0x10000UL
#define MF_MMU0         0x18670000UL
#define MF_MMU1         0x186A0000UL
#define MF_MMU_SIZE     0x9000UL
#define MF_CMU          0x18600000UL
#define MF_CMU_TOP      0x1A330000UL
#define MF_CMU_SIZE     0x8000UL
#define MF_PMU          0x15860000UL
#define MF_PMU_SIZE     0x4000UL

/* PMU_ALIVE */
#define PMU_MFC0_CONF   0x2780U         /* bit 0: on */
#define PMU_MFC0_STATUS 0x2784U         /* bit 0: is on */
/* CMU_TOP: the codec's source clock */
#define TOP_MUX_MFC0    0x10B8U         /* 2:0 parent, 16 busy */
#define TOP_DIV_MFC0    0x18B0U         /* 3:0 ratio - 1, 16 busy */
#define TOP_GATE_MFC0   0x20BCU         /* 20 manual, 21 on */
/* CMU_MFC0 */
#define CMU_USER_MUX    0x0600U         /* 4: CMU_TOP's clock, not the 26 MHz oscillator's; 16 busy */
#define CMU_DIV_BUSP    0x1800U
#define QCH_CLOCK_REQ   (1U << 1)
#define QCH_STATE       0x4000U         /* from a Q-channel's control to its state */

/* codec registers */
#define R_RISC_ON       0x0000U
#define R_R2H_INT       0x003CU
#define R_H2R_INT       0x0044U
#define R_RISC_BASE     0x0054U
#define R_RESET         0x1070U
#define R_H2R_CMD       0x1100U
#define R_R2H_CMD       0x1104U
#define R_BUS_STATUS    0x7018U
#define R_RPEND         0x7028U
#define R_WPEND         0x702CU
#define R_MFC_OFF       0x7120U
#define R_STATE         0x7124U
#define R_FW_VERSION    0xF000U         /* also the first of 1024 words cleared at a reset */
#define R_CTX_ADDR      0xF014U
#define R_CTX_SIZE      0xF018U
#define R_MFC_VERSION   0xF028U
#define R_ERROR_CODE    0xF074U
#define R_FW_STATUS     0xF0A4U         /* bit 0: the firmware takes a command */
#define CMD_SYS_INIT    1U
#define ANS_SYS_INIT    1U
#define ANS_FW_STATUS   12U
#define ANS_MASK        0x1FFFFU
#define MF_IP_VERSION   0x1500010CU
#define MF_TIMED_OUT    0xFFFFFFFFU

/* SysMMU */
#define M_CTRL          0x0000U         /* bit 0 translates, bit 1 blocks */
#define M_VERSION       0x0034U

/* hypervisor and secure monitor */
#define HVC_FW_AP       0xC6000102ULL   /* let a checked firmware reach its memory */
#define HVC_S2MPU_PD    0xC6000108ULL   /* 1: put a domain's S2MPU state back */
#define HVC_PD_BITMAP   0xC6000109ULL   /* the domains that have an S2MPU */
#define HVC_VERIFY_FW   0xC6000110ULL
#define HVC_NO_S2MPU    0x2003ULL
#define S2MPU_MFC0      2ULL            /* index in the vendor DT's s2mpu subsystem-names; Wi-Fi uses 7 of the same list */
#define SMC_PD_ONOFF    0x82000410ULL
#define SMC_PD_WAKEUP   1ULL
#define SMC_PD_MFC0     0x18610204ULL   /* pd-mfc0's need_smc */
#define SMC_PD_TZPC     2ULL

#define MF_MEM          0xA0000000ULL
#define MF_FW_BYTES     0x100000U       /* 64 KB aligned, as the S2MPU wants */
#define MF_CTX_BYTES    0x8000U
#define MF_MEM_BYTES    0x1000000U
#define MF_HEAD_BYTES   0x200000U       /* the firmware, its context, room to the next MB */
#define MF_SESSION      0x200000U       /* offset: one decode session's own memory */
#define MF_SESSION_BYTES 0xA00000U
#define MF_PICTURES     0xC00000U       /* offset: the decoded pictures */
#define MF_PICTURE_BYTES 0x80000U       /* room of one, both planes */
#define MF_STREAM_BYTES 0x40000U
#define MF_FW_PATH      "/usr/bin/mfc_fw.bin"
#define MF_FW_LEAST     0x10000U

static volatile uint8_t *mf_regs, *mf_mmu0, *mf_mmu1, *mf_cmu, *mf_top, *mf_pmu;
static uint8_t *mf_mem;                 /* MF_MEM, MF_MEM_BYTES of it */
static uint32_t mf_steps;
static uint32_t mf_at = 3;              /* the step mf_stop() speaks of */
static uint32_t mf_error;               /* ERROR_CODE as it was with the last answer */

static void
mf_log(const char *fmt, ...)
{
	char b[240];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static inline uint32_t
mf_rd(volatile uint8_t *b, uint32_t off)
{
	return *(volatile uint32_t *)(b + off);
}

static inline void
mf_wr(volatile uint8_t *b, uint32_t off, uint32_t v)
{
	*(volatile uint32_t *)(b + off) = v;
	__asm__ volatile ("dsb sy" : : : "memory");
}

static void
mf_msleep(uint32_t ms)
{
	uint64_t deadline;

	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &deadline);
	assert_wait_deadline((event_t)&mf_steps, THREAD_UNINT, deadline);
	thread_block(THREAD_CONTINUE_NULL);
}

/* the bits as wanted within ms? */
static bool
mf_wait(volatile uint8_t *b, uint32_t off, uint32_t mask, uint32_t want, uint32_t ms)
{
	for (uint32_t i = 0; i <= ms; i++) {
		if ((mf_rd(b, off) & mask) == want) {
			return true;
		}
		mf_msleep(1);
	}
	return false;
}

static uint64_t
mf_hvc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4)
{
	register uint64_t x0 __asm__("x0") = f;
	register uint64_t x1 __asm__("x1") = a1;
	register uint64_t x2 __asm__("x2") = a2;
	register uint64_t x3 __asm__("x3") = a3;
	register uint64_t x4 __asm__("x4") = a4;

	__asm__ volatile ("dsb sy\n\thvc #0\n\tdsb sy" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3), "+r"(x4) : :
	    "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "cc", "memory");
	return x0;
}

static uint64_t
mf_smc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t *second)
{
	register uint64_t x0 __asm__("x0") = f;
	register uint64_t x1 __asm__("x1") = a1;
	register uint64_t x2 __asm__("x2") = a2;
	register uint64_t x3 __asm__("x3") = a3;
	register uint64_t x4 __asm__("x4") = 0;
	register uint64_t x5 __asm__("x5") = 0;
	register uint64_t x6 __asm__("x6") = 0;
	register uint64_t x7 __asm__("x7") = 0;

	__asm__ volatile ("dsb sy\n\tsmc #0\n\tdsb sy" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3), "+r"(x4), "+r"(x5),
	    "+r"(x6), "+r"(x7) : :
	    "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "cc", "memory");
	*second = x1;
	return x0;
}

/* step 1 */
static bool
mf_look(void)
{
	mf_pmu = (volatile uint8_t *)ml_io_map(MF_PMU, MF_PMU_SIZE);
	mf_top = (volatile uint8_t *)ml_io_map(MF_CMU_TOP, MF_CMU_SIZE);
	if (mf_pmu == NULL || mf_top == NULL) {
		mf_log("mfc: S21MFC 1 FAIL: no mapping");
		return false;
	}
	mf_log("mfc: S21MFC 1 look: domain conf %08x status %08x | clock mux %08x div %08x gate %08x", mf_rd(mf_pmu, PMU_MFC0_CONF),
	    mf_rd(mf_pmu, PMU_MFC0_STATUS), mf_rd(mf_top, TOP_MUX_MFC0), mf_rd(mf_top, TOP_DIV_MFC0), mf_rd(mf_top, TOP_GATE_MFC0));
	return true;
}

/* step 2 */
static const uint16_t mf_qch[] = {
	0x3024, 0x3028, 0x302C, 0x3030,         /* TZPC, the register bus, the two data buses */
	0x3040,                                 /* the codec */
	0x3060, 0x3064, 0x3068, 0x306C,         /* the SysMMUs, both stages */
	0x3070,                                 /* SYSREG */
};

static bool
mf_block(void)
{
	bool was_on = (mf_rd(mf_pmu, PMU_MFC0_STATUS) & 1) != 0;
	uint32_t mux;

	if (!was_on) {
		uint64_t bitmap, pd = 0, r, h = 0;

		mf_wr(mf_pmu, PMU_MFC0_CONF, mf_rd(mf_pmu, PMU_MFC0_CONF) | 1);
		if (!mf_wait(mf_pmu, PMU_MFC0_STATUS, 1, 1, 20)) {
			mf_log("mfc: S21MFC 2 FAIL: the domain does not come on (conf %08x status %08x)", mf_rd(mf_pmu, PMU_MFC0_CONF),
			    mf_rd(mf_pmu, PMU_MFC0_STATUS));
			return false;
		}
		/* what the power-off lost: the bus protection (secure monitor), the S2MPU (hypervisor) */
		bitmap = mf_hvc(HVC_PD_BITMAP, 0, 0, 0, 0);
		r = mf_smc(SMC_PD_ONOFF, SMC_PD_WAKEUP, SMC_PD_MFC0, SMC_PD_TZPC, &pd);
		if (r == 0 && bitmap != ~0ULL && pd < 64 && ((bitmap >> pd) & 1) != 0) {
			h = mf_hvc(HVC_S2MPU_PD, 1, pd, 0, 0);
		}
		mf_log("mfc: S21MFC 2 domain on; monitor %llx (domain %llu) S2MPU bitmap %llx put back %llx", r, pd, bitmap, h);
		if (r != 0 || (h != 0 && h != HVC_NO_S2MPU)) {
			mf_log("mfc: S21MFC 2 FAIL: the protection was not put back; the codec is left alone");
			return false;
		}
	}
	mf_cmu = (volatile uint8_t *)ml_io_map(MF_CMU, MF_CMU_SIZE);
	mf_regs = (volatile uint8_t *)ml_io_map(MF_REGS, MF_REGS_SIZE);
	mf_mmu0 = (volatile uint8_t *)ml_io_map(MF_MMU0, MF_MMU_SIZE);
	mf_mmu1 = (volatile uint8_t *)ml_io_map(MF_MMU1, MF_MMU_SIZE);
	if (mf_cmu == NULL || mf_regs == NULL || mf_mmu0 == NULL || mf_mmu1 == NULL) {
		mf_log("mfc: S21MFC 2 FAIL: no mapping");
		return false;
	}
	mux = mf_rd(mf_cmu, CMU_USER_MUX);
	if ((mux & (1U << 4)) == 0) {
		mf_wr(mf_cmu, CMU_USER_MUX, mux | (1U << 4));
	}
	if (!mf_wait(mf_cmu, CMU_USER_MUX, 1U << 16, 0, 20)) {
		mf_log("mfc: S21MFC 2 FAIL: the clock mux stays busy (%08x)", mf_rd(mf_cmu, CMU_USER_MUX));
		return false;
	}
	mf_log("mfc: S21MFC 2 the domain was %s; user mux %08x -> %08x busp div %08x, codec Q-channel %08x state %08x",
	    was_on ? "on" : "off", mux, mf_rd(mf_cmu, CMU_USER_MUX), mf_rd(mf_cmu, CMU_DIV_BUSP), mf_rd(mf_cmu, 0x3040),
	    mf_rd(mf_cmu, 0x3040 + QCH_STATE));
	for (unsigned i = 0; i < sizeof(mf_qch) / sizeof(mf_qch[0]); i++) {
		mf_wr(mf_cmu, mf_qch[i], mf_rd(mf_cmu, mf_qch[i]) | QCH_CLOCK_REQ);
	}
	mf_msleep(1);
	/* the SysMMUs first: their answer says that the domain's register bus works */
	mf_log("mfc: S21MFC 2 sysmmu0 version %08x ctrl %08x, sysmmu1 version %08x ctrl %08x", mf_rd(mf_mmu0, M_VERSION),
	    mf_rd(mf_mmu0, M_CTRL), mf_rd(mf_mmu1, M_VERSION), mf_rd(mf_mmu1, M_CTRL));
	mf_log("mfc: S21MFC 2 codec: risc %08x state %08x bus %08x pending %08x/%08x base %08x fw %08x version %08x", mf_rd(mf_regs, R_RISC_ON),
	    mf_rd(mf_regs, R_STATE), mf_rd(mf_regs, R_BUS_STATUS), mf_rd(mf_regs, R_RPEND), mf_rd(mf_regs, R_WPEND),
	    mf_rd(mf_regs, R_RISC_BASE), mf_rd(mf_regs, R_FW_VERSION), mf_rd(mf_regs, R_MFC_VERSION));
	return true;
}

/* step 3 */
static uint32_t
mf_read_firmware(uint8_t *buf, uint32_t room)
{
	vfs_context_t ctx = vfs_context_kernel();
	vnode_t vp = NULLVP;
	uint32_t total = 0;
	uint8_t more;
	int resid = 0;
	int e = vnode_open(MF_FW_PATH, FREAD | O_NOFOLLOW, 0, 0, &vp, ctx);

	if (e != 0) {
		mf_log("mfc: S21MFC 3 no %s (%d)", MF_FW_PATH, e);
		return 0;
	}
	while (total < room) {
		int chunk = (int)MIN(room - total, 65536U);

		resid = 0;
		e = vn_rdwr(UIO_READ, vp, (caddr_t)(buf + total), chunk, (off_t)total, UIO_SYSSPACE, IO_NOAUTH,
		    vfs_context_ucred(ctx), &resid, vfs_context_proc(ctx));
		if (e != 0 || resid == chunk) {
			break;
		}
		total += (uint32_t)(chunk - resid);
	}
	if (e == 0 && total == room) {
		resid = 0;
		e = vn_rdwr(UIO_READ, vp, (caddr_t)&more, 1, (off_t)room, UIO_SYSSPACE, IO_NOAUTH, vfs_context_ucred(ctx), &resid,
		    vfs_context_proc(ctx));
		if (e == 0 && resid == 0) {
			e = EFBIG;
		}
	}
	vnode_close(vp, FREAD, ctx);
	if (e != 0 || total < MF_FW_LEAST || (total & 3) != 0) {
		mf_log("mfc: S21MFC 3 %s is not usable: error %d, %u bytes", MF_FW_PATH, e, total);
		return 0;
	}
	return total;
}

/* the firmware's answer, or MF_TIMED_OUT */
static uint32_t
mf_answer(uint32_t ms)
{
	uint32_t a;

	mf_error = 0;
	for (uint32_t i = 0; mf_rd(mf_regs, R_R2H_INT) == 0; i++) {
		if (i >= ms) {
			return MF_TIMED_OUT;
		}
		mf_msleep(1);
	}
	a = mf_rd(mf_regs, R_R2H_CMD) & ANS_MASK;
	mf_error = mf_rd(mf_regs, R_ERROR_CODE);
	mf_wr(mf_regs, R_R2H_CMD, 0);
	mf_wr(mf_regs, R_R2H_INT, 0);
	return a;
}

static bool
mf_command(uint32_t cmd)
{
	mf_wr(mf_regs, R_R2H_CMD, 0);
	if (!mf_wait(mf_regs, R_FW_STATUS, 1, 1, 1000)) {
		return false;
	}
	mf_wr(mf_regs, R_H2R_CMD, cmd);
	mf_wr(mf_regs, R_H2R_INT, 1);
	return true;
}

static void
mf_stop(const char *why, uint32_t got)
{
	mf_log("mfc: S21MFC %u FAIL: %s (answer %x error %x) risc %08x state %08x bus %08x pending %08x/%08x fw status %08x", mf_at, why, got, mf_error,
	    mf_rd(mf_regs, R_RISC_ON), mf_rd(mf_regs, R_STATE), mf_rd(mf_regs, R_BUS_STATUS), mf_rd(mf_regs, R_RPEND),
	    mf_rd(mf_regs, R_WPEND), mf_rd(mf_regs, R_FW_STATUS));
	(void)mf_wait(mf_regs, R_BUS_STATUS, 0xFFFFFFFFU, 0, 100);
	mf_wr(mf_regs, R_RISC_ON, 0);
}

/* before the block is powered, as Samsung's loader does: the image in place and its signature checked */
static bool
mf_load(void)
{
	uint8_t *buf = kalloc_data(MF_FW_BYTES, Z_WAITOK | Z_ZERO);
	uint32_t bytes;
	uint64_t r;

	if (buf == NULL) {
		return false;
	}
	bytes = mf_read_firmware(buf, MF_FW_BYTES);
	mf_mem = bytes == 0 ? NULL : (uint8_t *)ml_io_map_unmappable((vm_offset_t)MF_MEM, MF_MEM_BYTES, VM_WIMG_WCOMB);
	if (mf_mem == NULL) {
		kfree_data(buf, MF_FW_BYTES);
		return false;
	}
	for (uint32_t i = 0; i < MF_FW_BYTES; i += 8) {         /* the rest of the megabyte is zeros */
		*(volatile uint64_t *)(void *)(mf_mem + i) = *(uint64_t *)(void *)(buf + i);
	}
	for (uint32_t i = MF_FW_BYTES; i < MF_HEAD_BYTES; i += 8) {
		*(volatile uint64_t *)(void *)(mf_mem + i) = 0;
	}
	__asm__ volatile ("dsb sy" : : : "memory");
	kfree_data(buf, MF_FW_BYTES);
	r = mf_hvc(HVC_VERIFY_FW, S2MPU_MFC0, MF_MEM, bytes, MF_FW_BYTES);
	mf_log("mfc: S21MFC 3 firmware %u bytes at %llx: signature check %llx%s", bytes, MF_MEM, r, r == 0 ? " (good)" : " (refused)");
	return r == 0;
}

static bool
mf_firmware(void)
{
	uint32_t a, v;
	uint64_t r = mf_hvc(HVC_FW_AP, S2MPU_MFC0, 0, 0, 0);

	if (r != 0) {
		mf_log("mfc: S21MFC 3 FAIL: the hypervisor gives the firmware no memory (%llx)", r);
		return false;
	}
	/* addresses are physical: neither SysMMU translates or blocks */
	mf_wr(mf_mmu0, M_CTRL, mf_rd(mf_mmu0, M_CTRL) & ~3U);
	mf_wr(mf_mmu1, M_CTRL, mf_rd(mf_mmu1, M_CTRL) & ~3U);

	mf_wr(mf_regs, R_R2H_CMD, 0);
	mf_wr(mf_regs, R_H2R_CMD, 0);
	for (uint32_t i = 0; i < 1024; i++) {
		*(volatile uint32_t *)(mf_regs + R_FW_VERSION + i * 4) = 0;
	}
	mf_wr(mf_regs, R_RESET, 0x1FFF);
	mf_wr(mf_regs, R_RESET, 0);
	mf_wr(mf_regs, R_RISC_BASE, (uint32_t)MF_MEM);
	mf_wr(mf_regs, R_RISC_ON, 1);
	mf_wr(mf_regs, R_MFC_OFF, 0);
	if ((a = mf_answer(1000)) != ANS_FW_STATUS) {
		mf_stop("the firmware does not start", a);
		return false;
	}
	mf_wr(mf_regs, R_CTX_ADDR, (uint32_t)(MF_MEM + MF_FW_BYTES));
	mf_wr(mf_regs, R_CTX_SIZE, MF_CTX_BYTES);
	if (!mf_command(CMD_SYS_INIT)) {
		mf_stop("the firmware takes no command", 0);
		return false;
	}
	a = mf_answer(1000);
	if (a != ANS_SYS_INIT || mf_error != 0) {
		mf_stop("SYS_INIT", a);
		return false;
	}
	v = mf_rd(mf_regs, R_FW_VERSION);
	a = mf_rd(mf_regs, R_MFC_VERSION);
	mf_log("mfc: S21MFC 3 PASS: the firmware runs, date %02x-%02x-%02x (%08x), codec version %08x%s", (v >> 16) & 0xff, (v >> 8) & 0xff,
	    v & 0xff, v, a, a == MF_IP_VERSION ? "" : ", not the 1500010c expected");
	return a == MF_IP_VERSION;
}

/* step 4: what the Scion Project's session asks of the block */
static bool mf_refused;                 /* the last command was not taken */

static uint32_t
mf_io_rd(__unused void *ctx, uint32_t reg)
{
	return mf_rd(mf_regs, reg);
}

static void
mf_io_wr(__unused void *ctx, uint32_t reg, uint32_t v)
{
	if (reg == R_H2R_CMD) {
		/* unlike the S9's, this firmware says when it takes a command, and Samsung's driver waits for that */
		mf_refused = !mf_wait(mf_regs, R_FW_STATUS, 1, 1, 1000);
	}
	if (mf_refused && (reg == R_H2R_CMD || reg == R_H2R_INT)) {
		return;
	}
	mf_wr(mf_regs, reg, v);
}

static uint32_t
mf_io_answer(__unused void *ctx, uint32_t ms, __unused bool patient, uint32_t *error)
{
	uint32_t a = mf_refused ? MF_TIMED_OUT : mf_answer(ms);

	*error = a == MF_TIMED_OUT ? 0 : mf_error;
	return a == MF_TIMED_OUT ? 0 : a;
}

static void
mf_io_clear(__unused void *ctx, uint32_t at, uint32_t bytes)
{
	uint64_t off = (uint64_t)at - MF_MEM;

	if (at < MF_MEM + MF_SESSION || off + bytes > MF_MEM_BYTES) {
		return;                 /* never the firmware's */
	}
	for (uint32_t i = 0; i < bytes; i += 8) {
		*(volatile uint64_t *)(void *)(mf_mem + off + i) = 0;
	}
	__asm__ volatile ("dsb sy" : : : "memory");
}

static void
mf_io_say(__unused void *ctx, const char *text)
{
	mf_log("mfc: S21MFC 4 %s", text);
}

static const struct mfc_io mf_io = {
	.ctx = NULL, .rd = mf_io_rd, .wr = mf_io_wr, .answer = mf_io_answer, .clear = mf_io_clear, .say = mf_io_say,
};

/* the session's stream buffer: `bytes` of stream, then zeros where the firmware may read past them */
static void
mf_give(const struct mfc_session *s, const uint8_t *from, uint32_t bytes)
{
	volatile uint8_t *to = mf_mem + (s->cpb_at - MF_MEM);

	for (uint32_t i = 0; i < bytes; i++) {
		to[i] = from[i];
	}
	for (uint32_t i = bytes; i < bytes + MFC_STREAM_PAD; i++) {
		to[i] = 0;
	}
	__asm__ volatile ("dsb sy" : : : "memory");
}

/* a picture's CRC-32 as the test videos' tables have it: the rows of luma, then those of interleaved chroma */
static uint32_t
mf_picture_crc(const struct mfc_session *s, uint32_t picture)
{
	const uint8_t *y = mf_mem + MF_PICTURES + picture * MF_PICTURE_BYTES, *uv = y + s->plane0;
	uint32_t crc = 0;

	for (uint32_t row = 0; row < s->crop_h; row++) {
		crc = crc32(crc, y + (s->crop_y + row) * s->stride + s->crop_x, s->crop_w);
	}
	for (uint32_t row = 0; row < s->crop_h / 2; row++) {
		crc = crc32(crc, uv + (s->crop_y / 2 + row) * s->stride + s->crop_x, s->crop_w);
	}
	return crc;
}

/* 0, or what failed first */
static int
mf_play(struct mfc_session *s, uint32_t codec, const char **where, uint32_t *right)
{
	const struct mfc_selftest t = mfc_selftest_of(codec);
	struct mfc_stream_info info;
	struct mfc_frame_result r;
	uint32_t head = mfc_selftest_header_bytes(codec);
	int e;

	*right = 0;
	*where = "the test video's own header";
	if (head == 0 || (e = mfc_stream_probe(codec, t.stream, head, &info)) != 0) {
		return EINVAL;
	}
	*where = "OPEN_INSTANCE";
	if ((e = mfc_session_open(s, &mf_io, codec, MF_MEM + MF_SESSION, MF_SESSION_BYTES, MF_STREAM_BYTES)) != 0) {
		return e;
	}
	(void)mfc_session_decode_order(s);
	*where = "SEQ_HEADER";
	mf_give(s, t.stream, head);
	if ((e = mfc_session_header(s, &mf_io, head, &info)) != 0) {
		return e;
	}
	mf_log("mfc: S21MFC 4 %s: %ux%u shown %ux%u, stride %u, planes %u + %u, %u pictures held at least, %u + %u x %u bytes of its own",
	    t.name, s->width, s->height, s->crop_w, s->crop_h, s->stride, s->plane0, s->plane1, s->min_dpb, s->scratch, s->mv_count,
	    s->mv_bytes);
	*where = "a picture larger than its room";
	if ((uint64_t)s->plane0 + s->plane1 > MF_PICTURE_BYTES || s->crop_w != MFC_SELFTEST_WIDTH || s->crop_h != MFC_SELFTEST_HEIGHT) {
		return EFBIG;
	}
	*where = "INIT_BUFFERS";
	if ((e = mfc_session_buffers(s, &mf_io)) != 0) {
		return e;
	}
	*where = "a frame";
	/* each picture has a place of its own: none is given twice, whatever the firmware still refers to */
	for (uint32_t i = 0; i < MFC_SELFTEST_FRAMES; i++) {
		uint32_t at = (uint32_t)MF_MEM + MF_PICTURES + i * MF_PICTURE_BYTES, bytes = t.units[i + 1] - t.units[i], crc;

		mf_io_clear(NULL, at, MF_PICTURE_BYTES);
		mf_give(s, t.stream + t.units[i], bytes);
		if ((e = mfc_session_frame(s, &mf_io, bytes, 100 + i, i == 0 ? MFC_FRAME_SYNC : 0, at, at + s->plane0, &r)) != 0) {
			mf_log("mfc: S21MFC 4 %s frame %u: failure %d, error %x", t.name, i, e, r.error_code);
			return e;
		}
		__asm__ volatile ("dsb sy" : : : "memory");
		crc = mf_picture_crc(s, i);
		if (r.shown && !r.shown_damaged && r.shown_tag == 100 + i && crc == t.crc[i]) {
			(*right)++;
		}
		mf_log("mfc: S21MFC 4 %s frame %u: CRC %08x %s; %s, tag %u, error %x, held %x", t.name, i, crc,
		    crc == t.crc[i] ? "right" : "WRONG", !r.shown ? "not shown" : r.shown_damaged ? "damaged" : "shown", r.shown_tag,
		    r.error_code, r.held);
	}
	return 0;
}

static bool
mf_decode(void)
{
	static struct mfc_session s;
	bool all = true;

	mf_at = 4;
	memset(&s, 0, sizeof(s));
	for (uint32_t codec = MFC_STREAM_H264; codec <= MFC_STREAM_HEVC; codec++) {
		const char *name = mfc_selftest_of(codec).name, *where = "";
		uint32_t right = 0;
		int e = mf_play(&s, codec, &where, &right), c;

		if (e != 0) {
			mf_log("mfc: S21MFC 4 %s stopped at %s: %d, error %x", name, where, e, mf_error);
		}
		c = mfc_session_close(&s, &mf_io);
		mf_log("mfc: S21MFC 4 %s %s: %u of %u frames right", name, e == 0 && c == 0 && right == MFC_SELFTEST_FRAMES ? "PASS" : "FAIL",
		    right, MFC_SELFTEST_FRAMES);
		if (c != 0) {
			mf_stop("the firmware is not understood any more", 0);
			return false;
		}
		all = all && e == 0 && right == MFC_SELFTEST_FRAMES;
	}
	return all;
}

static void
mf_thread(__unused void *arg, __unused wait_result_t w)
{
	bool ok;

	while (rootvnode == NULLVP) {
		mf_msleep(500);
	}
	mf_msleep(25000);
	mf_log("mfc: S21MFC s21mfc=%u", mf_steps);
	ok = mf_look();
	if (ok && mf_steps >= 2) {
		/* without a good firmware the block is still looked at, as with s21mfc=2 */
		bool loaded = mf_steps >= 3 && mf_load();

		ok = mf_block();
		if (ok && mf_steps >= 3) {
			ok = loaded && mf_firmware();
		}
		if (ok && mf_steps >= 4) {
			ok = mf_decode();
		}
	}
	mf_log("mfc: S21MFC end: %s", ok ? "every step asked for passed" : "stopped; video stays in software");
}

void
s21_mfc_start(void)
{
	thread_t th;

	PE_parse_boot_argn("s21mfc", &mf_steps, sizeof(mf_steps));
	if (mf_steps < 1 || mf_steps > 4) {
		return;
	}
	if (kernel_thread_start(mf_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/s21_mfc.c' bsd/conf/files || printf 'bsd/dev/s21_mfc.c\t\tstandard\n' >> bsd/conf/files
