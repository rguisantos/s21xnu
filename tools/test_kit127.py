#!/usr/bin/env python3
"""Kit 127 host tests: the environment bluetoothd gets, the command trace and the short reset of patch 0254, compiled from
the patch's own text with stand-ins for the kernel and the controller. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH = open(os.path.join(ROOT, 'xnu/patches/0254-s21-p3s-bt-transport-name.patch')).read()


def new_side(path):
    part = re.search(r'^\+\+\+ b/%s\n(.*?)(?=^diff --git|\Z)' % re.escape(path), PATCH, re.S | re.M)[1]
    return ''.join(l[1:] for l in part.splitlines(True) if l[0] in ' +')


def cut(text, start, end='\n}\n'):
    i = text.index(start)
    return text[i:text.index(end, i) + len(end)]


env, bt = new_side('bsd/dev/s21_eagl.c'), new_side('bsd/dev/s21_bt.c')
say = cut(bt, 'static struct {\n\tuint16_t op[10];', '} bt_say;\n')
C = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#undef bzero
#define bzero(p, n) memset(p, 0, n)
static char out[64][256]; static int nout;
static void sweet_mali_log_str(const char *s) { snprintf(out[nout++ % 64], 256, "%s", s); }
__attribute__((format(printf, 1, 2))) static void bt_log(const char *f, ...) {
	char b[256]; va_list ap; va_start(ap, f); assert(vsnprintf(b, sizeof(b), f, ap) < 160); va_end(ap); sweet_mali_log_str(b); }
static int arg_sweetbt = 2, arg_env = -1;
static int PE_parse_boot_argn(const char *n, void *v, int size) {
	int a = strcmp(n, "sweetbt") == 0 ? arg_sweetbt : strcmp(n, "bt_env") == 0 ? arg_env : -1;
	assert(size == 4); if (a < 0) return 0; *(int *)v = a; return 1; }
static uint64_t mach_absolute_time(void) { return 7; }
static uint8_t bt_address[6] = { 2, 0x43, 0x89, 0x99, 0x8b, 1 };
static uint32_t bt_ring_head = 9, bt_ring_tail = 3;
static uint32_t bt_uart_drain(void) { return 0; }
static int resets, answer_at; static uint16_t sent[8]; static int nsent; static uint8_t addr[6];
static int bt_hci_cmd(uint16_t op, const uint8_t *p, uint8_t n, uint8_t *r, uint32_t m, uint32_t ms) {
	(void)r; (void)m; (void)ms; sent[nsent++ % 8] = op;
	if (op == 0x0c03) { assert(bt_ring_tail == bt_ring_head); return ++resets == answer_at ? 0 : -1; }
	if (op == 0xfc01) { assert(n == 6); memcpy(addr, p, 6); } else assert(op == 0xfc27 && n == 12);
	return 0; }
''' + cut(env, 'static int\ns21_bt_env(') + say + cut(bt, 'static void\nbt_say_flush(') + cut(bt, 'static void\nbt_say_cmd(') \
  + cut(bt, 'static void\nbt_say_answer(') + cut(bt, 'static void\nbt_chip_setup(') + cut(bt, 'static bool\nbt_quick_reset(') + r'''
int main(void) {
	const char *e[4] = { 0 };
	assert(s21_bt_env("/usr/sbin/bluetoothd", 5, e) == 1);
	assert(strcmp(e[0], "BT_HCI_TRANSPORT=H4:POSIX:com.apple.uart.bluetooth") == 0 && nout == 1);
	assert(s21_bt_env("/usr/sbin/BlueTool", 5, e) == 0 && s21_bt_env("/usr/libexec/backboardd", 5, e) == 0);
	arg_env = 0; assert(s21_bt_env("/usr/sbin/bluetoothd", 5, e) == 0); arg_env = -1;
	arg_sweetbt = 0; assert(s21_bt_env("/usr/sbin/bluetoothd", 5, e) == 0);

	nout = 0;
	for (int i = 0; i < 10; i++) bt_say_cmd((uint16_t)(0x1001 + i));
	assert(nout == 1 && strstr(out[0], "to #10: 1001 1002") && strstr(out[0], "100a"));
	bt_say_cmd(0xfc18); bt_say_flush(); bt_say_flush();
	assert(nout == 2 && strstr(out[1], "to #11: fc18"));
	bt_say_answer(0xfc18, 0, "cc"); bt_say_answer(0, 1, "cc"); assert(nout == 2);
	bt_say_answer(0xfce2, 1, "cc"); assert(nout == 3 && strstr(out[2], "fce2 status 0x1"));
	for (int i = 0; i < 1000; i++) { bt_say_cmd(1); bt_say_answer(1, 1, "cc"); }
	assert(bt_say.total == 300 && bt_say.bad == 40);

	answer_at = 2; assert(bt_quick_reset() && resets == 2 && nsent == 4 && sent[2] == 0xfc27 && sent[3] == 0xfc01);
	assert(addr[0] == 1 && addr[5] == 2);
	resets = 0; nsent = 0; answer_at = 99; assert(!bt_quick_reset() && nsent == 2);
	return 0; }
'''
with tempfile.TemporaryDirectory() as d:
    src, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
    open(src, 'w').write(C)
    subprocess.run([os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', '-o', exe, src], check=True)
    subprocess.run([exe], check=True)
new = PATCH[PATCH.index('diff --git'):]
assert 'bt_quick_reset() || bt_bringup()' in new and new.count('+\tbt_say_answer(op, status, how);') == 1
print('kit 127: ok')
