#!/usr/bin/env python3
"""Host tests of the loudspeaker driver (xnu/patches/0260): its own source against a made-up phone. The phone has the audio
power domain, clocks, ABOX with one DMA that moves at the speed the dividers give, the hypervisor's two calls and two CS35L41 on
two open-drain wires. They show that the code does what it says, not that the real phone agrees. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')

PHONE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <assert.h>
#include <math.h>
typedef uintptr_t vm_offset_t;
static int sn_amp = 1, sn_top = 12, sn_gain;
static uint8_t *sn_blob; static uint32_t sn_blob_size;
static uint64_t now_us;
static const char *T;
static void sn_log(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); putchar('\n'); }
static void tick(void);
static void delay(int us) { now_us += (uint64_t)us; tick(); }
static int hiccup;
static void sn_wait(unsigned ms) { if (hiccup && !--hiccup) { ms += 150; } while (ms--) { now_us += 1000; tick(); } }
static uint64_t sp_now_ns(void) { return now_us * 1000; }
static int locked, woken;
static void sp_lock(void) { assert(!locked); locked = 1; }
static void sp_unlock(void) { assert(locked); locked = 0; }
static void sp_wake(void) { assert(!locked); woken++; }
static uint64_t sn_now_us(void) { return now_us; }
static uint32_t sn_rd(vm_offset_t b, uint32_t o);
static void sn_wr(vm_offset_t b, uint32_t o, uint32_t v);
static uint64_t sn_hvc(uint64_t f, uint64_t a, uint64_t b, uint64_t c, uint64_t d);
static uint8_t ldo2 = 0xEC;
static int s21_pmic_rd(unsigned s, unsigned t, unsigned r, uint8_t *v) { assert(s == 0 && t == 1 && r == 0x44); *v = ldo2; return 0; }
#include "sound.inc"
enum { PMU = 0x10000, CMU = 0x20000, ABOX = 0x30000, MMU = 0x40000, P1 = 0x50000, P2 = 0x60000 };
static uint32_t pmu[0x1000], cmu[0x1000], abox[0x1000], mmu[0x3000], p1[0x400], p2[0x400];
static uint32_t sram[SN_SRAM_MAP / 4], ring[0x4000];
static int verified, opened, enabled_at;
static uint64_t dma_t0;

/* ---- two CS35L41 ---- */
struct chip { uint32_t reg[0x6000]; int bit, n, state, rw, ack, drive0, mine; uint32_t sh, addr; } chip[2];
#define REG(c, a) (c)->reg[((a) & 0x17FFF) / 4]
static int slow_us;                             /* the amplifiers take this long to come on */
static uint64_t up_at[2];
static int loudest = -10000, tones, wires_scl = 2;
static int in_reset(int i) { return !(p1[(SN_GPB1 + 4) / 4] >> (i ? 3 : 0) & 1); }
static void amp_write(int i, uint32_t a, uint32_t v)
{
	struct chip *c = &chip[i];
	if (a == SA_IRQ1) { REG(c, a) &= ~v; return; }
	if (!strcmp(T, "novol") && a == SA_VOL) { return; }
	if (a == SA_PWR1 && ((v ^ REG(c, a)) & 1)) {
		if (v & 1) {
			assert((REG(c, SA_VOL) >> 3 & 0x7FF) == SA_MUTE);       /* never powered up loud */
			assert((int)(REG(c, SA_GAIN) >> 5 & 31) == sn_gain && (REG(c, SA_BST_PEAK) & 0x7F) == 0x10);
			assert(REG(c, 0x2084) == 0x002F1AA0U);
		}
		if ((v & 1) && slow_us) { up_at[i] = now_us + (uint64_t)slow_us; } else { REG(c, SA_IRQ1) |= v & 1 ? SA_PUP : SA_PDN; }
	}
	REG(c, a) = v;
	if (a == SA_VOL && (v >> 3 & 0x7FF) != SA_MUTE) {
		int e = (int)(v >> 3 & 0x7FF); if (e & 0x400) { e -= 0x800; }
		tones++; if (e > loudest) { loudest = e; }
		if (!strcmp(T, "fault") && tones == 2) { REG(c, SA_IRQ1) |= 0x80000000U; }
	}
}
static int scl = 1, sda = 1, flips;
static double skew = 0;
static void i2c_edge(void)
{
	uint32_t con = p2[SN_GPP9 / 4], dat = p2[SN_GPP9 / 4 + 1];
	int sdapin = 5 - wires_scl, s, d;
#define LOW(p) ((con >> ((p) * 4) & 15) == 1 && !(dat >> (p) & 1))
	s = !LOW(wires_scl); d = !LOW(sdapin);
	for (int i = 0; i < 2; i++) {
		struct chip *c = &chip[i];
		if (in_reset(i)) { c->state = 0; c->drive0 = 0; continue; }
		if (scl && s && sda && !d) { c->state = 1; c->bit = 0; c->n = 0; c->sh = 0; c->drive0 = 0; c->mine = 1; continue; }
		if (scl && s && !sda && d) { c->state = 0; c->drive0 = 0; continue; }
		if (!c->state || !c->mine) { continue; }
		if (!scl && s) {                                /* rising: take a bit */
			if (c->bit < 8 && !(c->rw && c->n)) { c->sh = c->sh << 1 | (uint32_t)d; }
			if (c->bit == 8 && c->rw && c->n && d) { c->state = 0; }        /* reader is done */
			c->bit++;
		} else if (scl && !s) {                         /* falling: put a bit */
			c->drive0 = 0;
			if (c->bit == 9) {
				c->bit = 0; c->n++;
				if (!c->rw && c->n == 5) { c->addr = c->sh; }
				if (!c->rw && c->n == 9) { amp_write(i, c->addr, c->sh); }
			}
			if (c->bit == 8) {
				if (c->n == 0) {
					c->rw = c->sh & 1;
					if ((c->sh & 0xFF) >> 1 != (uint32_t)(0x40 + i) || !strcmp(T, "silent") || (i && !strcmp(T, "loner"))) { c->mine = 0; continue; }
				}
				if (!(c->rw && c->n)) { c->drive0 = 1; }
			} else if (c->rw && c->n) {
				if (up_at[i] && now_us >= up_at[i]) { up_at[i] = 0; REG(c, SA_IRQ1) |= SA_PUP; }
				uint32_t v = REG(c, c->addr);
				if (!strcmp(T, "flip") && c->addr == SA_OTP + 40 && c->n == 1 && c->bit == 0) { flips++; }
				if (c->addr == SA_OTP + 40 && flips == 2) { v ^= 0x100; }
				c->drive0 = !(v >> (31 - ((c->n - 1) * 8 + c->bit)) & 1);
			}
		}
	}
	scl = s; sda = d;
}
static int pin(int p)
{
	uint32_t con = p2[SN_GPP9 / 4], dat = p2[SN_GPP9 / 4 + 1];
	if (LOW(p)) { return 0; }
	return !(p == 5 - wires_scl && (chip[0].drive0 || chip[1].drive0));
}

/* ---- the rest ---- */
static uint64_t frames(void)
{
	uint32_t pll = 1179648000, bclk = pll / ((cmu[0x1800 / 4] & 0x1FF) + 1) / ((cmu[0x1834 / 4] & 0x1FF) + 1);
	return (uint64_t)((double)(now_us - dma_t0) * (1 + skew)) * (bclk / 64) / 1000000;
}
/* what the HAL does: every 512 frames, the next 512, 3 ms before they are due; and what the DMA takes out of the ring */
#define HEARD 960000
static int playing, lead_us = 3000, freq = 1000, level_in = 32767, gain_in = 65536, no_write;
static uint64_t hal_t0, hal_n, heard_from, heard_n, sound_ends = 48000;
static int32_t heard_v[HEARD], heard_r[HEARD];
static void hal(void)
{
	static int16_t b[1024];
	uint64_t at, due = hal_t0 + hal_n * 1000000 / 48000;
	if (now_us + (uint64_t)lead_us < due || no_write) { return; }
	for (int i = 0; i < 512; i++) {
		double v = hal_n + (unsigned)i < sound_ends ? level_in * sin(2 * M_PI * freq * (double)(hal_n + (unsigned)i) / 48000) : 0;
		b[2 * i] = (int16_t)v; b[2 * i + 1] = (int16_t)(sn_amp == 3 ? v / 4 : v);
	}
	struct sp_head h = { SP_MAGIC, 512, due, (uint32_t)gain_in, 0 };
	hal_n += 512;
	int ok = sp_begin(&h, due * 1000, sp_now_ns(), &at);
	if (ok > 0) { sp_put_samples(at, b, 256); sp_put_samples(at + 256, b + 512, 256); }
}
static uint64_t frames(void);
static void tick(void)
{
	static int in;
	if (!playing || in) { return; }
	in = 1;
	if (!locked) { hal(); }
	for (uint64_t f = frames(); heard_n < f; heard_n++) {
		int32_t v = (int32_t)ring[heard_n % (SN_FRAMES * SN_PERIODS) * 2];
		int32_t r = (int32_t)ring[heard_n % (SN_FRAMES * SN_PERIODS) * 2 + 1];
		assert(sn_amp == 3 || v == r);
		if (heard_n >= heard_from && heard_n - heard_from < HEARD) { heard_v[heard_n - heard_from] = v; heard_r[heard_n - heard_from] = r; }
	}
	in = 0;
}
static uint32_t sn_rd(vm_offset_t b, uint32_t o)
{
	if (b == (vm_offset_t)sram) { return sram[o / 4]; }
	switch (b) {
	case PMU: return pmu[o / 4];
	case CMU: assert(abox[0x10 / 4] & 1); return cmu[o / 4];
	case MMU: assert((cmu[0x3068 / 4] & 3) == 3 && (cmu[0x306C / 4] & 3) == 3 && o != 0xC); return mmu[o / 4];
	case ABOX:
		assert(pmu[SN_PMU_AUD_CFG / 4] & 1);
		if (o == 0x14) { return strcmp(T, "nopower") ? abox[0x10 / 4] & 1 : 0; }
		if (o == SN_RDMA + 0x30) {
			if (!enabled_at || !strcmp(T, "stall")) { return enabled_at ? 1U << 31 : 0; }
			if (!strcmp(T, "dead") || (!strcmp(T, "sync") && !(abox[0x800 / 4] & abox[0x810 / 4] & abox[0x820 / 4] & 1))) { return 0; }
			uint64_t f = frames() % (SN_FRAMES * SN_PERIODS);
			return 1U << 31 | (uint32_t)(f / SN_FRAMES) << 20 | (uint32_t)(f % SN_FRAMES) / 2;
		}
		return abox[o / 4];
	case P1: return p1[o / 4];
	case P2: if (o == SN_GPP9 + 4) { return (p2[o / 4] & ~12U) | (uint32_t)pin(2) << 2 | (uint32_t)pin(3) << 3; } return p2[o / 4];
	}
	abort();
}
static void sn_wr(vm_offset_t b, uint32_t o, uint32_t v)
{
	switch (b) {
	case PMU: assert(o == SN_PMU_AUD_PAD); pmu[o / 4] = v; return;
	case CMU: assert(abox[0x10 / 4] & 1); cmu[o / 4] = v; return;
	case MMU: mmu[o / 4] = v; return;
	case ABOX:
		if (o == SN_RDMA && ((v ^ abox[o / 4]) & 1)) {
			if (v & 1) {
				assert(opened && abox[(SN_RDMA + 8) / 4] == SN_RING && abox[(SN_RDMA + 12) / 4] == SN_RING + 61440);
				assert((abox[0x210 / 4] & 0x7F) == 4 && (abox[0x240 / 4] & 15) == 8 && (abox[0x60 / 4] >> 16 & 15) == 2);
				assert(abox[SN_UAIF / 4] == 0x01880015 && abox[SN_UAIF / 4 + 1] == 0x19C5F7DF);
				assert(!(mmu[0] & 7) && !(mmu[0x2000] & 1));
				/* the registers as t2s's own driver leaves them for this stream, run against a register file (2026-12-28) */
				static const uint32_t heard[][2] = {
					{ 0x010, 1 }, { 0x030, 6 }, { 0x034, 0x10000000 }, { 0x048, 0x10 }, { 0x060, 0x20000 }, { 0x210, 4 }, { 0x240, 8 },
					{ 0x260, 0x190019 }, { 0x264, 0x900 }, { 0x270, 0x30000001 }, { 0x290, 0x300 }, { 0x2A4, 0 }, { 0x2D0, 0x100 },
					{ 0x320, 0x02001000 }, { 0x380, 0x802C00 }, { 0x390, 0x802C80 }, { 0x394, 0x802D00 }, { 0x3A0, 0x802E00 },
					{ 0x3B0, 0x802F00 }, { 0x3C0, 0x803000 }, { 0x3D0, 0x803100 }, { 0xC20, 0x01880015 }, { 0xC24, 0x19C5F7DF },
					{ 0xC2C, 0x800000 }, { 0x1808, SN_RING }, { 0x180C, 0x9580F000 }, { 0x1810, 0x1E00 }, { 0x1814, SN_RING },
					{ 0x1818, 0x800000 }, { 0x1824, 3 },
				};
				for (unsigned i = 0; i < sizeof(heard) / sizeof(heard[0]); i++) { assert(abox[heard[i][0] / 4] == heard[i][1]); }
				assert(v == 0x00201923);
				enabled_at = 1; dma_t0 = now_us;
			} else { enabled_at = 0; }
		}
		abox[o / 4] = v; return;
	case P1: p1[o / 4] = v; i2c_edge(); return;
	case P2: p2[o / 4] = v; i2c_edge(); return;
	}
	abort();
}
static uint64_t sn_hvc(uint64_t f, uint64_t a, uint64_t b, uint64_t c, uint64_t d)
{
	assert(a == 4);
	if (f == 0xC6000110) {
		assert(b == 0x18E00000 && c == sn_blob_size && d == 0x20000 && !memcmp(sram, sn_blob, sn_blob_size));
		verified = strcmp(T, "badsig") != 0; return verified ? 0 : 0x706;
	}
	assert(f == 0xC6000102 && verified);
	opened = strcmp(T, "nostage2") != 0; return opened ? 0 : 0x804;
}
int main(int argc, char **argv)
{
	(void)argc; T = argv[1];
	int level = atoi(argv[2]);
	uint32_t bits = 0;
	for (unsigned i = 0; i < SA_TRIMS; i++) { bits += sa_trim[i].bits; }
	assert(SA_TRIMS == 99 && 80 + bits <= 32 * 32);
	pmu[SN_PMU_AUD_CFG / 4] = pmu[SN_PMU_AUD_CFG / 4 + 1] = strcmp(T, "domainoff") != 0;
	cmu[0x100 / 4] = 0x10; cmu[0x10C / 4] = strcmp(T, "nopll") ? 0xA05B0200 : 0x805B0200; cmu[0x120 / 4] = 0xBE01540F;
	cmu[0x1800 / 4] = 2; cmu[0x1834 / 4] = 7;
	for (int o = 0x2010; o <= 0x20A0; o += 4) { cmu[o / 4] = 0x00300000; }
	abox[0] = 0x41424F58; abox[1] = 0x03010100; abox[SN_UAIF / 4] = 0x01880010;
	mmu[0] = 1;
	p1[SN_GPB1 / 4] = 0x00020020;   /* neighbours in other use */
	p2[SN_GPP9 / 4] = strcmp(T, "pins") ? 0x22003322 : 0x22005322;
	if (!strcmp(T, "swapped")) { wires_scl = 3; }
	if (!strcmp(T, "ldo")) { ldo2 = 0x6C; }
	if (!strcmp(T, "top")) { sn_amp = 2; }
	if (!strcmp(T, "both") || !strcmp(T, "bothfault") || !strcmp(T, "loner") || !strcmp(T, "slow")) { sn_amp = 3; sn_top = 6; sn_gain = 4; }
	for (int i = 0; i < 2; i++) {
		REG(&chip[i], 0) = 0x35A40; REG(&chip[i], 4) = 0xA0; REG(&chip[i], SA_OTPID) = !strcmp(T, "otp8") ? 8 : !strcmp(T, "otp6") ? 6 : !strcmp(T, "otp5") ? 5 : 2; REG(&chip[i], SA_IRQ4) = 2;
		REG(&chip[i], SA_OTP + 4) = 0x1500; for (int k = 2; k < 32; k++) { REG(&chip[i], SA_OTP + 4 * k) = 0x9E3779B9U * (uint32_t)k; }
		REG(&chip[i], SA_OTP + 8) = 0xABCD0300; REG(&chip[i], SA_GAIN) = 0x233; REG(&chip[i], SA_BST_PEAK) = 0x4A;
		if (!strcmp(T, "header")) { REG(&chip[i], SA_OTP + 4) = 0x1700; }
	}
	if (strcmp(T, "noblob")) { sn_blob_size = 0x14800; sn_blob = malloc(sn_blob_size); for (unsigned i = 0; i < sn_blob_size; i++) { sn_blob[i] = (uint8_t)(i * 7 + (i >> 8)); } }
	sn_pmu = PMU; sn_cmu = CMU; sn_abox = ABOX; sn_mmu = MMU; sn_p1 = P1; sn_p2 = P2;
	sn_sram = (vm_offset_t)sram; sn_ring = (vm_offset_t)ring;
	int done = sn_run(level);
	struct chip *c = &chip[sn_amp == 2];
	if (level == 5 && done == 5) {
		assert(enabled_at && (sn_amp == 3 ? sp_on == 3 ? !in_reset(0) && !in_reset(1) : in_reset(1) && !in_reset(0) :
		    !in_reset(sn_amp == 2) && in_reset(sn_amp != 2)) && !(REG(c, SA_PWR1) & 1) && tones == 0);
		if (!strcmp(T, "slow")) { slow_us = 40000; lead_us = -20000; }
		if (sn_amp == 3) { assert((REG(&chip[0], SA_SP_RX_SLOT) & 63) == 1 && (sp_on != 3 || (REG(&chip[1], SA_SP_RX_SLOT) & 63) == 0)); }
		if (!strcmp(T, "low")) { freq = 40; }
		if (!strcmp(T, "quiet")) { level_in = 1000; gain_in = 6554; }
		if (!strcmp(T, "mute")) { gain_in = 0; }
		if (!strcmp(T, "hiccup")) { hiccup = 20; }
		if (!strcmp(T, "drift")) { skew = 0.0005; sound_ends = 480000; }
		if (!strcmp(T, "lazy")) { lead_us = -30000; }
		if (!strcmp(T, "playfault")) { REG(c, SA_IRQ1) = 0; }
		heard_from = heard_n = frames();
		hal_t0 = now_us + 20000; playing = 1;
		uint64_t start = hal_t0;
		int r = 0, sessions = 0;
		while (!sp_awake) { sn_wait(1); }
		assert(woken == 1);
		if (!strcmp(T, "bothfault")) { c = &chip[1]; }
		if (!strcmp(T, "playfault") || !strcmp(T, "bothfault")) {
			for (; sessions < 5 && !r; sessions++) {
				sp_awake = 1; T = "fault"; tones = 1; REG(c, SA_IRQ1) = 0;
				r = sp_session();
				assert(!(REG(c, SA_PWR1) & 1) && (REG(c, SA_VOL) >> 3 & 0x7FF) == SA_MUTE);
			}
			printf("PLAY sessions %d r %d\n", sessions, r);
			return 0;
		}
		if (!strcmp(T, "playstall")) { T = "dead"; }
		r = sp_session();
		uint64_t took = now_us - start;
		assert(!(REG(c, SA_PWR1) & 1) && (REG(c, SA_VOL) >> 3 & 0x7FF) == SA_MUTE && !locked);
		if (r) { printf("PLAY r %d awake %d\n", r, sp_awake); return 0; }
		/* the first frame of the sound was due at start: it must be heard SP_LATENCY later */
		uint64_t first = (uint64_t)((double)(start - dma_t0) * (1 + skew) * 48000 / 1e6) - heard_from + SP_LATENCY;
		int peak = 0, jump = 0, before = 0, after = 0, dead = 0, right = 0, start_at = -1;
		double re = 0, im = 0;
		for (uint64_t i = 0; i < heard_n - heard_from && i < HEARD; i++) {
			int v = abs(heard_v[i] >> 16), d = i ? abs((heard_v[i] >> 16) - (heard_v[i - 1] >> 16)) : 0;
			peak = v > peak ? v : peak; jump = d > jump ? d : jump;
			if (i > first + 4800) { int w = abs(heard_r[i] >> 16); right = w > right ? w : right; }
			if (start_at < 0 && v > 20) { start_at = (int)((int64_t)i - (int64_t)first); }
			if (i + 3 < first && v > before) { before = v; }
			if (i > first + sound_ends + 4800 && v > after) { after = v; }
			if (i >= first + 24000 && i < first + 28800) {
				re += (heard_v[i] >> 16) * cos(2 * M_PI * freq * (double)(i - first) / 48000);
				im += (heard_v[i] >> 16) * sin(2 * M_PI * freq * (double)(i - first) / 48000);
			}
		}
		for (uint64_t i = first + 4800; i < first + sound_ends - 100; i += 24) {        /* half a period of 1 kHz without a sound? */
			int m = 0;
			for (int k = 0; k < 24; k++) { int v = abs(heard_v[i + (unsigned)k] >> 16); m = v > m ? v : m; }
			dead += m == 0;
		}
		for (unsigned i = 0; i < SP_WAIT; i++) { assert(sp_wait_ring[i][0] == 0 && sp_wait_ring[i][1] == 0); }
		printf("PLAY r 0 took %llu peak %d jump %d before %d after %d dead %d slips %d late %u tone %d phase %d right %d begins %d on %d\n", (unsigned long long)took / 1000, peak,
		    jump, before, after, dead, sp_slips, sp_late, (int)(hypot(re, im) / 2400), (int)(atan2(re, im) * 180 / M_PI), right, start_at, sp_on);
		return 0;
	}
	assert(!enabled_at && !(abox[SN_UAIF / 4] & 1));                /* whatever happened: DMA and port stopped, */
	if (strcmp(T, "ldo") && strcmp(T, "pins")) { assert(in_reset(0) && in_reset(1)); }      /* amplifiers in reset, */
	assert((p1[SN_GPB1 / 4] & 0xFFFF0FF0U) == 0x00020020);          /* the neighbours' pins untouched */
	if (done >= 4) {
		/* trims: first 4 bits at bit 80 of the OTP, 7-bit field that starts in the same word, first field across words */
		assert((REG(c, 0x2030) & 15) == 0xD && (REG(c, 0x2030) >> 7 & 1) == (0xABCD >> 4 & 1));
		assert((REG(c, SA_SP_FORMAT) >> 24) == 32 && (REG(c, SA_SP_RX_SLOT) & 63) == (sn_amp == 2 ? 0U : 1U));
		assert(!(REG(&chip[sn_amp != 2], SA_PWR1) & 1));        /* the other one never came on */
		assert(!(REG(c, SA_PWR1) & 1) && (REG(c, SA_VOL) >> 3 & 0x7FF) == SA_MUTE);
	}
	printf("RESULT %d tones %d loudest %d touched %d\n", done, tones, loudest, (abox[4] & 1) || opened);
	return 0;
}
'''


def source():
    s = open(os.path.join(ROOT, 'xnu/patches/0260-s21-sound.sh')).read()
    m = re.search(r'/\* HOST-TEST-BEGIN.*?/\* HOST-TEST-END \*/', s, re.S)
    # memory barriers mean nothing here
    return re.sub(r'__asm__ volatile \("dsb sy" ::: "memory"\);', '', m.group(0))


with tempfile.TemporaryDirectory() as d:
    open(os.path.join(d, 'sound.inc'), 'w').write(source())
    open(os.path.join(d, 'phone.c'), 'w').write(PHONE)
    exe = os.path.join(d, 'phone')
    subprocess.run([CC, '-std=gnu11', '-Wall', '-Wextra', '-Wno-missing-field-initializers', '-Wno-unused-function', '-Werror', '-g',
                    '-fsanitize=address,undefined', '-I', d, '-o', exe, os.path.join(d, 'phone.c'), '-lm'], check=True)

    def run(case, level=4):
        p = subprocess.run([exe, case, str(level)], capture_output=True, text=True)
        assert p.returncode == 0, (case, p.stdout[-3000:], p.stderr[-3000:])
        done, tones, loud, touched = re.search(r'RESULT (\d) tones (\d+) loudest (-?\d+) touched (\d)', p.stdout).groups()
        return int(done), int(tones), int(loud), int(touched), p.stdout

    out = run('good')
    print(out[4])
    assert out[:4] == (4, 4, 0, 1) and '= 48000 Hz (48000 wanted)' in out[4]
    assert run('top')[:3] == (4, 4, 0)
    assert run('swapped')[:3] == (4, 4, 0)
    assert run('good', 1)[:4] == (1, 0, -10000, 0)              # step 1 leaves the audio block alone
    for case in ('otp6', 'otp8', 'header'):                     # every OTP layout that Linux takes, whatever its header says
        assert run(case)[:3] == (4, 4, 0), case
    look = run('otp5', 1)
    assert look[0] == 1 and look[4].count('(UNKNOWN)') == 2 and 'OTP map 2 header 00001500 abcd0300' in run('good', 1)[4]
    assert 'OTP word 10 reads' in run('flip')[4]
    good = run('good', 3)[4]
    assert 'try 2' not in good and 'RDMA8 ctrl' not in good
    again = run('sync')                                         # the second try moves: the tones follow
    assert again[:3] == (4, 4, 0) and again[4].count('RDMA8 ctrl') == 1
    assert run('dead')[4].count('RDMA8 ctrl') == 2
    assert run('noblob', 1)[0] == 1
    assert run('good', 2)[:2] == (2, 0)
    assert run('good', 3)[:2] == (3, 0)
    for case, most in (('ldo', 0), ('pins', 0), ('silent', 0), ('noblob', 1), ('domainoff', 1), ('nopower', 1), ('badsig', 1),
                       ('nostage2', 1), ('nopll', 2), ('stall', 2), ('dead', 2), ('novol', 3), ('fault', 3), ('otp5', 3), ('flip', 3)):
        got = run(case)
        assert got[0] == most, (case, got)
        assert got[1] == (2 if case == 'fault' else 0), (case, got)

    def play(case):
        p = subprocess.run([exe, case, '5'], capture_output=True, text=True)
        assert p.returncode == 0, (case, p.stdout[-3000:], p.stderr[-3000:])
        w = re.search(r'PLAY (.*)', p.stdout).group(1).split()
        return dict(zip(w[::2], map(int, w[1::2]))), p.stdout

    g, text = play('good')
    print(text[text.index('5: ready'):])
    # a full scale 1 kHz tone: at the ceiling (-12 dB), whole, at its place on the timeline, and gone 10 s after it ended
    assert 8000 <= g['tone'] <= 8240 and g['peak'] <= 8240 and g['jump'] < 1200, g
    assert g['after'] <= 1 and (g['before'], g['dead'], g['slips'], g['late']) == (0, 0, 0, 0) and 10900 < g['took'] < 11300, g
    assert 0 <= g['begins'] <= 3 and g['on'] == 1, g
    assert 0 <= g['phase'] < 60, g                              # the filter's own lead at 1 kHz, no frame lost or added
    q = play('quiet')[0]
    assert 22 <= q['tone'] <= 27, q                             # 1000 x 0.1 x 0.25
    assert play('low')[0]['tone'] <= 6                          # 40 Hz: more than 60 dB down
    assert play('mute')[0]['peak'] == 0
    d = play('drift')[0]                                        # the DMA 0.05 % fast: it takes its place anew, and goes on
    assert d['slips'] >= 1 and d['dead'] <= d['slips'] * 2 and d['tone'] > 7000, d
    z = play('lazy')[0]
    assert z['late'] > 0 and z['peak'] <= 8240, z               # writes that come too late are dropped, nothing breaks
    b = play('both')[0]                                         # two speakers, 6 dB up: each its own channel
    assert b['on'] == 3 and 16200 <= b['tone'] <= 16500 and b['peak'] <= 16500 and 4000 <= b['right'] <= 4200 and b['late'] == 0, b
    h = play('hiccup')[0]                                       # the pump held up for 150 ms: a gap, then on at the same place
    assert abs(h['phase'] - g['phase']) <= 8 and h['tone'] == g['tone'] and h['dead'] < 400, h
    w = play('slow')[0]                                         # they come on 60 ms after the sound is due: late, but whole
    assert w['late'] == 0 and w['dead'] == 0 and 0 < w['begins'] < 9600 and w['before'] == 0, w
    n = play('loner')[0]                                        # the top one does not answer: the bottom one gets both channels
    assert n['on'] == 1 and abs(n['right'] - n['tone']) <= 2, n
    assert play('bothfault')[0] == {'sessions': 3, 'r': -1}
    assert play('playfault')[0] == {'sessions': 3, 'r': -1}
    assert play('playstall')[0]['r'] == -1
    assert run('silent', 5)[0] == 0 and run('flip', 5)[0] == 3

# the kernel and SweetAudio.driver must agree on what a write looks like and on how late the sound is
k, a = (open(os.path.join(ROOT, f)).read() for f in ('xnu/patches/0260-s21-sound.sh', 'audio/SweetAudio.c'))


def number(text, name):
    return int(re.search(r'#define %s\s+(\w+?)U?\s' % name, text).group(1), 0)


assert number(k, 'SP_MAGIC') == number(a, 'SOUND_MAGIC') and number(k, 'SP_LATENCY') == number(a, 'SOUND_LATENCY')
assert '"s21-sound"' in k and '"/dev/s21-sound"' in a
print('ok')
