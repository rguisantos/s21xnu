#!/usr/bin/env python3
"""Camera host tests: patch 0270 (identity, and the stream with the tables of 0272) against a made-up S2MPB02 and two made-up
S5K3J1 sensors that answer only with their rails, clock and reset right. Compiles the kernel's own source. Needs a C compiler."""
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
typedef uintptr_t vm_offset_t;
static uint32_t cmgp[0x400], per1[0x400], top[0x1000];
static vm_offset_t cm_cmgp = (vm_offset_t)cmgp, cm_peric1 = (vm_offset_t)per1, cm_top = (vm_offset_t)top;
static char logs[8000];
static void cm_log(const char *f, ...) { va_list a; size_t n = strlen(logs); va_start(a, f);
	vsnprintf(logs + n, sizeof(logs) - n, f, a); va_end(a); strcat(logs, "\n"); }
void delay(int us);
static void cm_wait(unsigned ms) { delay((int)ms * 1000); }
static uint64_t now_us;
static uint64_t cm_ms(void) { return now_us / 1000; }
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
static struct cm_reg said[2][2000];
static int nsaid[2], pg[2], nostream, partner, nostop, runs[2], left_on;
static uint32_t nack = 0x10000;
static uint64_t since[2];
static void sensor_wrote(int i, uint32_t reg, const uint8_t *v, int n)
{
	uint32_t d = n == 2 ? (uint32_t)v[0] << 8 | v[1] : v[0];
	uint8_t *p = page[i][pg[i]];
	int was = page[i][1][0x100] & 1;
	assert(cm_level == 2 && (n == 1 || n == 2) && nsaid[i] < 2000);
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
static int stuck = -1, dead = -1, drop_reg = -1, order_ok = 1, ons[2];
#define PIN(b, o, p) (((b)[(o) / 4] >> ((p) * 4)) & 0xF)
#define OUT1(b, o, p) (PIN(b, o, p) == 1 && (((b)[(o) / 4 + 1] >> (p)) & 1))
static int powered(int i)               /* every rail right */
{
	return (pm[0x0D] & 0xC0) && pm[0x0E] == 0x90 && pm[0x23] == 0xB0 && pm[0x21 + i] == 0xA4 && OUT1(per1, 0x40, i ? 0 : 2);
}
static int alive(int i)
{
	uint32_t n = i ? 2 : 0;
	return powered(i) && OUT1(cmgp, i ? 0x280 : 0x260, 0) && PIN(per1, 0xE0, n) == 2 && !(top[0x1018 / 4 + n] & 1) &&
	    !(top[0x1814 / 4 + n] & 31) && (top[0x201C / 4 + n] >> 20 & 3) == 3 && (top[0x300C / 4 - 2 + n] & 3) == 2;
}
static uint8_t rd(int k, uint32_t a) { 
	return k == 0 ? pm[a & 255] : a == 5 && cm_level == 2 ? count(k - 1) : a < 8 ? sens[k - 1][a] : page[k - 1][1][a & 0xFFFF]; }
static uint8_t msg[3][4];
static int nmsg[3];
static void flush(int k)                /* the end of a message */
{
	if (k && nmsg[k]) { sensor_wrote(k - 1, D[k].ptr - (uint32_t)nmsg[k], msg[k], nmsg[k]); }
	nmsg[k] = 0;
}
void delay(int us)
{
	now_us += (uint64_t)us;
	for (int i = 0; i < 2; i++) {
		if (OUT1(cmgp, i ? 0x280 : 0x260, 0) && !powered(i)) { order_ok = 0; }  /* reset let go without power */
		if (alive(i)) { ons[i] = 1; }
	}
	assert(!(powered(0) && powered(1)));
	for (int k = 0; k < 3; k++) {
		struct dev *v = &D[k];
		uint32_t *con = &cmgp[v->bank / 4], *dat = con + 1;
		int up = k == 0 || (pm[0x23] & 0x80), on = k == 0 || (alive(k - 1) && dead != k - 1);
		int c = (con[0] & 0xF) != 1 && up && stuck != k, m = ((con[0] >> 4) & 0xF) != 1 && up, d = m && !v->drive0;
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
					else if (k) { assert(cm_level == 2 && nmsg[k] < 2); msg[k][nmsg[k]++] = v->sh; v->ptr++; }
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
	for (int i = 0; i < 256; i++) { pm[i] = (uint8_t)(i * 7); }
	pm[0x0D] = 0x08; pm[0x0E] = 0x90; pm[0x0F] = 0xC8; pm[0x21] = 0x18; pm[0x22] = 0x20; pm[0x23] = 0x30;
	for (int i = 0; i < 8; i++) { top[0x1018 / 4 + i] = 1; top[0x1814 / 4 + i] = 3; top[0x201C / 4 + i] = 1U << 28; top[0x3004 / 4 + i] = 4; }
	cmgp[0] = 0x22; cmgp[0xC0 / 4 + 2] = 0x11; cmgp[0xE0 / 4 + 2] = 0x11; cmgp[0xE0 / 4] = 0x33;
	per1[0x40 / 4] = 0x1000; per1[0x44 / 4] = 0x8; per1[0xE0 / 4] = 0x111111; per1[0xE8 / 4] = 0x111111;
	if (!strcmp(t, "buckv")) { pm[0x0E] = 0x80; }
	if (!strcmp(t, "ldobusy")) { pm[0x23] = 0x98; }
	if (!strcmp(t, "ldoon")) { pm[0x23] = 0xB0; pm[0x0D] = 0xC8; }
	if (!strcmp(t, "bboff")) { pm[0x0F] = 0x08; }
	if (!strcmp(t, "pmstuck")) { stuck = 0; }
	if (!strcmp(t, "stuck")) { stuck = 1; }
	if (!strcmp(t, "dead")) { dead = 0; }
	if (!strcmp(t, "other")) { sens[1][1] = 0xB1; }
	if (!strcmp(t, "drop")) { drop_reg = 0x21; }
	if (!strcmp(t, "pins")) { cmgp[0x260 / 4] = 2; }
	if (!strcmp(t, "pmpins")) { cmgp[0] = 0x21; }
	cm_level = argc > 2 ? 2 : 1;
	if (!strcmp(t, "nostream")) { nostream = 1; }
	if (!strcmp(t, "partner")) { partner = 1; }
	if (!strcmp(t, "nostop")) { nostop = 1; }
	if (!strcmp(t, "nack")) { nack = 0x0A7A; }
	if (!strcmp(t, "nackon")) { nack = 0x0100; }
	delay(1);
	uint8_t p0[256]; uint32_t c0[0x400], q0[0x400], t0[0x1000];
	memcpy(p0, pm, 256); memcpy(c0, cmgp, sizeof c0); memcpy(q0, per1, sizeof q0); memcpy(t0, top, sizeof t0);
	cm_run();
	delay(1);
	same = !memcmp(p0, pm, 256) && !memcmp(t0, top, sizeof t0);
	for (int i = 0; i < 0x400; i++) {       /* pins: function and pull always, level only where it is driven */
		int data = i % 8 == 1;
		if (!data && (c0[i] != cmgp[i] || q0[i] != per1[i])) { same = 0; }
	}
	if ((per1[0x44 / 4] & 8) != 8) { same = 0; }
	if (cm_level == 1) { assert(!nsaid[0] && !nsaid[1]); }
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
OK = ('tele 3x: model 30a1 rev a2 = S5K3J1', 'tele 10x: model 30a1 rev a2 = S5K3J1', 'done')
CASES = {
    'good': ('11', OK),
    'ldoon': ('11', OK),                                                    # already on and right: used, left on
    'dead': ('11', ('tele 3x: no answer', OK[1], 'done')),
    'stuck': ('01', ('tele 3x: its I2C is not idle', OK[1], 'done')),
    'other': ('11', (OK[0], 'tele 10x: model 30b1 rev a2, NOT a 3J1', 'done')),
    'buckv': ('00', ('BUCK2 voltage is 80, not 90', 'done')),
    'ldobusy': ('00', ('rail 23 is on at 18, not 30', 'done')),
    'drop': ('01', ('rail 21 did not turn on', OK[1], 'done')),
    'pins': ('01', ('tele 3x: pins in other use', OK[1], 'done')),
    'bboff': ('00', ('the camera supply (BB 08) is off',)),
    'pmstuck': ('00', ('camera PMIC bus in use or not idle',)),
    'pmpins': ('00', ('camera PMIC bus in use or not idle',)),
}
S = '1824x1368, 1431 lines a frame'
# s21cam=2: name -> (which sensors came alive, what the log says, how many 'start 0' lines count 17 to 19 frames in 0.6 s)
CASES2 = {
    'good': ('11', (OK[0], 'tele 3x: tables in, ' + S, 'start 0, ', ' = streaming', 'tele 3x: stream off (counter ff)', OK[1],
                    'tele 10x: tables in, ' + S, ' = streaming', 'tele 10x: stream off (counter ff)', 'done'), 2),
    'other': ('11', (OK[0], ' = streaming', 'NOT a 3J1', 'done'), 1),
    'dead': ('11', ('tele 3x: no answer', OK[1], ' = streaming', 'done'), 1),
    'partner': ('11', ('start 0, 0 frames', 'NOT streaming', 'start 1, ', ' = streaming', OK[1], 'done'), 2),
    'nostream': ('11', ('start 0, 0 frames', 'start 1, 0 frames', OK[1], 'start 0, 0 frames', 'start 1, 0 frames', 'done'), 0),
    'nostop': ('11', (' = streaming', 'stream off not seen', OK[1], 'done'), 2),
    'nack': ('11', ('tele 3x: global table stopped at', '(0a7a)', OK[1], 'global table stopped at', 'done'), 0),
    'nackon': ('11', ('stream on was refused', 'stream off refused', OK[1], 'done'), 0),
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
                                   [(c, o, w, ['2']) for c, (o, w, _) in CASES2.items()]):
        p = subprocess.run([exe, case] + level, capture_output=True, text=True, timeout=60)
        out = p.stdout
        assert p.returncode == 0, (case, p.stderr)
        assert out.split('\n')[0] == '1 1 ' + ons, (case, out)         # all put back, power before reset, which one woke
        pos = 0
        for w in want:
            assert w in out[pos:], (case, w, out)
            pos = out.index(w, pos)
        assert 'NOT restored' not in out, (case, out)
        assert ('done' in out) == ('done' in want), (case, out)
        assert all(len(x) < 200 for x in out.split('\n')), (case, out)
        if level:
            fr = [int(x) for x in re.findall(r'start \d, (\d+) frames in 6\d\d ms.* = streaming', out)]
            assert len(fr) == CASES2[case][2] and all(15 <= x <= 19 for x in fr), (case, out)
print('camera: ok')
