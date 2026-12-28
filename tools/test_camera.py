#!/usr/bin/env python3
"""Camera host tests: the identity probe of patch 0270 against a made-up S2MPB02 and two made-up S5K3J1 sensors that answer
only with their rails, clock and reset right. Compiles the kernel's own source. Needs a C compiler."""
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
#include "cam.c"

/* one I2C device on a CMGP bank */
struct dev { uint32_t bank; uint8_t addr; int regw; int scl, sda, drive0, bit, state, got; uint8_t sh; uint32_t ptr; };
enum { IDLE, ADDR, WRITE, READ };
static struct dev D[3] = { { 0x00, 0x59, 1, 1, 1, 0, 0, 0, 0, 0, 0 }, { 0xC0, 0x2D, 2, 1, 1, 0, 0, 0, 0, 0, 0 },
	{ 0xE0, 0x2D, 2, 1, 1, 0, 0, 0, 0, 0, 0 } };
static uint8_t pm[256], sens[2][8] = { { 0x30, 0xA1, 0xA2 }, { 0x30, 0xA1, 0xA2 } };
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
static uint8_t rd(int k, uint32_t a) { return k == 0 ? pm[a & 255] : a < 8 ? sens[k - 1][a] : 0; }
void delay(int us)
{
	(void)us;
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
		if (!on) { v->state = IDLE; v->drive0 = 0; }
		else if (c && v->scl && d != v->sda) { v->state = d ? IDLE : ADDR; v->bit = 0; v->drive0 = 0; v->sh = 0; }
		else if (c && !v->scl) {
			if (v->state != IDLE && v->bit < 8 && v->state != READ) { v->sh = (uint8_t)(v->sh << 1 | d); }
			if (v->state == READ && v->bit == 8 && d) { v->state = IDLE; }
			if (v->state != IDLE) { v->bit++; }
		} else if (!c && v->scl && v->state != IDLE) {
			if (v->bit == 8 && v->state != READ) {
				v->drive0 = v->state == ADDR ? (v->sh >> 1) == v->addr : 1;
				if (!v->drive0) { v->state = IDLE; }
			} else if (v->bit == 9 || (v->bit == 0 && v->state == READ)) {
				int was = v->state;
				v->drive0 = 0; v->bit = 0;
				if (was == ADDR) { v->state = v->sh & 1 ? READ : WRITE; v->got = 0; }
				else if (was == WRITE) {
					if (v->got < v->regw) { v->ptr = v->got ? v->ptr << 8 | v->sh : v->sh; v->got++; }
					else { assert(k == 0); if ((int)v->ptr != drop_reg) { pm[v->ptr & 255] = v->sh; } v->ptr++; }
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
with tempfile.TemporaryDirectory() as d:
    for name, body in (('cam.c', part), ('t.c', C)):
        with open(os.path.join(d, name), 'w') as f:
            f.write(body)
    exe = os.path.join(d, 't')
    p = subprocess.run([CC, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                        '-I', d, os.path.join(d, 't.c'), '-o', exe], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    for case, (ons, want) in CASES.items():
        p = subprocess.run([exe, case], capture_output=True, text=True, timeout=60)
        out = p.stdout
        assert p.returncode == 0, (case, p.stderr)
        assert out.split('\n')[0] == '1 1 ' + ons, (case, out)         # all put back, power before reset, which one woke
        pos = 0
        for w in want:
            assert w in out[pos:], (case, w, out)
            pos = out.index(w, pos)
        assert 'NOT restored' not in out, (case, out)
        assert ('done' in out) == ('done' in want), (case, out)
print('camera: ok')
