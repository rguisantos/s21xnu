#!/bin/bash
# S21 Ultra loudspeaker: ABOX played by the kernel (no DSP) into the CS35L41 amplifiers. Off unless s21snd=N (0261 starts it).
# dxb runs patches/*.sh from the XNU source root before applying *.patch.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/s21_sound.c <<'EOF_SWEET_SRC'
/*
 * S21 Ultra (SM-G998B, board p3s) loudspeaker bring-up.
 *
 * Path: RDMA8 (DMA) > SIFS1 (mixer) > UAIF2 (serial port, 48 kHz, 2 slots of 32 bits, BCLK 3.072 MHz) > two CS35L41
 * amplifiers. Samsung's audio DSP (Calliope) is never started. Without its signed firmware the hypervisor hands the audio
 * DMA zeros instead of memory, so calliope_sram.bin is copied to the audio SRAM and shown to the hypervisor, which checks
 * the signature and opens the memory. The file is the phone's own (/vendor/firmware), brought by the boot image in
 * /chosen s21-calliope (tools/swap_kernel.py --calliope); it is in no repository.
 *
 * Boot-arg s21snd=N, each step after the ones before it, in one thread, once per boot (default 0: nothing is touched):
 *   1  look: the amplifiers' 1.8 V rail, the audio power domain, the firmware file, the amplifiers' ids over I2C
 *   2  + audio block powered, firmware checked, memory opened
 *   3  + clocks, routing and a DMA of silence, its speed measured; the amplifiers stay in reset
 *   4  + four short 1 kHz tones, each louder, on one speaker (heard on this phone, log 149)
 *   5  steps 1-3, then what iOS plays: SweetAudio.driver (audio/SweetAudio.c) writes it to /dev/s21-sound. No tones
 * s21sndamp=1 (default, bottom speaker), 2 (top speaker, which is also the earpiece) or, with step 5, 3 (both, in stereo). s21sndwait=S: seconds before the
 * start (default 40, 5-600), so that iOS is up and the log is running. s21sndtop=D: with step 5 no sample leaves for the
 * amplifier above D dB under full scale (default 12, the loudest of step 4's tones; 4-40). s21sndgain=G: G dB more of analog
 * gain (default 0, 0-8). The S21+ port (t2s) plays both speakers at One UI's own levels, 3.4 dB under full scale and 14 dB of this
 * gain; the loudest that can be asked for here, 4 and 8, is 6.6 dB below that.
 *
 * Every access that could hang the bus is announced first ("S21SND > ..."): if the phone stops, the last such line in the
 * log says where. Every wait ends. After any failure the DMA is stopped and both amplifiers are put back in reset.
 *
 * NEVER write S2MPS23 LDO2 (0x44), the amplifiers' supply: changing its mode reset this phone under Linux. It is read,
 * and the driver gives up if it is not on at 1.8 V. NEVER call HVC 0xC6000108 (S2MPU restore) without a backup before it.
 *
 * Facts (addresses, registers, order, values) read in jimmycarles9991-glitch/t2s-mainline-linux (GPL-2.0, heard on an
 * S21+), omnipha/linux-samsung-s21-exynos2100 (GPL-2.0, measured on this SM-G998B) and jesvi-eulah/Jesvi-iOS (the
 * amplifier's set-up). The code is ours.
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <kern/clock.h>
#include <sys/conf.h>
#include <sys/uio.h>
#include <miscfs/devfs/devfs.h>
#include <kern/kalloc.h>
#include <kern/locks.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <libkern/crypto/sha2.h>
#include <machine/machine_routines.h>
#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
#include <stdarg.h>

extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
extern void sweet_mali_log_str(const char *s);
extern int s21_pmic_rd(unsigned speedy, unsigned type, unsigned reg, uint8_t *val);
void s21_sound_start(void);
void s21_sound_quiet(void);

static int sn_level, sn_amp = 1, sn_wait_s = 40, sn_top = 12, sn_gain;
static uint8_t *sn_blob;
static uint32_t sn_blob_size;
static int sn_chan;

static void sn_log(const char *fmt, ...) __printflike(1, 2);
static void
sn_log(const char *fmt, ...)
{
	char b[180];
	va_list ap;
	int n = snprintf(b, sizeof(b), "snd: S21SND ");
	va_start(ap, fmt);
	vsnprintf(b + n, sizeof(b) - (size_t)n, fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static LCK_GRP_DECLARE(sp_grp, "s21-sound");
static LCK_MTX_DECLARE(sp_mtx, &sp_grp);
static int sp_event;

static void
sp_lock(void)
{
	lck_mtx_lock(&sp_mtx);
}

static void
sp_unlock(void)
{
	lck_mtx_unlock(&sp_mtx);
}

static void
sp_wake(void)
{
	thread_wakeup((event_t)&sp_event);
}

static void
sn_wait(unsigned ms)
{
	uint64_t dl;
	clock_interval_to_deadline(ms, NSEC_PER_MSEC, &dl);
	(void)assert_wait_deadline(&sn_chan, THREAD_UNINT, dl);
	thread_block(THREAD_CONTINUE_NULL);
}

static uint64_t
sp_now_ns(void)
{
	uint64_t ns;
	absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
	return ns;
}

static uint64_t
sn_now_us(void)
{
	uint64_t ns;
	absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
	return ns / 1000;
}

static uint64_t
sn_hvc(uint64_t fid, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4)
{
	register uint64_t x0 __asm__("x0") = fid;
	register uint64_t x1 __asm__("x1") = a1;
	register uint64_t x2 __asm__("x2") = a2;
	register uint64_t x3 __asm__("x3") = a3;
	register uint64_t x4 __asm__("x4") = a4;

	__asm__ volatile("dsb sy\n\thvc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3), "+r"(x4) : :
	    "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "cc", "memory");
	return x0;
}

static uint32_t
sn_rd(vm_offset_t base, uint32_t off)
{
	return *(volatile uint32_t *)(base + off);
}

static void
sn_wr(vm_offset_t base, uint32_t off, uint32_t v)
{
	*(volatile uint32_t *)(base + off) = v;
	__asm__ volatile ("dsb sy" ::: "memory");
}

/* HOST-TEST-BEGIN: tools/test_sound.py compiles from here to HOST-TEST-END against a made-up phone */
#define SN_PMU          0x15860000U
#define SN_PMU_AUD_CFG  0x1880U                 /* bit 0: the audio power domain; status at +4 */
#define SN_PMU_AUD_PAD  0x18A0U                 /* bit 11: the pads out of retention */
#define SN_CMU          0x18C00000U
#define SN_ABOX         0x18C50000U
#define SN_SYSMMU       0x18D50000U
#define SN_SRAM         0x18E00000U
#define SN_SRAM_MAP     0x20000U                /* what the hypervisor is told the firmware occupies */
#define SN_PERIC1       0x10730000U             /* gpb1 (amplifier resets), gpb2 (serial port) */
#define SN_PERIC2       0x11D30000U             /* gpp9 (the amplifiers' I2C) */
#define SN_GPB1         0x140U
#define SN_GPB2         0x160U
#define SN_GPP9         0x060U
#define SN_LDO2         0x44U
#define SN_SUBSYS       4U                      /* "AUD" to the hypervisor */
#define SN_HVC_VERIFY   0xC6000110ULL
#define SN_HVC_STAGE2   0xC6000102ULL

/*
 * The DMA's ring, below 4 GiB because its registers hold 32 bits. XNU's RAM starts at 0x8c0000000; down here nothing is
 * allocated, and this 64 KiB lies between the Wi-Fi window (ends 0x93400000) and secure_camera (0x96000000).
 */
#define SN_RING         0x95800000U
#define SN_FRAMES       960U                    /* one period, 20 ms */
#define SN_PERIODS      8U
#define SN_PERIOD_BYTES (SN_FRAMES * 8U)        /* two 32-bit samples a frame */
#define SN_RING_BYTES   (SN_PERIOD_BYTES * SN_PERIODS)

#define SN_PLL_HZ       1179648000U
#define SN_BCLK_HZ      3072000U

#define SN_UAIF         0x0C20U                 /* UAIF2 */
#define SN_RDMA         0x1800U                 /* RDMA8 */
#define SN_FMT          0x19U                   /* 32 bits, 2 channels */

static vm_offset_t sn_pmu, sn_cmu, sn_abox, sn_mmu, sn_sram, sn_p1, sn_p2, sn_ring;
static volatile int sn_quiet;                   /* the phone is about to restart: s21_sound_quiet() */

static void
sn_upd(vm_offset_t base, uint32_t off, uint32_t mask, uint32_t v)
{
	sn_wr(base, off, (sn_rd(base, off) & ~mask) | v);
}

/* 0 = the bits became want within us */
static int
sn_poll(vm_offset_t base, uint32_t off, uint32_t mask, uint32_t want, uint32_t us)
{
	for (uint32_t t = 0; t < us; t += 10) {
		if ((sn_rd(base, off) & mask) == want) {
			return 0;
		}
		delay(10);
	}
	return (sn_rd(base, off) & mask) == want ? 0 : -1;
}

/* ---- I2C by hand on gpp9-2 (SCL) and gpp9-3 (SDA), open drain ---- */
static uint32_t sn_scl = 2, sn_sda = 3;

