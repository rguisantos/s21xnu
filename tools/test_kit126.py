#!/usr/bin/env python3
"""Kit 126 host tests: the thermal steps and the Bluetooth start after the patch download of patch 0253, compiled from the
patch's own text with stand-ins for the kernel and the controller. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')
PATCH = open(os.path.join(ROOT, 'xnu/patches/0253-s21-p3s-hot-step-bt-after-patch.patch')).read()


def new_side(path):
    """The lines of one file as the patch leaves them, hunk after hunk."""
    part = re.search(r'^\+\+\+ b/%s\n(.*?)(?=^diff --git|\Z)' % re.escape(path), PATCH, re.S | re.M)[1]
    return ''.join(l[1:] for l in part.splitlines(True) if l[0] in ' +')


def cut(text, start):
    i = text.index(start)
    return text[i:text.index('\n}\n', i) + 3]


tmu = new_side('bsd/dev/sweet_tmu.c')
bt = new_side('bsd/dev/s21_bt.c')
steps = re.search(r'static int tm_nstep = 5;\nstatic int tm_up\[5\][^\n]*\n', tmu)[0] + cut(tmu, 'static int\ntm_step(')

C = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
''' + steps + r'''
#define BT_SLOW 115200U
#define BT_RING_SIZE 64
enum { UMCON, UFSTAT, UMSTAT, UERSTAT };
static uint8_t bt_ring[BT_RING_SIZE];
static uint32_t bt_ring_head, bt_ring_tail, bt_speed, umcon, waited, toggles, resets, said;
static int bt_gpp14, wake = 1;
static uint32_t need_baud, need_wait, need_cts_off, need_toggle;       /* when the made-up controller answers */
static void bt_msleep(uint32_t ms) { waited += ms; }
static void bt_gpio_out(int bank, int pin, int v) { (void)bank; (void)pin; if (v && !wake) toggles++; wake = v; }
static uint32_t bt_uart_drain(void) { return 0; }
static uint32_t bt_ring_count(void) { return bt_ring_head - bt_ring_tail; }
static void bt_uart_baud(uint32_t b) { bt_speed = b; }
static void bt_uart_reset_fifos(void) { }
static void bt_wr(int r, uint32_t v) { if (r == UMCON) umcon = v; }
static uint32_t bt_rd(int r) { (void)r; return 0; }
__attribute__((format(printf, 1, 2))) static void bt_log(const char *f, ...) {
	char b[256]; va_list ap; va_start(ap, f); assert(vsnprintf(b, sizeof(b), f, ap) < 230); va_end(ap); said++; }
static int bt_hci_cmd(uint16_t op, const uint8_t *p, uint8_t n, uint8_t *r, uint32_t m, uint32_t ms) {
	(void)p; (void)n; (void)r; (void)m;
	assert(op == 0x0c03 && wake);
	resets++;
	if (bt_speed == need_baud && waited >= need_wait && (!need_cts_off || !umcon) && toggles >= need_toggle) {
		for (int i = 0; i < 7; i++) bt_ring[bt_ring_head++] = (uint8_t)i;
		return 0;
	}
	waited += ms;
	return -1;
}
''' + cut(bt, 'static int\nbt_wait_patched(') + r'''
static int go(uint32_t baud, uint32_t wait, uint32_t cts_off, uint32_t toggle) {
	need_baud = baud; need_wait = wait; need_cts_off = cts_off; need_toggle = toggle;
	waited = toggles = resets = said = 0;
	int st = bt_wait_patched();
	assert(said == resets);
	return st == 0 ? (int)resets : -1;
}
int main(void) {
	int s = 0;
	/* up through every step, 95 C is step 5; down 4 C below the step's own threshold */
	int t[] = { 60, 78, 82, 86, 89, 90, 94, 95, 99, 104, 92, 91, 90, 87, 86, 85, 60 };
	int w[] = {  0,  1,  2,  3,  3,  4,  4,  5,  5,   5,  5,  5,  4,  4,  4,  3,  0 };
	for (unsigned i = 0; i < sizeof(t) / sizeof(t[0]); i++) { s = tm_step(s, t[i]); assert(s == w[i]); }
	assert(tm_step(0, 97) == 5 && tm_step(3, -1) == 3);
	tm_nstep = 4; tm_up[3] = 92;                    /* s21hot=0 */
	assert(tm_step(0, 91) == 3 && tm_step(0, 104) == 4);

	assert(go(115200, 0, 0, 0) == 1);
	assert(go(115200, 0, 1, 0) == 2);
	assert(go(115200, 2500, 0, 0) == 3);
	assert(go(115200, 0, 0, 1) == 4);
	assert(go(3000000, 0, 0, 0) == 5);
	assert(go(115200, 7000, 0, 0) == 6);
	assert(go(9600, 0, 0, 0) == -1 && resets == 6);
	puts("kit 126: ok");
	return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    src, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
    open(src, 'w').write(C)
    subprocess.run([CC, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-variable', '-O1', '-o', exe, src], check=True)
    subprocess.run([exe], check=True)

mali = new_side('bsd/dev/sweet_mali.c')
assert mali.count('533000, 0 },') == 2 and 'sweet_tstep_cpu >= 5 && d->cool' in mali
