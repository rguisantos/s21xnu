#!/usr/bin/env python3
"""Camera host tests: patch 0270 (identity, the stream with the tables of 0272, and the receiver) against a made-up S2MPB02, two
made-up S5K3J1 sensors that answer only with their rails, clock and reset right, and a made-up CSIS block that faults when it is
touched without power or without EL3, and counts frames only when clock, PHY and receiver are set as Samsung sets them. Compiles the kernel's own source. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')

C = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
typedef uintptr_t vm_offset_t;
static uint32_t cmgp[0x400], per1[0x400], top[0x1000];
static vm_offset_t cm_cmgp = (vm_offset_t)cmgp, cm_peric1 = (vm_offset_t)per1, cm_top = (vm_offset_t)top;
static char logs[8000];
static void cm_log(const char *f, ...) { va_list a; size_t n = strlen(logs); va_start(a, f);
	vsnprintf(logs + n, sizeof(logs) - n, f, a); va_end(a); assert(strlen(logs + n) < 199); strcat(logs, "\n"); }
void delay(int us);
static void cm_wait(unsigned ms) { delay((int)ms * 1000); }
static uint64_t now_us;
static uint64_t cm_ms(void) { return now_us / 1000; }
/* the CSIS block: five pieces, readable only while the domain has power and EL3 opened it */
static uint32_t pmu[0x1000];
static uint8_t *blk;
enum { B_CMU, B_SYS, B_CS3, B_CS4, B_PHY, B_N };
#define BL(n) ((uint32_t *)(void *)(blk + (n) * 0x4000))
static vm_offset_t cm_pmu = (vm_offset_t)pmu, cm_cmu, cm_sys, cm_csi[2], cm_phy;
static int rxon, el3, el3_no, pwr_no, pd_was, smcs[2], pm_no;
static uint8_t mp[256];
static void gate(void) { mprotect(blk, B_N * 0x4000, rxon && el3 ? PROT_READ | PROT_WRITE : PROT_NONE); }
static uint64_t cm_smc(uint64_t on)
{
	assert(rxon && on < 2);
	smcs[on]++;
	if (el3_no == 1 + (int)on) { return 7; }
	if (on) { el3 = 1; gate(); }
	return 0;
}
int s21_pmic_rd(unsigned sp, unsigned ty, unsigned r, uint8_t *v) { assert(!sp && ty == 1); if (pm_no == 1) { return -1; } *v = mp[r]; return 0; }
int s21_pmic_wr(unsigned sp, unsigned ty, unsigned r, uint8_t v)
{
	assert(!sp && ty == 1 && (r == 0x50 || r == 0x57) && (mp[r] & 0x3F) == (v & 0x3F));
	if (pm_no != 2) { mp[r] = v; }
	return 0;
}
#include "tables.h"
#include "cam.c"

/* one I2C device on a CMGP bank */
struct dev { uint32_t bank; uint8_t addr; int regw; int scl, sda, drive0, bit, state, got; uint8_t sh; uint32_t ptr; };
enum { IDLE, ADDR, WRITE, READ };
static struct dev D[3] = { { 0x00, 0x59, 1, 1, 1, 0, 0, 0, 0, 0, 0 }, { 0xC0, 0x2D, 2, 1, 1, 0, 0, 0, 0, 0, 0 },
	{ 0xE0, 0x2D, 2, 1, 1, 0, 0, 0, 0, 0, 0 } };
static uint8_t pm[256], sens[2][8] = { { 0x30, 0xA1, 0xA2 }, { 0x30, 0xA1, 0xA2 } };
/* sensor writes: whole messages, in order; pages 0x2000 and 0x4000; a stream that needs the mode table */
static uint8_t page[2][2][0x10000];
static struct cm_reg said[2][4000];
static int nsaid[2], pg[2], nostream, partner, nostop, runs[2], left_on;
static uint32_t nack = 0x10000;
static uint64_t since[2];
static void sensor_wrote(int i, uint32_t reg, const uint8_t *v, int n)
{
	uint32_t d = n == 2 ? (uint32_t)v[0] << 8 | v[1] : v[0];
	uint8_t *p = page[i][pg[i]];
	int was = page[i][1][0x100] & 1;
	assert(cm_level >= 2 && (n == 1 || n == 2) && nsaid[i] < 4000);
	said[i][nsaid[i]++] = (struct cm_reg){ (uint16_t)reg, (uint16_t)d, (uint8_t)n };
	if (reg == 0xFCFC) { assert(d == 0x4000 || d == 0x2000); pg[i] = d == 0x4000; return; }
	if (pg[i] && reg == 0x6010) { memset(page[i], 0, sizeof page[i]); return; }
	if (nostop && pg[i] && reg == 0x100 && !(v[0] & 1)) { return; }
	memcpy(p + reg, v, (size_t)n);
	if (!was && (page[i][1][0x100] & 1)) { since[i] = now_us; runs[i]++; }
}
static uint8_t count(int i)
{
	const uint8_t *a = page[i][1];
	int ok = (a[0x100] & 1) && a[0x34C] == 0x07 && a[0x34D] == 0x20 && a[0x340] == 0x05 && !nostream;
	if (partner && !a[0xA71]) { ok = 0; }
	return ok ? (uint8_t)((now_us - since[i]) / 33333 % 255) : 0xFF;
}
static int crossed, nopull, stuck = -1, dead = -1, drop_reg = -1, order_ok = 1, ons[2];
#define PIN(b, o, p) (((b)[(o) / 4] >> ((p) * 4)) & 0xF)
#define OUT1(b, o, p) (PIN(b, o, p) == 1 && (((b)[(o) / 4 + 1] >> (p)) & 1))
static int powered(int i)               /* every rail right */
{
	return (pm[0x0F] & 0xC0) && pm[0x10] == 0x48 && (pm[0x0D] & 0xC0) && pm[0x0E] == 0x90 && pm[0x23] == 0xB0 && pm[0x21 + i] == 0xA4 && OUT1(per1, 0x40, i ? 0 : 2);
}
static int alive(int i)
{
	uint32_t n = i ? 2 : 0;
	return powered(i) && OUT1(cmgp, i ? 0x280 : 0x260, 0) && PIN(per1, 0xE0, n) == 2 && !(top[0x1018 / 4 + n] & 1) &&
	    !(top[0x1814 / 4 + n] & 31) && (top[0x201C / 4 + n] >> 20 & 3) == 3 && (top[0x300C / 4 - 2 + n] & 3) == 2;
}
static uint8_t rd(int k, uint32_t a) { 
	if (k == 0 && (a == 0x0D || a == 0x0F) && (pm[a] & 0xC0)) { return pm[a] | 2; }         /* seen in log 137 */
	return k == 0 ? pm[a & 255] : a == 5 && cm_level >= 2 ? count(k - 1) : a < 8 ? sens[k - 1][a] : page[k - 1][1][a & 0xFFFF]; }
static uint8_t msg[3][4];
static int nmsg[3];
static void flush(int k)                /* the end of a message */
{
	if (k && nmsg[k]) { sensor_wrote(k - 1, D[k].ptr - (uint32_t)nmsg[k], msg[k], nmsg[k]); }
	nmsg[k] = 0;
}
static int rxerr, norx, seen_rx[2], rxbusy;
static uint64_t rx_since[2];
static int phy_ok(int i)
{
	uint32_t *p = BL(B_PHY) + (0x2B00 + 0x800 * i) / 4, *b = BL(B_PHY) + 0x1000 / 4;
	int ok = p[0] == 1 && p[1] == 0x1450 && p[2] == 1 && p[3] == 0xEA40 && p[4] == 2 && p[5] == 0x8600 && p[6] == 0x4000 && p[12] == 0x301 &&
	    b[0] == 0x10 && b[1] == 0x110 && b[2] == 0x3223;
	for (int l = 1; l <= 4; l++) {
		uint32_t *q = p + l * 0x40;
		ok = ok && q[0] == 1 && q[1] == 0x1450 && q[2] == 1 && q[3] == 0xEA40 && q[4] == 0x304 && q[5] == 0x8600 && q[6] == 0x4000 &&
		    q[9] == (i == 0 && l < 4 ? 0x40U : 0) && q[12] == 9 && q[13] == 3 && (q[16] & 1) && q[20] == 0x81A;
	}
	return ok && (BL(B_SYS)[0x500 / 4] >> (3 + i) & 1) && (pmu[0x710 / 4] & 1) && (mp[0x50] == 0xC6 || mp[0x50] == 0xCA) && mp[0x57] == 0xEC;
}
static int rx_ok(int i)
{
	uint32_t *s = BL(B_CS3 + i), *m = BL(B_CMU);
	return (s[1] & 0x300F0B) == 0xB01 && (s[0x704 / 4] & 0x1F) == 0x1F && s[0x40 / 4] == 0x20AC && s[0x44 / 4] == 0x05580720 &&
	    s[0x50 / 4] == 0x120AC && s[0x54 / 4] == 0x01560720 && s[3] == 0xF && (m[0x31B4 / 4 + i] & 7) == 1 && (m[0x600 / 4] & 0x10) &&
	    (m[0x1800 / 4] & 7) == 3 && (top[0x104C / 4] & 7) == 1 && (top[0x1848 / 4] & 15) == 1 && phy_ok(i);
}
static void rx_world(void)
{
	uint32_t want = pmu[0x1E80 / 4] & 1;
	if (want && !rxon && !pwr_no) {         /* a block that powers up forgets everything */
		rxon = 1; mprotect(blk, B_N * 0x4000, PROT_READ | PROT_WRITE); memset(blk, 0, B_N * 0x4000);
		BL(B_CS3)[0] = BL(B_CS4)[0] = 0x05040000; BL(B_CS3)[1] = BL(B_CS4)[1] = 0x100000; BL(B_CMU)[0x1804 / 4] = 0; el3 = 0; gate();
	} else if (!want && rxon) {
		assert(el3 && smcs[0] && !(BL(B_CMU)[0x800 / 4] >> 24 & 1) && (BL(B_CMU)[0x31C4 / 4] & 7) == 4 && !(BL(B_CMU)[0x600 / 4] & 0x10));
		assert(!(BL(B_CS3)[1] & 1) && !(BL(B_CS4)[1] & 1));
		rxon = el3 = 0; gate();
	}
	pmu[0x1E84 / 4] = (uint32_t)rxon;
	if (!rxon || !el3) { return; }
	if (rxbusy) { BL(B_CMU)[0x600 / 4] |= 0x10000; }
	for (int i = 0; i < 2; i++) {
		uint32_t *s = BL(B_CS3 + i);
		int live = (s[1] & 1) && count(i ^ crossed) != 0xFF;
		s[1] &= ~2U;
		if (live && !seen_rx[i]) { seen_rx[i] = 1; rx_since[i] = now_us; assert(s[0x500 / 4] == 0); }
		if (!live) { seen_rx[i] = 0; }
		if (s[5] == ~0U) { s[5] = 0; } if (s[7] == ~0U) { s[7] = 0; }
		if (live && !norx && rx_ok(i)) {
			s[0x500 / 4] = s[0x504 / 4] = (uint32_t)((now_us - rx_since[i]) / 33333);
			s[7] = 6; s[5] = rxerr ? 0x10 : now_us - rx_since[i] < 50000 ? 2 : 0;
		}
	}
}
void delay(int us)
{
	now_us += (uint64_t)us;
	rx_world();
	for (int i = 0; i < 2; i++) {
		if (OUT1(cmgp, i ? 0x280 : 0x260, 0) && !powered(i)) { order_ok = 0; }  /* reset let go without power */
		if (alive(i)) { ons[i] = 1; }
	}
	assert(!(powered(0) && powered(1)));
	for (int k = 0; k < 3; k++) {
		struct dev *v = &D[k];
		uint32_t *con = &cmgp[v->bank / 4], *dat = con + 1;
		int up = k == 0 || (pm[0x23] & 0x80), on = k == 0 || (alive(k - 1) && dead != k - 1);
		int hi = !nopull || k == 0 || (con[2] & 0xFF) == 0x33;
		int c = (con[0] & 0xF) != 1 && up && hi && stuck != k, m = ((con[0] >> 4) & 0xF) != 1 && up && hi, d = m && !v->drive0;
		if (k && (page[k - 1][1][0x100] & 1) && !powered(k - 1)) { left_on |= !nostop; page[k - 1][1][0x100] = 0; }
		if (!on) { v->state = IDLE; v->drive0 = 0; }
		else if (c && v->scl && d != v->sda) { flush(k); v->state = d ? IDLE : ADDR; v->bit = 0; v->drive0 = 0; v->sh = 0; }
		else if (c && !v->scl) {
			if (v->state != IDLE && v->bit < 8 && v->state != READ) { v->sh = (uint8_t)(v->sh << 1 | d); }
			if (v->state == READ && v->bit == 8 && d) { v->state = IDLE; }
			if (v->state != IDLE) { v->bit++; }
		} else if (!c && v->scl && v->state != IDLE) {
			if (v->bit == 8 && v->state != READ) {
				v->drive0 = v->state == ADDR ? (v->sh >> 1) == v->addr : !(k && v->got == 1 && (v->ptr << 8 | v->sh) == nack);
				if (!v->drive0) { v->state = IDLE; }
			} else if (v->bit == 9 || (v->bit == 0 && v->state == READ)) {
				int was = v->state;
				v->drive0 = 0; v->bit = 0;
				if (was == ADDR) { v->state = v->sh & 1 ? READ : WRITE; v->got = 0; }
				else if (was == WRITE) {
					if (v->got < v->regw) { v->ptr = v->got ? v->ptr << 8 | v->sh : v->sh; v->got++; }
					else if (k) { assert(cm_level >= 2 && nmsg[k] < 2); msg[k][nmsg[k]++] = v->sh; v->ptr++; }
					else { if ((int)v->ptr != drop_reg) { pm[v->ptr & 255] = v->sh; } v->ptr++; }
				} else { v->ptr++; }
				v->sh = 0;
			} else { v->drive0 = 0; }
			if (v->state == READ && v->bit < 8) { v->drive0 = !((rd(k, v->ptr) >> (7 - v->bit)) & 1); }
		}
		d = m && !v->drive0; v->scl = c; v->sda = d;
		if ((con[0] & 0xF) != 1) { *dat = (*dat & ~1U) | (uint32_t)c; }
		if (((con[0] >> 4) & 0xF) != 1) { *dat = (*dat & ~2U) | (uint32_t)d << 1; }
	}
}
/* what the sensor got is the tables, in order, and nothing else */
static void check_said(int i, int hows)
{
	const struct cm_reg embed = { 0x118, 0, 1 }, back = { 0xFCFC, 0x4000, 2 }, on0 = { 0x100, 0x103, 2 }, on1 = { 0x100, 1, 1 },
	    stop = { 0x100, 0, 1 };
	int k = 0;
	#define SAME(e) (assert(k < nsaid[i] && said[i][k].addr == (e).addr && said[i][k].data == (e).data && \
	    said[i][k].bytes == (e).bytes), k++)
	#define TABLE(t) for (size_t j = 0; j < sizeof(t) / sizeof((t)[0]); j++) { if ((t)[j].bytes) { SAME((t)[j]); } }
	for (int h = 0; h < hows; h++) {
		TABLE(cm_3j1_global) TABLE(cm_3j1_1824x1368) SAME(embed);
		if (h == 0) { TABLE(cm_3j1_single) SAME(back); SAME(on0); } else { SAME(on1); }
		SAME(stop);
	}
	assert(k == nsaid[i]);
}
int main(int argc, char **argv)
{
	const char *t = argc > 1 ? argv[1] : "";
	int same = 1;
	static const uint8_t found[0x33] = {    /* the owner's phone, log 134 */
		0x00, 0x00, 0xdf, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xc8, 0x18, 0xc0, 0x18, 0x40, 0x18, 0x48,
		0x50, 0x3b, 0x37, 0xff, 0x33, 0x57, 0x34, 0x80, 0x23, 0x80, 0x3c, 0xae, 0x90, 0x18, 0x20, 0x20, 0x30,
		0x30, 0x30, 0x30, 0x30, 0x30, 0x30, 0x58, 0x58, 0x5c, 0x58, 0x58, 0x58, 0x5e, 0x6c, 0xff, 0xff, 0xff };
	memcpy(pm, found, sizeof found);
	for (int i = 0; i < 8; i++) { top[0x1018 / 4 + i] = 1; top[0x1814 / 4 + i] = 3; top[0x201C / 4 + i] = 1U << 28; top[0x3004 / 4 + i] = 4; }
	cmgp[0] = 0x22; cmgp[0xC0 / 4 + 2] = 0x11; cmgp[0xE0 / 4 + 2] = 0x11; cmgp[0xE0 / 4] = 0x33;
	per1[0x40 / 4] = 0x1000; per1[0x44 / 4] = 0x8; per1[0xE0 / 4] = 0x111111; per1[0xE8 / 4] = 0x111111;
	if (!strcmp(t, "buckv")) { pm[0x0D] = 0xD8; pm[0x0E] = 0x80; }
	if (!strcmp(t, "ldobusy")) { pm[0x23] = 0x98; }
	if (!strcmp(t, "ldoon")) { pm[0x23] = 0xB0; pm[0x0D] = 0xD8; pm[0x0E] = 0x90; pm[0x0F] = 0xD8; }
	if (!strcmp(t, "bbv")) { pm[0x10] = 0x70; }
	if (!strcmp(t, "bbdrop")) { drop_reg = 0x0F; }
	if (!strcmp(t, "buckdrop")) { drop_reg = 0x0E; }
	if (!strcmp(t, "pmstuck")) { stuck = 0; }
	if (!strcmp(t, "nopull")) { nopull = 1; }
	if (!strcmp(t, "eint")) { cmgp[0x260 / 4] = 0xF; cmgp[0xC0 / 4] = 0xFF; }
	if (!strcmp(t, "stuck")) { stuck = 1; }
	if (!strcmp(t, "dead")) { dead = 0; }
	if (!strcmp(t, "other")) { sens[1][1] = 0xB1; }
	if (!strcmp(t, "drop")) { drop_reg = 0x21; }
	if (!strcmp(t, "pins")) { cmgp[0x260 / 4] = 2; }
	if (!strcmp(t, "pmpins")) { cmgp[0] = 0x21; }
	cm_level = argc > 2 ? argv[2][0] - '0' : 1;
	blk = mmap(NULL, B_N * 0x4000, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	assert(blk != MAP_FAILED);
	cm_cmu = (vm_offset_t)BL(B_CMU); cm_sys = (vm_offset_t)BL(B_SYS); cm_phy = (vm_offset_t)BL(B_PHY);
	cm_csi[0] = (vm_offset_t)BL(B_CS3); cm_csi[1] = (vm_offset_t)BL(B_CS4);
	mp[0x50] = 0xC6; mp[0x57] = 0x2C;       /* LDO13 as in log 148 */
	 pmu[0x710 / 4] = 0x4; top[0x104C / 4] = 0x10000007; top[0x1848 / 4] = 0x10000003;
	top[0x28C / 4] = 0xA0000000 | 102 << 16 | 2 << 8 | 1;
	if (!strcmp(t, "domon")) { pmu[0x1E80 / 4] = 1; delay(1); el3 = 1; gate(); BL(B_CMU)[0x600 / 4] = 0x10; BL(B_CMU)[0x1800 / 4] = 2;
		BL(B_CMU)[0x31B4 / 4] = 6; BL(B_CMU)[0x31B8 / 4] = 6; BL(B_PHY)[0x400] = 5; BL(B_SYS)[0x500 / 4] = 1; el3 = 0; gate(); pd_was = 1; }
	if (!strcmp(t, "pwrno")) { pwr_no = 1; }
	if (!strcmp(t, "el3no")) { el3_no = 2; }
	if (!strcmp(t, "el3off")) { el3_no = 1; }
	if (!strcmp(t, "ldov")) { mp[0x57] = 0x1C; }
	if (!strcmp(t, "ldohigh")) { mp[0x50] = 0x14; }
	if (!strcmp(t, "ldodrop")) { pm_no = 2; mp[0x50] = 0x0A; }
	if (!strcmp(t, "ldooff")) { mp[0x50] = 0x0A; }
	if (!strcmp(t, "ldolow")) { mp[0x50] = 0xC2; }
	if (!strcmp(t, "crossed")) { crossed = 1; }
	if (!strcmp(t, "ldoread")) { pm_no = 1; }
	if (!strcmp(t, "pll")) { top[0x28C / 4] = 0; }
	if (!strcmp(t, "busy")) { rxbusy = 1; }
	if (!strcmp(t, "norx")) { norx = 1; }
	if (!strcmp(t, "rxerr")) { rxerr = 1; }
	if (!strcmp(t, "nostream")) { nostream = 1; }
	if (!strcmp(t, "partner")) { partner = 1; }
	if (!strcmp(t, "nostop")) { nostop = 1; }
	if (!strcmp(t, "nack")) { nack = 0x0A7A; }
	if (!strcmp(t, "nackon")) { nack = 0x0100; }
	delay(1);
	uint8_t p0[256]; uint32_t c0[0x400], q0[0x400], t0[0x1000];
	memcpy(p0, pm, 256); memcpy(c0, cmgp, sizeof c0); memcpy(q0, per1, sizeof q0); memcpy(t0, top, sizeof t0);
	uint8_t m0[256]; uint32_t u0[0x1000]; memcpy(m0, mp, 256); memcpy(u0, pmu, sizeof u0);
	cm_run();
	delay(1);
	same = !memcmp(p0, pm, 256) && !memcmp(t0, top, sizeof t0);
	if (memcmp(m0, mp, 256) || (memcmp(u0, pmu, sizeof u0) && el3_no == 0)) { same = 0; }
	if (cm_level < 3) { assert(!smcs[0] && !smcs[1] && !rxon); }
	if (pd_was) {                           /* found on: left on, as it was */
		assert(rxon && !smcs[0] && smcs[1] == 2 && BL(B_CMU)[0x600 / 4] == 0x10 && BL(B_CMU)[0x1800 / 4] == 2 && BL(B_CMU)[0x31B4 / 4] == 6 &&
		    BL(B_CMU)[0x31B8 / 4] == 6 && BL(B_PHY)[0x400] == 5 && !BL(B_PHY)[0x401] && BL(B_SYS)[0x500 / 4] == 1 && !(BL(B_CS3)[1] & 1));
	} else if (!el3_no) { assert(!rxon); }
	for (int i = 0; i < 0x400; i++) {       /* pins: function and pull always, level only where it is driven */
		int data = i % 8 == 1;
		if (!data && (c0[i] != cmgp[i] || q0[i] != per1[i])) { same = 0; }
	}
	if ((per1[0x44 / 4] & 8) != 8) { same = 0; }
	if (cm_level == 1) { assert(!nsaid[0] && !nsaid[1]); }
	else if (cm_level == 3) { assert(strcmp(t, "good") || (runs[0] == 2 && runs[1] == 2)); }
	else if (!strcmp(t, "good")) { check_said(0, 1); check_said(1, 1); assert(runs[0] == 1 && runs[1] == 1); }
	else if (!strcmp(t, "partner") || !strcmp(t, "nostream")) { check_said(0, 2); check_said(1, 2); }
	assert(!left_on);                       /* the power never goes while it streams */
	printf("%d %d %d%d\n%s", same, order_ok, ons[0], ons[1], logs);
	return 0;
}
'''

text = open(os.path.join(ROOT, 'xnu/patches/0270-s21-camera.sh')).read()
src = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", text, re.S)[1]
part = src.split('/* HOST-TEST-BEGIN', 1)[1].split('*/\n', 1)[1].split('/* HOST-TEST-END', 1)[0]
OK = ('camera supply on (was off)', 'tele 3x: model 30a1 rev a2 = S5K3J1', 'tele 10x: model 30a1 rev a2 = S5K3J1', 'done')
CASES = {
    'good': ('11', OK),
    'nopull': ('11', OK),
    'eint': ('11', OK),
    'ldoon': ('11', ('camera supply on (was on)',) + OK[1:]),                                                    # already on and right: used, left on
    'dead': ('11', ('tele 3x: no answer', OK[2], 'done')),
    'stuck': ('01', ('tele 3x: its I2C is not idle', OK[2], 'done')),
    'other': ('11', (OK[1], 'tele 10x: model 30b1 rev a2, NOT a 3J1', 'done')),
    'buckv': ('00', ('rail 0d is on at 80, not 90', 'done')),
    'buckdrop': ('00', ('rail 0d did not take its voltage (40 -> 40)', 'done')),
    'ldobusy': ('00', ('rail 23 is on at 18, not 30', 'done')),
    'drop': ('01', ('rail 21 did not take its voltage', OK[2], 'done')),
    'pins': ('01', ('tele 3x: pins in other use', OK[2], 'done')),
    'bbv': ('00', ('the camera supply is set to 70',)),
    'bbdrop': ('00', ('rail 0f did not turn on (18 -> 18)', 'done')),
    'pmstuck': ('00', ('camera PMIC bus in use or not idle',)),
    'pmpins': ('00', ('camera PMIC bus in use or not idle',)),
}
S = '1824x1368, 1431 lines a frame'
# s21cam=2: name -> (which sensors came alive, what the log says, how many 'start 0' lines count 17 to 19 frames in 0.6 s)
CASES2 = {
    'good': ('11', (OK[1], 'tele 3x: tables in, ' + S, 'start 0, ', ' = streaming', 'tele 3x: stream off (counter ff)', OK[2],
                    'tele 10x: tables in, ' + S, ' = streaming', 'tele 10x: stream off (counter ff)', 'done'), 2),
    'other': ('11', (OK[1], ' = streaming', 'NOT a 3J1', 'done'), 1),
    'dead': ('11', ('tele 3x: no answer', OK[2], ' = streaming', 'done'), 1),
    'partner': ('11', ('start 0, 0 frames', 'NOT streaming', 'start 1, ', ' = streaming', OK[2], 'done'), 2),
    'nostream': ('11', ('start 0, 0 frames', 'start 1, 0 frames', OK[2], 'start 0, 0 frames', 'start 1, 0 frames', 'done'), 0),
    'nostop': ('11', (' = streaming', 'stream off not seen', OK[2], 'done'), 2),
    'nack': ('11', ('tele 3x: global table stopped at', '(0a7a)', OK[2], 'global table stopped at', 'done'), 0),
    'nackon': ('11', ('stream on was refused', 'stream off refused', OK[2], 'done'), 0),
}
def two(*w):
    return ALONE + ('tele 3x: ',) + w + ('tele 10x: ',) + w + ('done',)


ALONE = ('tele 3x: start 0, ', ' = streaming', 'tele 10x: start 0, ', ' = streaming')
UP = 'receiver up at 331 MHz'
GOT = "frames of the sensor's 1"
# s21cam=3: both sensors alone first; then again with the receiver, whose failures must not change the sensor's own count
CASES3 = {
    'good': ('11', two('PHY supplies found at c6 and 2c', UP, '(domain was off, clock was 7/3)', ' = streaming', GOT, ' = receiving', 'after 200 ms 00000000/06', 'stream off (counter ff)'), 4),
    'domon': ('11', two(UP, '(domain was on', ' = streaming', GOT, ' = receiving'), 4),
    'norx': ('11', ALONE + ('tele 3x: ', UP, '= NO frame got in', 'tele 10x: ', UP, '= NO frame got in', 'tele 3x: now with the other receiver, CSIS4', UP,
                    '= NO frame got in', 'tele 10x: now with the other receiver, CSIS3', UP, '= NO frame got in', 'done'), 6),
    'crossed': ('11', ALONE + ('tele 3x: ', UP, '= NO frame got in', 'tele 10x: ', UP, '= NO frame got in', 'other receiver, CSIS4', UP, ' = receiving',
                       'other receiver, CSIS3', UP, ' = receiving', 'done'), 6),
    'ldooff': ('11', two('PHY supplies found at 0a and 2c', UP, ' = receiving'), 4),
    'ldolow': ('11', two('PHY supply 50 is at c2', ' = streaming'), 4),
    'rxerr': ('11', two(UP, ' = streaming', GOT, '= frames WITH errors', 'after 200 ms 00000010'), 4),
    'pwrno': ('11', two('the CSIS domain did not power up', ' = streaming'), 4),
    'el3no': ('11', two('EL3 did not open the CSIS domain (7)', ' = streaming'), 4),
    'el3off': ('11', ALONE + (UP, ' = receiving', 'EL3 refused the power down (7)', 'stopping: something was not put back', 'done'), 3),
    'ldov': ('11', two('PHY supply 57 is at 1c', ' = streaming'), 4),
    'ldohigh': ('11', two('PHY supply 50 is at 14', ' = streaming'), 4),
    'ldodrop': ('11', two('PHY supply 50 did not turn on (0a -> 0a)', ' = streaming'), 4),
    'ldoread': ('11', two('PHY supply 50 not readable', ' = streaming'), 4),
    'pll': ('11', two('PLL_SHARED4 is not ready', ' = streaming'), 4),
    'busy': ('11', ALONE + ('clock stayed busy', 'clock NOT restored', ' = streaming', 'stopping'), 3),
    'partner': ('11', ('start 1, ', ' = streaming', 'start 1, ', ' = streaming', UP, '0 frames of', UP, 'start 1, ', ' = receiving', UP, UP,
                       ' = receiving', 'done'), 4),
    'other': ('11', ('start 0, ', ' = streaming', 'NOT a 3J1', 'tele 3x: receiver up', ' = receiving', 'done'), 2),
    'nostream': ('11', ('no sensor streamed, the receiver is not tried', 'done'), 0),
    'nackon': ('11', ('stream on was refused', 'no sensor streamed', 'done'), 0),
}
tables = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n",
                   open(os.path.join(ROOT, 'xnu/patches/0272-s21-camera-3j1-tables.sh')).read(), re.S)[1]
with tempfile.TemporaryDirectory() as d:
    for name, body in (('cam.c', part), ('t.c', C), ('tables.h', tables + '\n')):
        with open(os.path.join(d, name), 'w') as f:
            f.write(body)
    exe = os.path.join(d, 't')
    p = subprocess.run([CC, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                        '-I', d, os.path.join(d, 't.c'), '-o', exe], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    for case, ons, want, level in ([(c, o, w, []) for c, (o, w) in CASES.items()] +
                                   [(c, o, w, ['2']) for c, (o, w, _) in CASES2.items()] +
                                   [(c, o, w, ['3']) for c, (o, w, _) in CASES3.items()]):
        p = subprocess.run([exe, case] + level, capture_output=True, text=True, timeout=60)
        out = p.stdout
        assert p.returncode == 0, (case, p.stderr)
        assert out.split('\n')[0] == '1 1 ' + ons, (case, out)         # all put back, power before reset, which one woke
        pos = 0
        for w in want:
            assert w in out[pos:], (case, w, out)
            pos = out.index(w, pos)
        assert 'NOT restored' not in out or case == 'busy', (case, out)
        assert ('other receiver' in out) == (case in ('norx', 'crossed')), (case, out)
        assert ('done' in out) == ('done' in want or case == 'busy'), (case, out)
        assert all(len(x) < 200 for x in out.split('\n')), (case, out)
        if level:
            fr = [int(x) for x in re.findall(r'start \d, (\d+) frames in 6\d\d ms.* = streaming', out)]
            assert len(fr) == (CASES2 if level == ['2'] else CASES3)[case][2] and all(15 <= x <= 19 for x in fr), (case, out)
print('camera: ok')