static void
sn_low(uint32_t pin)
{
	sn_upd(sn_p2, SN_GPP9 + 4, 1U << pin, 0);
	sn_upd(sn_p2, SN_GPP9, 0xFU << (pin * 4), 1U << (pin * 4));
}

static void
sn_rel(uint32_t pin)
{
	sn_upd(sn_p2, SN_GPP9, 0xFU << (pin * 4), 0);
}

static int
sn_get(uint32_t pin)
{
	return (int)((sn_rd(sn_p2, SN_GPP9 + 4) >> pin) & 1U);
}

static int
sn_scl_hi(void)
{
	sn_rel(sn_scl);
	for (int i = 0; i < 100; i++) {
		delay(2);
		if (sn_get(sn_scl)) {
			return 0;
		}
	}
	return -1;
}

static int
sn_i2c_start(void)
{
	sn_rel(sn_sda);
	delay(2);
	if (sn_scl_hi() || !sn_get(sn_sda)) {
		return -1;
	}
	sn_low(sn_sda);
	delay(2);
	sn_low(sn_scl);
	delay(2);
	return 0;
}

static void
sn_i2c_stop(void)
{
	sn_low(sn_scl);
	sn_low(sn_sda);
	delay(2);
	(void)sn_scl_hi();
	sn_rel(sn_sda);
	delay(2);
}

/* one bit out, the bit on the wire back; -1 = the clock is held */
static int
sn_bit(int out)
{
	if (out) {
		sn_rel(sn_sda);
	} else {
		sn_low(sn_sda);
	}
	delay(2);
	if (sn_scl_hi()) {
		return -1;
	}
	int in = sn_get(sn_sda);
	sn_low(sn_scl);
	delay(1);
	return in;
}

static int
sn_tx(uint8_t v)
{
	for (int i = 7; i >= 0; i--) {
		if (sn_bit((v >> i) & 1) < 0) {
			return -1;
		}
	}
	return sn_bit(1) == 0 ? 0 : -1;         /* acknowledged */
}

static int
sn_tx32(uint32_t v)
{
	return (sn_tx((uint8_t)(v >> 24)) || sn_tx((uint8_t)(v >> 16)) || sn_tx((uint8_t)(v >> 8)) || sn_tx((uint8_t)v)) ? -1 : 0;
}

/* CS35L41: 32-bit registers at 32-bit addresses, high byte first */
static int
sn_amp_rd(uint8_t addr, uint32_t reg, uint32_t *val)
{
	uint32_t v = 0;
	int r = -1;

	if (sn_i2c_start() || sn_tx((uint8_t)(addr << 1)) || sn_tx32(reg) || sn_i2c_start() ||
	    sn_tx((uint8_t)(addr << 1 | 1))) {
		goto out;
	}
	for (int k = 0; k < 4; k++) {
		for (int i = 0; i < 8; i++) {
			int b = sn_bit(1);
			if (b < 0) {
				goto out;
			}
			v = v << 1 | (uint32_t)b;
		}
		if (sn_bit(k == 3) < 0) {
			goto out;
		}
	}
	*val = v;
	r = 0;
out:
	sn_i2c_stop();
	return r;
}

static int
sn_amp_wr(uint8_t addr, uint32_t reg, uint32_t val)
{
	int r = (sn_i2c_start() || sn_tx((uint8_t)(addr << 1)) || sn_tx32(reg) || sn_tx32(val)) ? -1 : 0;

	sn_i2c_stop();
	return r;
}

/* change the bits of mask and see that they stayed */
static int
sn_amp_set(uint8_t addr, uint32_t reg, uint32_t mask, uint32_t val)
{
	uint32_t v = 0;

	if (sn_amp_rd(addr, reg, &v) || sn_amp_wr(addr, reg, (v & ~mask) | val) || sn_amp_rd(addr, reg, &v)) {
		return -1;
	}
	return (v & mask) == val ? 0 : -1;
}

/* ---- the amplifiers ---- */
#define SA_DEVID        0x0000U
#define SA_REVID        0x0004U
#define SA_OTPID        0x0010U
#define SA_KEY          0x0040U
#define SA_OTP          0x0400U
#define SA_PWR1         0x2014U                 /* bit 0: on */
#define SA_PWR2         0x2018U                 /* amplifier and boost enables; only read */
#define SA_PLL          0x2C04U
#define SA_FS           0x2C0CU
#define SA_BST_PEAK     0x3808U                 /* (mA - 1600) / 50 + 0x10 */
#define SA_SP_EN        0x4800U
#define SA_SP_RATE      0x4804U
#define SA_SP_FORMAT    0x4808U
#define SA_SP_HIZ       0x480CU
#define SA_SP_RX_SLOT   0x4820U
#define SA_SP_RX_WL     0x4840U
#define SA_DAC_SRC      0x4C00U
#define SA_VOL          0x6000U                 /* bits 13:3: 1/8 dB, two's complement; 0x400 = mute */
#define SA_GAIN         0x6C04U                 /* bits 9:5: analog gain, 0.5 dB + 1 dB a step */
#define SA_IRQ1         0x10010U
#define SA_IRQ4         0x1001CU                /* bit 1: trims loaded */
#define SA_IRQ1_MASK    0x10110U
#define SA_ID           0x35A40U
#define SA_PUP          0x01000000U
#define SA_PDN          0x00800000U
#define SA_FAULTS       0x800281C0U             /* short, temperature, boost */
#define SA_MUTE         0x400U
#define SA_SCLK_3072    0x21U

/* where each of the chip's factory trims goes: register, shift, bits, in the order they lie in the OTP */
static const struct { uint16_t reg; uint8_t shift, bits; uint8_t high; } sa_trim[] = {
	{0x2030,0,4}, {0x2030,7,1}, {0x208c,24,6}, {0x2090,14,4}, {0x2090,10,4}, {0x300c,11,4}, {0x394c,23,2}, {0x3950,0,7},
	{0x3950,8,7}, {0x3950,16,8}, {0x3950,24,8}, {0x3954,0,7}, {0x3954,8,7}, {0x3954,16,8}, {0x3954,24,8}, {0x3958,0,7},
	{0x3958,8,7}, {0x3958,16,8}, {0x3958,24,8}, {0x395c,0,7}, {0x395c,8,7}, {0x395c,16,8}, {0x395c,24,8}, {0x416c,0,8},
	{0x4160,0,7}, {0x416c,8,8}, {0x4160,16,10}, {0x416c,16,12}, {0x416c,28,1}, {0x4170,0,6}, {0x4170,6,1}, {0x4170,8,6},
	{0x4170,14,1}, {0x4170,16,9}, {0x4360,0,5}, {0x4360,6,9}, {0x4448,0,8}, {0x4448,8,8}, {0x4448,16,8}, {0x4448,24,8},
	{0x444c,0,3}, {0x6e30,0,5}, {0x6e30,8,5}, {0x6e30,16,5}, {0x6e30,24,5}, {0x6e34,0,5}, {0x6e34,8,5}, {0x6e34,16,5},
	{0x6e34,24,5}, {0x6e38,0,5}, {0x6e38,8,5}, {0x6e38,16,5}, {0x6e38,24,5}, {0x6e3c,0,5}, {0x6e3c,8,5}, {0x6e3c,16,5},
	{0x6e3c,24,5}, {0x6e40,0,5}, {0x6e40,8,5}, {0x6e40,16,5}, {0x6e40,24,5}, {0x6e44,0,5}, {0x6e48,0,10}, {0x6e48,10,10},
	{0x6e48,20,10}, {0x6e4c,0,10}, {0x6e4c,10,10}, {0x6e4c,20,10}, {0x6e50,0,10}, {0x6e50,10,10}, {0x6e50,20,10}, {0x6e54,0,10},
	{0x6e54,10,10}, {0x6e54,20,10}, {0x6e58,0,10}, {0x6e58,10,10}, {0x6e58,20,10}, {0x6e5c,0,10}, {0x6e5c,10,10}, {0x6e5c,20,10},
	{0x6e60,0,10}, {0x6e60,10,10}, {0x6e60,20,10}, {0x6e64,0,10}, {0x7418,7,5}, {0x741c,0,5}, {0x741c,11,4}, {0x741c,19,4},
	{0x7434,17,1}, {0x7434,18,7}, {0x7068,0,9}, {0x410c,7,1}, {0x400c,0,7}, {0x4000,11,1}, {0x7040,0,8,1}, {0x7040,8,8,1},
	{0x7040,16,8,1}, {0x7040,24,8,1}, {0x7044,0,24,1},      /* high: 0x17040, 0x17044 */
};
#define SA_TRIMS        (sizeof(sa_trim) / sizeof(sa_trim[0]))

static int
sa_unlock(uint8_t a, int on)
{
	return on ? (sn_amp_wr(a, SA_KEY, 0x55) || sn_amp_wr(a, SA_KEY, 0xAA)) :
	       (sn_amp_wr(a, SA_KEY, 0xCC) || sn_amp_wr(a, SA_KEY, 0x33));
}

/* n bits of the OTP from bit *at on, which moves past them */
static uint32_t
sa_otp_bits(const uint32_t *otp, uint32_t *at, uint32_t n)
{
	uint32_t w = *at / 32, s = *at % 32;
	uint64_t v = otp[w];

	if (s + n > 32) {
		v |= (uint64_t)otp[w + 1] << 32;
	}
	*at += n;
	return (uint32_t)(v >> s) & ((1U << n) - 1U);
}

/* the OTP layouts that Linux's cs35l41 knows: 1 and 8 are one, 2, 3 and 6 the other; it asks no more of the chip */
static int
sa_otp_known(uint32_t id)
{
	return id == 1 || id == 2 || id == 3 || id == 6 || id == 8;
}

static int
sa_trims(uint8_t a)
{
	uint32_t otp[32], id = 0, at = 2 * 32 + 16, again;

	if (sn_amp_rd(a, SA_OTPID, &id)) {
		return -1;
	}
	for (uint32_t i = 0; i < 32; i++) {     /* twice: a bit lost on our bus must not become a trim */
		if (sn_amp_rd(a, SA_OTP + 4 * i, &otp[i]) || sn_amp_rd(a, SA_OTP + 4 * i, &again)) {
			return -1;
		}
		if (otp[i] != again) {
			sn_log("amp %02x: OTP word %u reads %08x, then %08x", a, i, otp[i], again);
			return -1;
		}
	}
	sn_log("amp %02x: OTP map %u, header %08x %08x", a, id, otp[1], otp[2]);
	if (!sa_otp_known(id)) {
		sn_log("amp %02x: trims not understood", a);
		return -1;
	}
	for (uint32_t i = 0; i < SA_TRIMS; i++) {
		uint32_t n = sa_trim[i].bits, v = sa_otp_bits(otp, &at, n), old;
		uint32_t reg = sa_trim[i].reg + (sa_trim[i].high ? 0x10000U : 0), mask = ((1U << n) - 1U) << sa_trim[i].shift;

		if ((id == 1 || id == 8) && reg == 0x4000U) {   /* these two have a hole here */
			continue;
		}
		if (sn_amp_rd(a, reg, &old) || sn_amp_wr(a, reg, (old & ~mask) | v << sa_trim[i].shift)) {
			return -1;
		}
	}
	return 0;
}

static int
sa_volume(uint8_t a, uint32_t code)
{
	return sn_amp_set(a, SA_VOL, 0x7FFU << 3, code << 3);
}

/* identified, trimmed, set to our serial format; muted, at the lowest gain and boost, and not powered up */
static int
sa_prepare(uint8_t a, uint32_t slot)
{
	static const struct { uint32_t reg, val; } a0[] = {     /* revision A0 needs these, unlocked */
		{ 0x3854, 0x05180240 }, { 0x7418, 0x9091A1C8 }, { 0x3014, 0x0200EE0E }, { 0x381C, 0x00000051 },
		{ 0x0054, 0x00000004 }, { 0x10318, 0 }, { 0x10B18, 0 },
	};
	uint32_t rev = 0, st = 0;
	int bad = 0;

	if (sn_amp_rd(a, SA_REVID, &rev) || sn_amp_wr(a, SA_IRQ1_MASK, 0x7FFCFE3FU)) {
		return -1;
	}
	for (int i = 0; i < 100 && !(st & 2U); i++) {
		sn_wait(1);
		if (sn_amp_rd(a, SA_IRQ4, &st)) {
			return -1;
		}
	}
	if (!(st & 2U)) {
		sn_log("amp %02x: trims never loaded (irq4 %08x)", a, st);
		return -1;
	}
	bad |= sa_unlock(a, 1);
	for (unsigned i = 0; rev == 0xA0 && i < sizeof(a0) / sizeof(a0[0]); i++) {
		bad |= sn_amp_wr(a, a0[i].reg, a0[i].val);
	}
	bad = bad || sa_trims(a);
	bad |= sa_unlock(a, 0);
	if (bad) {
		sn_log("amp %02x: set-up failed at the trims", a);
		return -1;
	}
	bad |= sa_volume(a, SA_MUTE);
	bad |= sn_amp_set(a, SA_GAIN, 0x1FU << 5, 0);
	bad |= sn_amp_set(a, SA_BST_PEAK, 0x7F, 0x10);          /* 1600 mA; the phone's own is 4100 */
	bad |= sn_amp_set(a, SA_SP_HIZ, 3, 3);
	bad |= sn_amp_set(a, SA_SP_FORMAT, 0xFF000755U, 32U << 24);     /* clocks come in, mode A, slots of 32 bits */
	bad |= sn_amp_set(a, SA_SP_RX_WL, 0x3F, 24);
	bad |= sn_amp_set(a, SA_SP_RX_SLOT, 0x3F3F, slot | (slot ^ 1) << 8);
	bad |= sn_amp_set(a, SA_FS, 0x1F, 3);                   /* 48 kHz */
	bad |= sn_amp_set(a, SA_SP_RATE, 0x3F, SA_SCLK_3072);
	bad |= sn_amp_set(a, SA_PLL, 0x0800, 0x0800);           /* PLL: open loop, 3.072 MHz from the serial clock, closed */
	bad |= sn_amp_set(a, SA_PLL, 0x07E0, SA_SCLK_3072 << 5);
	bad |= sn_amp_set(a, SA_PLL, 0x0017, 0);
	bad |= sn_amp_set(a, SA_PLL, 0x0800, 0);
	bad |= sn_amp_set(a, SA_PLL, 0x0010, 0x0010);
	bad |= sn_amp_wr(a, SA_DAC_SRC, 8);
	bad |= sn_amp_set(a, SA_SP_EN, 1U << 16, 1U << 16);
	if (bad) {
		sn_log("amp %02x: a setting did not stay", a);
		return -1;
	}
	sn_log("amp %02x: ready, muted, rev %02x", a, rev);
	return 0;
}

/* the power switch, and then what came of it: two calls, so that both amplifiers can start at once */
static int
sa_power_ask(uint8_t a, int on)
{
	int bad = 0;

	if (on) {
		bad |= sn_amp_wr(a, SA_IRQ1, SA_PUP | SA_PDN | SA_FAULTS);      /* old news out */
		bad |= sa_unlock(a, 1) || sn_amp_wr(a, 0x2084, 0x002F1AA0U) || sa_unlock(a, 0);
	}
	return bad | sn_amp_set(a, SA_PWR1, 1, on ? 1 : 0);
}

static int
sa_power_see(uint8_t a, int on, int bad)
{
	uint32_t st = 0, done = on ? SA_PUP : SA_PDN;

	for (int i = 0; !bad && i < 50 && !(st & (done | SA_FAULTS)); i++) {
		sn_wait(1);
		bad |= sn_amp_rd(a, SA_IRQ1, &st);
	}
	bad |= sn_amp_wr(a, SA_IRQ1, done);
	if (!on) {
		bad |= sa_unlock(a, 1) || sn_amp_wr(a, 0x2084, 0x002F1AA3U) || sa_unlock(a, 0);
	}
	if (bad || !(st & done) || (on && (st & SA_FAULTS))) {
		sn_log("amp %02x: power %s failed, status %08x%s", a, on ? "up" : "down", st, bad ? " (I2C)" : "");
		return -1;
	}
	return 0;
}

static int
sa_power(uint8_t a, int on)
{
	return sa_power_see(a, on, sa_power_ask(a, on));
}

/* gpb1-0 = the bottom amplifier (0x40), gpb1-3 = the top one (0x41); low = reset */
static void
sn_reset(uint32_t pin, int released)
{
	sn_upd(sn_p1, SN_GPB1 + 4, 1U << pin, released ? 1U << pin : 0);
	sn_upd(sn_p1, SN_GPB1, 0xFU << (pin * 4), 1U << (pin * 4));
}

static void
sn_amps_off(void)
{
	if (sn_p1) {
		sn_reset(0, 0);
		sn_reset(3, 0);
	}
}

/* ---- step 1 ---- */
static int
sn_look(void)
{
	uint8_t ldo = 0;
	uint32_t cfg, sts, con, id[2] = { 0, 0 }, rev[2] = { 0, 0 };
	int r[2];

	if (s21_pmic_rd(0, 1, SN_LDO2, &ldo) != 0) {
		sn_log("1: LDO2 not readable");
		return -1;
	}
	sn_log("1: LDO2 %02x (EC = on, 1.8 V)", ldo);
	if (ldo != 0xEC) {
		sn_log("1: amplifiers' supply is not as expected: left alone");
		return -1;
	}
	cfg = sn_rd(sn_pmu, SN_PMU_AUD_CFG);
	sts = sn_rd(sn_pmu, SN_PMU_AUD_CFG + 4);
	sn_log("1: audio domain cfg %08x status %08x pad %08x", cfg, sts, sn_rd(sn_pmu, SN_PMU_AUD_PAD));

	sn_log("> gpb1/gpb2 (amplifier resets, serial port)");
	con = sn_rd(sn_p1, SN_GPB1);
	sn_log("1: gpb1 con %08x dat %02x, gpb2 con %08x", con, sn_rd(sn_p1, SN_GPB1 + 4) & 0xFFU, sn_rd(sn_p1, SN_GPB2));
	for (uint32_t p = 0; p < 4; p += 3) {
		if (((con >> (p * 4)) & 0xFU) > 1) {
			sn_log("1: gpb1-%u is in other use: left alone", p);
			return -1;
		}
	}
	sn_log("> gpp9 (the amplifiers' I2C)");
	con = sn_rd(sn_p2, SN_GPP9);
	sn_log("1: gpp9 con %08x dat %02x pud %08x", con, sn_rd(sn_p2, SN_GPP9 + 4) & 0xFFU, sn_rd(sn_p2, SN_GPP9 + 8));
	for (uint32_t p = 2; p < 4; p++) {
		uint32_t f = (con >> (p * 4)) & 0xFU;
		if (f != 0 && f != 3) {                 /* input, or the I2C controller */
			sn_log("1: gpp9-%u is in other use: left alone", p);
			return -1;
		}
	}
	sn_amps_off();
	sn_wait(5);
	sn_reset(0, 1);
	sn_reset(3, 1);
	sn_wait(10);
	for (int order = 0; order < 2; order++) {       /* which wire is the clock is a guess: try both */
		sn_scl = order ? 3 : 2;
		sn_sda = order ? 2 : 3;
		sn_rel(sn_scl);
		sn_rel(sn_sda);
		delay(20);
		if (!sn_get(sn_scl) || !sn_get(sn_sda)) {
			sn_log("1: I2C lines are held low (dat %02x)", sn_rd(sn_p2, SN_GPP9 + 4) & 0xFFU);
			return -1;
		}
		for (uint8_t i = 0; i < 2; i++) {
			r[i] = sn_amp_rd((uint8_t)(0x40 + i), SA_DEVID, &id[i]) || sn_amp_rd((uint8_t)(0x40 + i), SA_REVID, &rev[i]);
		}
		if (!r[0] || !r[1]) {
			break;
		}
	}
	sn_log("1: SCL gpp9-%u: 40 %s id %x rev %02x, 41 %s id %x rev %02x", sn_scl, r[0] ? "SILENT" : "ok", id[0], rev[0],
	    r[1] ? "SILENT" : "ok", id[1], rev[1]);
	for (uint8_t i = 0; i < 2; i++) {               /* what step 4 will meet; only read */
		uint8_t a = (uint8_t)(0x40 + i);
		uint32_t v[6] = { 0 };
		if (r[i]) {
			continue;
		}
		if (sn_amp_rd(a, SA_OTPID, &v[0]) || sn_amp_rd(a, SA_OTP + 4, &v[1]) || sn_amp_rd(a, SA_OTP + 8, &v[2]) ||
		    sn_amp_rd(a, SA_IRQ4, &v[3]) || sn_amp_rd(a, SA_PWR2, &v[4]) || sn_amp_rd(a, SA_IRQ1, &v[5])) {
			sn_log("1: amp %02x stopped answering", a);
			continue;
		}
		sn_log("1: amp %02x OTP map %u%s header %08x %08x, irq4 %08x irq1 %08x pwr2 %08x", a, v[0],
		    sa_otp_known(v[0]) ? "" : " (UNKNOWN)", v[1], v[2], v[3], v[5], v[4]);
	}
	if (sn_amp == 3 && !r[1] && id[1] == SA_ID) {   /* either of the two will do */
		return 0;
	}
	return !r[sn_amp == 2] && id[sn_amp == 2] == SA_ID ? 0 : -1;     /* the speaker asked for */
}

/* ---- step 2 ---- */
static int
sn_unlock(void)
{
	static const struct { uint16_t reg; uint16_t set; } qch[] = {   /* keep these clocks running */
		{ 0x301C, 2 }, { 0x3028, 2 }, { 0x3044, 2 }, { 0x3048, 2 },     /* bus, UAIF2, counter, mixer */
		{ 0x3068, 3 }, { 0x306C, 3 },                                   /* the DMA's SysMMU */
	};
	uint64_t r;
	uint32_t bad = 0;

	if (!sn_blob) {
		sn_log("2: no firmware in the boot image (/chosen s21-calliope)");
		return -1;
	}
	if ((sn_rd(sn_pmu, SN_PMU_AUD_CFG) & sn_rd(sn_pmu, SN_PMU_AUD_CFG + 4) & 1U) != 1U) {
		sn_log("2: the audio domain is off: not touched");
		return -1;
	}
	sn_log("> audio pads and ABOX power");
	sn_upd(sn_pmu, SN_PMU_AUD_PAD, 1U << 11, 1U << 11);
	sn_upd(sn_abox, 0x10, 1, 1);
	if (sn_poll(sn_abox, 0x14, 1, 1, 50000)) {
		sn_log("2: ABOX did not power up (%08x)", sn_rd(sn_abox, 0x14));
		return -1;
	}
	sn_log("2: ABOX id %08x version %08x", sn_rd(sn_abox, 0), sn_rd(sn_abox, 4));
	if (sn_rd(sn_abox, 0) != 0x41424F58U) {         /* "ABOX" */
		return -1;
	}
	sn_log("> CMU_AUD clock requests");
	for (unsigned i = 0; i < sizeof(qch) / sizeof(qch[0]); i++) {
		sn_upd(sn_cmu, qch[i].reg, 3, qch[i].set);
	}
	sn_log("> firmware to the audio SRAM (%u bytes)", sn_blob_size);
	for (uint32_t o = 0; o < sn_blob_size; o += 4) {
		uint32_t w;
		memcpy(&w, sn_blob + o, 4);
		*(volatile uint32_t *)(sn_sram + o) = w;
	}
	__asm__ volatile ("dsb sy" ::: "memory");
	for (uint32_t o = 0; o < sn_blob_size; o += 4) {
		uint32_t w;
		memcpy(&w, sn_blob + o, 4);
		bad += sn_rd(sn_sram, o) != w;
	}
	if (bad) {
		sn_log("2: %u words of the SRAM read back wrong", bad);
		return -1;
	}
	sn_log("> hypervisor: check the firmware's signature");
	r = sn_hvc(SN_HVC_VERIFY, SN_SUBSYS, SN_SRAM, sn_blob_size, SN_SRAM_MAP);
	sn_log("2: signature check -> %llx (0 = good)", r);
	if (r) {
		return -1;
	}
	sn_log("> hypervisor: open the memory to the audio DMA");
	r = sn_hvc(SN_HVC_STAGE2, SN_SUBSYS, 0, 0, 0);
	sn_log("2: memory opened -> %llx (0 = good)", r);
	return r ? -1 : 0;
}

/* ---- step 3 ---- */

/* PLL_AUD0 from its own fields: 26 MHz x (M + K / 65536) / P / 2^S */
static uint32_t
sn_pll_hz(uint32_t con3, uint32_t con8)
{
	int64_t m = (int64_t)((con3 >> 16) & 0x3FFU) * 65536 + (int16_t)(con8 >> 16);
	uint32_t p = (con3 >> 8) & 0x3FU;

	if (p == 0 || m <= 0) {
		return 0;
	}
	return (uint32_t)((26000000LL * m / p >> (con3 & 7U)) / 65536);
}

static int
sn_clocks(void)
{
	static const uint16_t gate[] = {        /* bus, counter, UAIF2, mixer, AXI both ways, their resets */
		0x2010, 0x2018, 0x2028, 0x2048, 0x2058, 0x205C, 0x2070, 0x2074, 0x2078, 0x2094, 0x20A0,
	};
	uint32_t con0, con3, pll, audif, div;

	sn_log("> CMU_AUD PLL and dividers");
	con0 = sn_rd(sn_cmu, 0x100);
	con3 = sn_rd(sn_cmu, 0x10C);
	pll = sn_pll_hz(con3, sn_rd(sn_cmu, 0x120));
	audif = (sn_rd(sn_cmu, 0x1800) & 0x1FFU) + 1;
	sn_log("3: PLL %08x %08x = %u Hz, AUDIF /%u, UAIF2 mux %x div %x, CNT mux %x div %x", con0, con3, pll, audif,
	    sn_rd(sn_cmu, 0x1014), sn_rd(sn_cmu, 0x1834), sn_rd(sn_cmu, 0x1000), sn_rd(sn_cmu, 0x180C));
	if ((con3 >> 29 & 5U) != 5U || !(con0 & 0x10U) || pll < SN_PLL_HZ - 100000U || pll > SN_PLL_HZ + 100000U) {
		sn_log("3: the audio PLL is not running at 1179.648 MHz: stopped");
		return -1;
	}
	div = SN_PLL_HZ / audif / SN_BCLK_HZ;
	if (div < 1 || div > 512 || div * audif * SN_BCLK_HZ != SN_PLL_HZ) {
		sn_log("3: no whole divider for the serial clock: stopped");
		return -1;
	}
	for (unsigned i = 0; i < sizeof(gate) / sizeof(gate[0]); i++) {
		uint32_t v = sn_rd(sn_cmu, gate[i]);
		sn_wr(sn_cmu, gate[i], v & (1U << 20) ? v | 1U << 21 : v & ~(1U << 28));
	}
	sn_wr(sn_cmu, 0x1014, 0);
	sn_upd(sn_cmu, 0x1834, 0x1FF, div - 1);
	if (sn_poll(sn_cmu, 0x1834, 1U << 16, 0, 1000)) {
		sn_log("3: the serial clock divider stays busy");
		return -1;
	}
	return 0;
}

static int
sn_route(void)
{
	static const struct { uint16_t reg; uint32_t val; } set[] = {
		{ 0x030, 0x6 }, { 0x034, 0x10000000 }, { 0x038, 0 },    /* clock gating inside the block */
		{ 0x048, 0x10 },                                        /* UAIF2's clock always on */
		{ 0x320, 0x02001000 },                                  /* RDMA8's piece of SRAM, then the mixer units' */
		{ 0x380, 0x00802C00 }, { 0x390, 0x00802C80 }, { 0x394, 0x00802D00 }, { 0x3A0, 0x00802E00 },
		{ 0x3B0, 0x00802F00 }, { 0x3C0, 0x00803000 }, { 0x3D0, 0x00803100 },
	};
	uint32_t ctrl, vm;

	/* the SysMMU off: the DMA then uses the ring's physical address */
	sn_log("> SysMMU of the audio DMA");
	ctrl = sn_rd(sn_mmu, 0);
	vm = sn_rd(sn_mmu, 0x8000);
	sn_log("3: SysMMU ctrl %08x vm %08x", ctrl, vm);
	if ((ctrl & 7U) || (vm & 1U)) {
		sn_wr(sn_mmu, 0x8000, 0);
		sn_wr(sn_mmu, 0, 0);
		if ((sn_rd(sn_mmu, 0) & 7U) || (sn_rd(sn_mmu, 0x8000) & 1U)) {
			sn_log("3: the SysMMU stays on: stopped");
			return -1;
		}
	}
	sn_log("> ABOX routing");
	for (unsigned i = 0; i < sizeof(set) / sizeof(set[0]); i++) {
		sn_wr(sn_abox, set[i].reg, set[i].val);
	}
	/* RDMA8: from memory (bits 6:5), no rate converter (bit 0), out (4:1) to SIFS1. Out counts 1, 2, 4, 6...: 4 here is SIFS2 (log 147) */
	sn_upd(sn_abox, 0x210, 0x7F, 2U << 1);
	sn_upd(sn_abox, 0x240, 0xF, 8);                 /* SIFS1 takes RDMA8 */
	sn_upd(sn_abox, 0x060, 0xFU << 16, 2U << 16);   /* UAIF2's speaker side takes SIFS1 */
	sn_wr(sn_abox, 0x2A4, 0);

	/* serial port: master, mode A, 2 slots x 32 bits, all of them valid */
	sn_upd(sn_abox, SN_UAIF, 7, 4);
	sn_upd(sn_abox, SN_UAIF + 4, 0x1FFFFFFF, SN_FMT << 24 | 1U << 23 | 1U << 22 | 1U << 18 | 31U << 12 | 31U << 6 | 31U);
	sn_wr(sn_abox, SN_UAIF + 0xC, 0x800000);
	sn_upd(sn_abox, 0x260, 0x1F001F, SN_FMT << 16 | SN_FMT);
	sn_upd(sn_abox, 0x290, 3U << 8, 3U << 8);
	sn_upd(sn_abox, 0x264, 0xFU << 8, 9U << 8);
	sn_upd(sn_p1, SN_GPB2, 0xFFFF, 0x2222);         /* gpb2-0..3: the serial port's pins, no pulls */
	sn_upd(sn_p1, SN_GPB2 + 8, 0xFFFF, 0);
	return 0;
}

static void
sn_dma_start(void)
{
	sn_upd(sn_abox, SN_RDMA, 0xFU << 19 | 0x1FU << 8 | 1U, 4U << 19 | SN_FMT << 8 | 1U << 5 | 1U << 1);
	sn_upd(sn_abox, 0x2D0, 1U << 8, 1U << 8);
	sn_wr(sn_abox, 0x270, 1U | 3U << 28);
	sn_wr(sn_abox, SN_RDMA + 0x08, SN_RING);
	sn_wr(sn_abox, SN_RDMA + 0x0C, SN_RING + SN_RING_BYTES);
	sn_wr(sn_abox, SN_RDMA + 0x10, SN_PERIOD_BYTES);
	sn_wr(sn_abox, SN_RDMA + 0x14, SN_RING);
	sn_wr(sn_abox, SN_RDMA + 0x18, 0x800000);
	sn_wr(sn_abox, SN_RDMA + 0x24, 3);
	sn_upd(sn_abox, SN_UAIF, 1, 1);
	sn_upd(sn_abox, SN_RDMA, 1, 1);
}

static void
sn_dma_stop(void)
{
	sn_upd(sn_abox, SN_RDMA, 1, 0);
	if (sn_poll(sn_abox, SN_RDMA + 0x30, 1U << 31, 0, 40000)) {
		sn_log("DMA did not stop (%08x)", sn_rd(sn_abox, SN_RDMA + 0x30));
	}
	sn_upd(sn_abox, SN_UAIF, 1, 0);
}

/* frames into the ring, or -1 if the DMA is not running */
static int
sn_dma_pos(void)
{
	uint32_t s = sn_rd(sn_abox, SN_RDMA + 0x30);

	if (!(s >> 31)) {
		return -1;
	}
	return (int)((((s >> 20) & 0xFFU) * SN_PERIOD_BYTES + (s & 0xFFFFFU) * 16U) / 8U % (SN_FRAMES * SN_PERIODS));
}

/* frames played in about ms; looked at every 10 ms, a ring lasts 160 */
static uint32_t
sn_dma_run(unsigned ms, uint32_t *us)
{
	uint64_t t0 = sn_now_us();
	int last = sn_dma_pos(), now;
	uint32_t n = 0;

	while (sn_now_us() - t0 < ms * 1000ULL) {
		sn_wait(10);
		now = sn_dma_pos();
		if (now >= 0 && last >= 0) {
			n += (uint32_t)(now + (int)(SN_FRAMES * SN_PERIODS) - last) % (SN_FRAMES * SN_PERIODS);
		}
		last = now;
	}
	*us = (uint32_t)(sn_now_us() - t0);
	return n;
}

/* what the DMA's way looks like when nothing moves: only read, all of it seen or written before */
static void
sn_dma_dump(void)
{
	sn_log("3: RDMA8 ctrl %08x status %08x at %08x str %08x end %08x", sn_rd(sn_abox, SN_RDMA), sn_rd(sn_abox, SN_RDMA + 0x30),
	    sn_rd(sn_abox, SN_RDMA + 0x38), sn_rd(sn_abox, SN_RDMA + 0x08), sn_rd(sn_abox, SN_RDMA + 0x0C));
	sn_log("3: chain %08x sel %08x ch %08x/%08x route %08x sync %08x %08x %08x", sn_rd(sn_abox, 0x210), sn_rd(sn_abox, 0x240),
	    sn_rd(sn_abox, 0x264), sn_rd(sn_abox, 0x290), sn_rd(sn_abox, 0x060), sn_rd(sn_abox, 0x800), sn_rd(sn_abox, 0x810),
	    sn_rd(sn_abox, 0x820));
	sn_log("3: power %08x uaif %08x %08x, bclk div %08x, SysMMU ctrl %08x vm %08x", sn_rd(sn_abox, 0x14), sn_rd(sn_abox, SN_UAIF),
	    sn_rd(sn_abox, SN_UAIF + 4), sn_rd(sn_cmu, 0x1834), sn_rd(sn_mmu, 0), sn_rd(sn_mmu, 0x8000));
	sn_log("3: Q-channels %08x %08x %08x %08x, gates %08x %08x %08x %08x", sn_rd(sn_cmu, 0x301C), sn_rd(sn_cmu, 0x3028),
	    sn_rd(sn_cmu, 0x3044), sn_rd(sn_cmu, 0x3048), sn_rd(sn_cmu, 0x2010), sn_rd(sn_cmu, 0x2028), sn_rd(sn_cmu, 0x2058),
	    sn_rd(sn_cmu, 0x2074));
}

static int
sn_silence(void)
{
	static const uint16_t qch[] = { 0x301C, 0x3028, 0x3044, 0x3048 };
	uint32_t us = 0, n, hz;

	if (sn_clocks() || sn_route()) {
		return -1;
	}
	for (uint32_t o = 0; o < SN_RING_BYTES; o += 4) {
		*(volatile uint32_t *)(sn_ring + o) = 0;
	}
	for (int try = 1; ; try++) {
		sn_log("> DMA ring and start, try %d", try);
		sn_dma_start();
		sn_wait(20);
		n = sn_dma_run(500, &us);
		hz = us ? (uint32_t)((uint64_t)n * 1000000U / us) : 0;
		sn_log("3: DMA %u frames in %u us = %u Hz (48000 wanted), status %08x uaif %08x", n, us, hz,
		    sn_rd(sn_abox, SN_RDMA + 0x30), sn_rd(sn_abox, SN_UAIF));
		if (hz > 45000 && hz < 51000) {
			return 0;
		}
		sn_dma_dump();
		if (try == 2) {
			return -1;
		}
		/* once more with what t2s's older path (RDMA3) also set: the mixers' sync units on, the clocks' enable bits */
		sn_dma_stop();
		sn_log("> mixer sync and clock requests for try 2");
		for (uint32_t o = 0x800; o <= 0x820; o += 0x10) {
			sn_wr(sn_abox, o, 1);
		}
		for (unsigned i = 0; i < sizeof(qch) / sizeof(qch[0]); i++) {
			sn_upd(sn_cmu, qch[i], 3, 3);
		}
	}
}

/* ---- step 4 ---- */

/* one period of 1 kHz at 48 kHz, 1/4 of full scale (-12 dBFS), as the high 16 bits of each sample */
static const int16_t sn_sine[48] = {
	0, 1069, 2120, 3135, 4096, 4987, 5793, 6499, 7094, 7568, 7913, 8122, 8192, 8122, 7913, 7568, 7094, 6499, 5793, 4987, 4096,
	3135, 2120, 1069, 0, -1069, -2120, -3135, -4096, -4987, -5793, -6499, -7094, -7568, -7913, -8122, -8192, -8122, -7913, -7568,
	-7094, -6499, -5793, -4987, -4096, -3135, -2120, -1069,
};

static int
sn_tones(void)
{
	/*
	 * dB under full scale at the amplifier, on top of the -12 of the samples. The last one, at the lowest analog gain, is about
	 * 22 dB below what the S21+ port plays; there is no speaker protection here, so nothing louder until there is.
	 */
	static const uint8_t down[] = { 28, 18, 8, 0 };
	uint8_t a = sn_amp == 2 ? 0x41 : 0x40;
	uint32_t st = 0, slot = sn_amp == 2 ? 0 : 1;
	int r = -1;

	for (uint32_t f = 0; f < SN_FRAMES * SN_PERIODS; f++) {
		uint32_t v = (uint32_t)(uint16_t)sn_sine[f % 48] << 16;
		*(volatile uint32_t *)(sn_ring + f * 8) = v;
		*(volatile uint32_t *)(sn_ring + f * 8 + 4) = v;
	}
	__asm__ volatile ("dsb sy" ::: "memory");
	sn_reset(sn_amp == 2 ? 3 : 0, 1);
	sn_wait(10);
	if (sa_prepare(a, slot)) {
		return -1;
	}
	sn_log("> amplifier %02x on", a);
	if (sa_power(a, 1)) {
		goto off;
	}
	for (unsigned i = 0; i < sizeof(down); i++) {
		sn_log("4: tone %u of %u, %u dB down", i + 1, (unsigned)sizeof(down), 12U + down[i]);
		if (sa_volume(a, (0U - down[i] * 8U) & 0x7FFU)) {
			goto off;
		}
		sn_wait(400);
		if (sn_amp_rd(a, SA_IRQ1, &st) || (st & SA_FAULTS) || sa_volume(a, SA_MUTE)) {
			sn_log("4: stopped, amplifier status %08x", st);
			goto off;
		}
		sn_wait(400);
	}
	sn_log("4: tones done, amplifier status %08x, DMA at %d", st, sn_dma_pos());
	r = 0;
off:
	(void)sa_volume(a, SA_MUTE);
	(void)sa_power(a, 0);
	return r;
}

/* ---- step 5: what iOS plays ---- */

/*
 * SweetAudio.driver writes what the HAL gives it, with the host time at which its first frame is due. One timeline counts frames
 * of 48 kHz since the clock's zero; a sample waits in sp_wait_ring at its place on it. The pump
 * runs every 10 ms: it carries samples through the filter, the volume and the limiter into the DMA's ring, SP_LEAD frames ahead
 * of the DMA, so that a frame is heard SP_LATENCY after it was due (the plug-in tells iOS that number). The DMA's clock and the
 * CPU's come from the same crystal; if they still drift 5 ms apart the pump takes its place on the timeline anew.
 *
 * The amplifiers are on only while there is sound, and go off 10 s after the last of it. They take 65 ms to come on (log 153).
 * If that is longer than the first sound can wait, all of the sound is held back by the difference (sp_extra) rather than cut,
 * until the next pause of half a second. The ring behind the DMA is zeroed.
 *
 * With both speakers, left is the top one and right the bottom one, as on an iPhone. With one, it gets the two channels' mean.
 *
 * What protects the speaker: a 300 Hz high-pass filter (24 dB an octave) keeps the cone from being pushed far, no sample passes
 * sn_top dB under full scale, the amplifier stays at its lowest boost current and at sn_gain dB over its lowest analog gain, and
 * its own fault flags (short, heat, boost) are read five times a second; three faults end it until the next boot.
 */
#define SP_MAGIC        0x50313253U             /* "S21P" */
#define SP_WAIT         32768U                  /* frames that can wait, 0.68 s */
#define SP_LEAD         2400U                   /* 50 ms */
#define SP_LATENCY      3360U                   /* 70 ms; LATENCY in audio/SweetAudio.c */
#define SP_RING         (SN_FRAMES * SN_PERIODS)
#define SP_HANG         480000U                 /* 10 s */
#define SP_HOLD         9600                    /* sp_extra at most: 0.2 s */
#define SP_PAUSE        24000U
#define SP_SLIP         240

struct sp_head {                                /* before the 16-bit stereo samples of one write; audio/SweetAudio.c has the same */
	uint32_t magic, frames;
	uint64_t due;                           /* mach_absolute_time() of the first frame */
	uint32_t gain;                          /* the volume: 0 to 65536 */
	uint32_t zero;
};

static int16_t sp_wait_ring[SP_WAIT][2];
static uint64_t sp_next, sp_read, sp_loud;      /* the frame after the last write; the first not taken yet; the last with sound */
static uint64_t sp_first;                       /* the frame that woke the pump */
static uint32_t sp_gain;
static int sp_awake, sp_dead, sp_faults, sp_shown, sp_told;
static uint32_t sp_late, sp_given;
static int sp_peak_in;
/* only the pump's: */
static uint64_t sp_pos, sp_put, sp_zeroed;      /* frames the DMA has played, been given, and that are zero again */
static int64_t sp_base;                         /* timeline = DMA frame + sp_base */
static int sp_last, sp_synced, sp_off_by, sp_slips, sp_lost, sp_peak_out[2];
static int sp_on;                               /* the amplifiers that are set up: bit 0 = 0x40, bottom; bit 1 = 0x41, top */
static int64_t sp_extra;
static int sp_fresh;                            /* the session has yet to place its first sound */
static uint64_t sp_tick_us;
static int32_t sp_gain_now, sp_ceiling;

/* two sections of a 4th order Butterworth high-pass, 300 Hz at 48 kHz, as numbers of 28 bits */
static const int32_t sp_coef[2][5] = {          /* b0 b1 b2 a1 a2 */
	{ 258939882, -517879765, 258939882, -517680055, 249644019 },
	{ 264360210, -528720420, 264360210, -528516529, 260488854 },
};
static int64_t sp_x[2][2][2], sp_y[2][2][2], sp_env[2];        /* by channel, section, age */

static uint64_t
sp_index(uint64_t ns)
{
	return ns / 125000U * 6U + ns % 125000U * 6U / 125000U;         /* x 48000 / 10^9 */
}

/* one sample of channel ch, 16 bits in, 32 bits out */
static int32_t
sp_dsp(int ch, int32_t in)
{
	int64_t v = (int64_t)in * 4096, a;

	for (int k = 0; k < 2; k++) {
		const int32_t *c = sp_coef[k];
		int64_t *x = sp_x[ch][k], *o = sp_y[ch][k];
		int64_t y = (c[0] * v + c[1] * x[0] + c[2] * x[1] - c[3] * o[0] - c[4] * o[1]) >> 28;

		x[1] = x[0];
		x[0] = v;
		o[1] = o[0];
		o[0] = y;
		v = y;
	}
	v = v * sp_gain_now / 65536 * sp_ceiling / 65536;
	/* the limiter: at once down, slowly back */
	a = v < 0 ? -v : v;
	sp_env[ch] = a > sp_env[ch] ? a : sp_env[ch] - (sp_env[ch] >> 13);
	if (sp_env[ch] > (int64_t)sp_ceiling << 11) {
		v = v * ((int64_t)sp_ceiling << 11) / sp_env[ch];
	}
	a = (v < 0 ? -v : v) >> 12;
	sp_peak_out[ch] = a > sp_peak_out[ch] ? (int)a : sp_peak_out[ch];
	return (int32_t)(v * 16);
}

/* the volume moves to its new place within about 20 ms */
static void
sp_gain_step(void)
{
	int64_t a = (int64_t)sp_gain - sp_gain_now;

	sp_gain_now += (int32_t)(a / 256 + (a > 0) - (a < 0));
}

/* what lies on the timeline before to will not be played. With the lock held */
static void
sp_skip(uint64_t to)
{
	if (to <= sp_read) {
		return;
	}
	for (uint64_t i = to - sp_read > SP_WAIT ? to - SP_WAIT : sp_read; i < to; i++) {
		sp_wait_ring[i % SP_WAIT][0] = sp_wait_ring[i % SP_WAIT][1] = 0;
	}
	sp_read = to;
}

/* the beginning of a write: where on the timeline it goes. 0 = never mind it */
static int
sp_begin(const struct sp_head *h, uint64_t due_ns, uint64_t now_ns, uint64_t *at)
{
	uint64_t t = sp_index(due_ns), now = sp_index(now_ns);

	sp_lock();
	sp_gain = h->gain > 65536U ? 65536U : h->gain;
	if (sp_dead) {
		sp_unlock();
		return -1;
	}
	if (!sp_awake && now > SP_LATENCY) {
		sp_skip(now - SP_LATENCY);
	}
	if (t + 4 >= sp_next && t <= sp_next + 4) {     /* it goes on from the last one: a rounded clock must not leave a gap */
		t = sp_next;
	}
	*at = t;
	sp_next = t + h->frames;
	sp_given += h->frames;
	sp_unlock();
	return h->frames != 0 && t < now + SP_WAIT / 2 && t + SP_WAIT > now;
}

/* its samples, some at a time */
static void
sp_put_samples(uint64_t at, const int16_t *s, uint32_t frames)
{
	int wake = 0;

	sp_lock();
	for (uint32_t i = 0; i < frames; i++, at++) {
		int l = s[2 * i], r = s[2 * i + 1], m;

		m = (l < 0 ? -l : l) > (r < 0 ? -r : r) ? (l < 0 ? -l : l) : (r < 0 ? -r : r);
		if (at < sp_read) {
			sp_late += m != 0;
			continue;
		}
		if (at - sp_read >= SP_WAIT) {
			break;
		}
		sp_wait_ring[at % SP_WAIT][0] = (int16_t)l;
		sp_wait_ring[at % SP_WAIT][1] = (int16_t)r;
		if (m > 1) {
			sp_loud = at;
			sp_peak_in = m > sp_peak_in ? m : sp_peak_in;
			if (!sp_awake) {
				sp_awake = wake = 1;
				sp_first = at;
			}
		}
	}
	sp_unlock();
	if (wake) {
		sp_wake();
	}
}

/* the amplifiers set up once, off and muted, out of reset */
static int
sp_ready(void)
{
	uint32_t v = 65536;

	for (int i = 0; i < sn_top; i++) {
		v = v * 58409U >> 16;                   /* 1 dB */
	}
	sp_ceiling = (int32_t)v;
	sp_on = 0;
	for (int i = 0; i < 2; i++) {
		if (sn_amp >> i & 1) {
			sn_reset(i ? 3 : 0, 1);
		}
	}
	sn_wait(10);
	for (int i = 0; i < 2; i++) {                   /* slot 0, left, is the top one's */
		uint8_t a = (uint8_t)(0x40 + i);

		if (!(sn_amp >> i & 1)) {
			continue;
		}
		if (!sa_prepare(a, i ? 0 : 1) && !sn_amp_set(a, SA_GAIN, 0x1FU << 5, (uint32_t)sn_gain << 5)) {
			sp_on |= 1 << i;
		} else {
			sn_reset(i ? 3 : 0, 0);
		}
	}
	if (!sp_on) {
		return -1;
	}
	sn_log("5: ready for iOS: speakers %d of %d, %d dB under full scale at most, gain +%d dB, high-pass 300 Hz", sp_on, sn_amp, sn_top,
	    sn_gain);
	return 0;
}

static void
sp_ring_set(uint64_t at, int32_t l, int32_t r)
{
	uint32_t o = (uint32_t)(at % SP_RING) * 8U;

	*(volatile uint32_t *)(sn_ring + o) = (uint32_t)l;
	*(volatile uint32_t *)(sn_ring + o + 4) = (uint32_t)r;
}

/* the pump once. -1 = the DMA is gone */
static int
sp_pump(uint64_t now_ns)
{
	int pos = sn_dma_pos();
	uint64_t us = now_ns / 1000;
	int64_t want = (int64_t)sp_index(now_ns) - (int64_t)SP_LATENCY, off;

	if (pos < 0) {
		return ++sp_lost > 10 ? -1 : 0;
	}
	sp_lost = 0;
	if (sp_last < 0 || us - sp_tick_us > 120000U) { /* the first time, or so late that the ring may have gone round */
		for (uint32_t i = 0; i < SP_RING; i++) {
			sp_ring_set(i, 0, 0);
		}
		sp_pos = SP_RING + (uint32_t)pos;
		sp_put = sp_zeroed = sp_pos;
		sp_synced = 0;
	} else {
		sp_pos += (uint32_t)(pos + (int)SP_RING - sp_last) % SP_RING;
	}
	sp_last = pos;
	sp_tick_us = us;
	sp_lock();
	if (sp_fresh) {
		sp_fresh = 0;
		sp_extra = want - (int64_t)sp_first;    /* the amplifiers came on too late for the first sound */
		sp_extra = sp_extra < 0 ? 0 : sp_extra > SP_HOLD ? SP_HOLD : sp_extra;
	} else if (sp_extra != 0 && want > (int64_t)(sp_loud + SP_PAUSE)) {
		sp_extra = 0;                           /* nobody hears the place change in a pause */
		sp_synced = 0;
	}
	sp_unlock();
	want -= sp_extra;
	off = (int64_t)sp_pos + sp_base - want;
	sp_off_by = off > SP_SLIP || off < -SP_SLIP ? sp_off_by + 1 : 0;
	if (!sp_synced || sp_off_by >= 8) {
		sp_slips += sp_synced;
		sp_base = want - (int64_t)sp_pos;
		sp_synced = 1;
		sp_off_by = 0;
	}
	if (sp_put < sp_pos) {                          /* the DMA overtook us: what it missed is gone */
		sp_put = sp_pos;
	}
	sp_lock();
	for (; sp_put < sp_pos + SP_LEAD; sp_put++) {
		uint64_t t = (uint64_t)((int64_t)sp_put + sp_base);
		int32_t l = 0, r = 0;

		if (t >= sp_read) {
			sp_skip(t);
			l = sp_wait_ring[t % SP_WAIT][0];
			r = sp_wait_ring[t % SP_WAIT][1];
			sp_wait_ring[t % SP_WAIT][0] = sp_wait_ring[t % SP_WAIT][1] = 0;
			sp_read = t + 1;
		}
		sp_gain_step();
		if (sp_on == 3) {
			l = sp_dsp(0, l);
			r = sp_dsp(1, r);
		} else {
			l = r = sp_dsp(0, (l + r) / 2);
		}
		sp_ring_set(sp_put, l, r);
	}
	sp_unlock();
	for (; sp_zeroed + 64 < sp_pos; sp_zeroed++) {  /* so that a pump that stops does not leave old sound going round */
		sp_ring_set(sp_zeroed, 0, 0);
	}
	__asm__ volatile ("dsb sy" ::: "memory");
	return 0;
}

/* the amplifiers on, at full digital volume, or muted and off */
static int
sp_amps(int on)
{
	int asked[2] = { 0, 0 }, bad = 0;

	for (int i = 0; i < 2; i++) {
		if (sp_on >> i & 1) {
			if (!on) {
				(void)sa_volume((uint8_t)(0x40 + i), SA_MUTE);
			}
			asked[i] = sa_power_ask((uint8_t)(0x40 + i), on);
		}
	}
	for (int i = 0; i < 2; i++) {
		if (sp_on >> i & 1) {
			bad |= sa_power_see((uint8_t)(0x40 + i), on, asked[i]);
		}
	}
	for (int i = 0; on && !bad && i < 2; i++) {
		if (sp_on >> i & 1) {
			bad |= sa_volume((uint8_t)(0x40 + i), 0);
		}
	}
	return bad;
}

/* the fault flags of the amplifiers; -1 = one does not answer */
static int
sp_faulty(uint32_t st[2])
{
	int bad = 0;

	for (int i = 0; i < 2; i++) {
		if (sp_on >> i & 1) {
			bad |= sn_amp_rd((uint8_t)(0x40 + i), SA_IRQ1, &st[i]) || (st[i] & SA_FAULTS);
		}
	}
	return bad ? -1 : 0;
}

/* from the first sound to 10 s after the last. -1 = not again in this boot */
static int
sp_session(void)
{
	uint64_t t0 = sn_now_us(), told = t0;
	uint32_t st[2] = { 0, 0 }, given = sp_given, late = sp_late, ticks = 0, on_us;
	int slips = sp_slips, r = 0, why = 0, show = sp_shown < 24;

	sp_shown++;
	sp_last = -1;
	sp_lost = 0;
	sp_extra = 0;
	sp_fresh = 1;
	sp_peak_out[0] = sp_peak_out[1] = 0;
	memset(sp_x, 0, sizeof(sp_x));
	memset(sp_y, 0, sizeof(sp_y));
	sp_env[0] = sp_env[1] = 0;
	sp_gain_now = (int32_t)sp_gain;
	if (sp_amps(1)) {
		why = 1;
	}
	on_us = (uint32_t)(sn_now_us() - t0);
	while (!why && !sn_quiet) {
		if (sp_pump(sp_now_ns())) {
			why = 2;
		} else if (++ticks % 20 == 0 && sp_faulty(st)) {
			why = 1;
		} else {
			sp_lock();
			if (sp_index(sp_now_ns()) > sp_loud + SP_LATENCY + SP_HANG) {
				sp_awake = 0;
				why = 3;
			}
			sp_unlock();
		}
		if (ticks == 1 && show) {
			sn_log("5: sound begins, amplifiers on in %u us, held back %d ms, volume %u of 65536", on_us, (int)(sp_extra / 48), sp_gain);
		}
		if (!why && sn_now_us() - told > 15000000U && sp_told < 30) {   /* how it goes: a recovery reboot leaves no last line */
			told = sn_now_us();
			sp_told++;
			sn_log("5: %u s: %u late, %d slips, peak %d in, %d %d out, held back %d ms", (uint32_t)((told - t0) / 1000000U), sp_late - late,
			    sp_slips - slips, sp_peak_in, sp_peak_out[0], sp_peak_out[1], (int)(sp_extra / 48));
		}
		if (!why) {
			sn_wait(10);
		}
	}
	if (sn_quiet) {
		return -1;
	}
	(void)sp_amps(0);
	if (why == 1 || why == 2) {
		sn_log("5: %s, amplifiers %08x %08x, DMA %08x", why == 1 ? "amplifier fault" : "the DMA stopped", st[0], st[1],
		    sn_rd(sn_abox, SN_RDMA + 0x30));
		r = why == 2 || ++sp_faults >= 3 ? -1 : 0;
		sp_lock();
		sp_awake = 0;                           /* the next sound tries again */
		sp_unlock();
		sn_wait(1000);
	}
	if (show || why != 3) {
		sn_log("5: sound ends after %u ms: %u frames given, %u late, %d slips, peak %d in, %d %d out",
		    (uint32_t)((sn_now_us() - t0) / 1000), sp_given - given, sp_late - late, sp_slips - slips, sp_peak_in, sp_peak_out[0],
		    sp_peak_out[1]);
	}
	sp_peak_in = 0;
	return r;
}

static int
sn_run(int level)
{
	int done = 0, dma = 0;

	if (!sn_look()) {
		done = 1;
	}
	if (level == 1 || !done) {
		goto end;
	}
	sn_amps_off();
	if (sn_unlock()) {
		goto end;
	}
	done = 2;
	if (level == 2) {
		goto end;
	}
	dma = 1;
	if (sn_silence()) {
		goto end;
	}
	done = 3;
	if (level == 5) {
		if (!sp_ready()) {
			sn_log("END: step 5 of 5 good");
			return 5;               /* the DMA goes on, with silence */
		}
	} else if (level > 3 && !sn_tones()) {
		done = 4;
	}
end:
	sn_amps_off();
	if (dma) {
		sn_dma_stop();
	}
	sn_log("END: step %d of %d good", done, level);
	return done;
}
/* HOST-TEST-END */

static int
sp_dev_open(__unused dev_t dev, __unused int flags, __unused int type, __unused struct proc *p)
{
	return sp_dead ? ENXIO : 0;
}

static int
sp_dev_close(__unused dev_t dev, __unused int flags, __unused int type, __unused struct proc *p)
{
	return 0;
}

static int
sp_dev_write(__unused dev_t dev, struct uio *uio, __unused int ioflag)
{
	struct sp_head h;
	int16_t s[512];
	uint64_t due, now, at = 0;
	int e, ok;

	if (uio_resid(uio) < (user_ssize_t)sizeof(h)) {
		return EINVAL;
	}
	e = uiomove((caddr_t)&h, (int)sizeof(h), uio);
	if (e) {
		return e;
	}
	if (h.magic != SP_MAGIC || h.frames > SP_WAIT / 2 || uio_resid(uio) != (user_ssize_t)h.frames * 4) {
		return EINVAL;
	}
	absolutetime_to_nanoseconds(h.due, &due);
	absolutetime_to_nanoseconds(mach_absolute_time(), &now);
	ok = sp_begin(&h, due, now, &at);
	if (ok < 0) {
		return ENXIO;
	}
	for (uint32_t left = h.frames; left != 0;) {
		uint32_t n = left > 256 ? 256 : left;

		e = uiomove((caddr_t)s, (int)(n * 4), uio);
		if (e) {
			return e;
		}
		if (ok) {
			sp_put_samples(at, s, n);
		}
		at += n;
		left -= n;
	}
	return 0;
}

static const struct cdevsw sp_cdevsw = {
	.d_open       = sp_dev_open,
	.d_close      = sp_dev_close,
	.d_read       = eno_rdwrt,
	.d_write      = sp_dev_write,
	.d_ioctl      = eno_ioctl,
	.d_stop       = eno_stop,
	.d_reset      = eno_reset,
	.d_ttys       = NULL,
	.d_select     = eno_select,
	.d_mmap       = eno_mmap,
	.d_strategy   = eno_strat,
	.d_reserved_1 = eno_getc,
	.d_reserved_2 = eno_putc,
	.d_type       = 0,
};

/* the speaker belongs to iOS from here on */
static void
sp_serve(void)
{
	int maj = cdevsw_add(-1, &sp_cdevsw);

	if (maj < 0 || devfs_make_node(makedev(maj, 0), DEVFS_CHAR, UID_ROOT, GID_WHEEL, 0666, "s21-sound") == NULL) {
		sn_log("5: no /dev/s21-sound");
		sp_dead = 1;
	} else {
		sn_log("5: /dev/s21-sound is there");
	}
	while (!sp_dead && !sn_quiet) {
		int go;

		sp_lock();                              /* the writer sets sp_awake under it, and wakes us after */
		go = sp_awake;
		if (!go) {
			(void)assert_wait((event_t)&sp_event, THREAD_UNINT);
		}
		sp_unlock();
		if (!go) {
			thread_block(THREAD_CONTINUE_NULL);
		} else if (sp_session()) {
			sp_dead = 1;
		}
	}
	sn_amps_off();
	if (!sn_quiet) {
		sn_dma_stop();
		sn_log("5: the speaker stays off until the next boot");
	}
}

/* before a restart or a power-off (0268): both amplifiers into reset, by their pins alone; may be called with interrupts off */
void
s21_sound_quiet(void)
{
	if (sn_level == 5) {
		sn_quiet = 1;
		sn_amps_off();
	}
}

static void
sn_thread(void *arg, wait_result_t wr)
{
	(void)arg; (void)wr;
	uint8_t d[SHA256_DIGEST_LENGTH] = { 0 };
	SHA256_CTX c;

	sn_wait((unsigned)sn_wait_s * 1000U);
	sn_log("start: step %d, speaker %d", sn_level, sn_amp);
	if (sn_blob) {
		SHA256_Init(&c);
		SHA256_Update(&c, sn_blob, sn_blob_size);
		SHA256_Final(d, &c);
		sn_log("firmware: %u bytes, sha256 %02x%02x%02x%02x", sn_blob_size, d[0], d[1], d[2], d[3]);
	} else {
		sn_log("firmware: none in the boot image");
	}
	sn_pmu = ml_io_map(SN_PMU, 0x4000);
	sn_p1 = ml_io_map(SN_PERIC1, 0x1000);
	sn_p2 = ml_io_map(SN_PERIC2, 0x1000);
	sn_cmu = ml_io_map(SN_CMU, 0x4000);
	sn_abox = ml_io_map(SN_ABOX, 0x4000);
	sn_mmu = ml_io_map(SN_SYSMMU, 0xC000);
	sn_sram = ml_io_map(SN_SRAM, SN_SRAM_MAP);
	sn_ring = ml_io_map(SN_RING, 0x10000);
	if (sn_pmu && sn_p1 && sn_p2 && sn_cmu && sn_abox && sn_mmu && sn_sram && sn_ring) {
		if (sn_run(sn_level) == 5) {
			sp_serve();
		}
	} else {
		sn_log("no room to map the registers");
	}
}

/* the firmware out of the device tree, whose memory may go away later */
static void
sn_take_blob(void)
{
	DTEntry chosen;
	const void *v;
	unsigned int n;

	if (SecureDTLookupEntry(0, "/chosen", &chosen) != kSuccess ||
	    SecureDTGetProperty(chosen, "s21-calliope", &v, &n) != kSuccess) {
		return;
	}
	if (n < 0x10000 || n > SN_SRAM_MAP || (n & 3)) {
		sn_log("firmware: %u bytes is no calliope_sram.bin", n);
		return;
	}
	sn_blob = (uint8_t *)kalloc_data(n, Z_WAITOK);
	if (sn_blob) {
		memcpy(sn_blob, v, n);
		sn_blob_size = n;
	}
}

void
s21_sound_start(void)
{
	thread_t th;

	PE_parse_boot_argn("s21snd", &sn_level, sizeof(sn_level));
	if (sn_level < 1 || sn_level > 5) {
		sn_level = 0;
		return;
	}
	PE_parse_boot_argn("s21sndtop", &sn_top, sizeof(sn_top));
	if (sn_top < 4 || sn_top > 40) {
		sn_top = 12;
	}
	PE_parse_boot_argn("s21sndgain", &sn_gain, sizeof(sn_gain));
	if (sn_gain < 0 || sn_gain > 8) {
		sn_gain = 0;
	}
	if (sn_amp < 1 || sn_amp > (sn_level == 5 ? 3 : 2)) {
		sn_amp = 1;
	}
	PE_parse_boot_argn("s21sndamp", &sn_amp, sizeof(sn_amp));
	PE_parse_boot_argn("s21sndwait", &sn_wait_s, sizeof(sn_wait_s));
	if (sn_wait_s < 5 || sn_wait_s > 600) {
		sn_wait_s = 40;
	}
	sn_take_blob();
	if (kernel_thread_start(sn_thread, NULL, &th) == KERN_SUCCESS) {
		thread_deallocate(th);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/s21_sound.c' bsd/conf/files || printf 'bsd/dev/s21_sound.c\t\tstandard\n' >> bsd/conf/files
