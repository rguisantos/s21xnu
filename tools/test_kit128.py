#!/usr/bin/env python3
"""Kit 128 host tests: what patch 0255 changes in the traffic between bluetoothd and the controller, compiled from the
patch's own text. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH = open(os.path.join(ROOT, 'xnu/patches/0255-s21-p3s-bt-legacy-le.patch')).read()
part = re.search(r'^\+\+\+ b/bsd/dev/s21_bt.c\n(.*)', PATCH, re.S | re.M)[1]
bt = ''.join(l[1:] for l in part.splitlines(True) if l[0] in ' +')


def cut(start):
    i = bt.index(start)
    return bt[i:bt.index('\n}\n', i) + 3]


C = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
static uint32_t bt_le = 1; static bool bt_le_random_set; static int nout;
__attribute__((format(printf, 1, 2))) static void bt_log(const char *f, ...) {
	char b[256]; va_list ap; va_start(ap, f); assert(vsnprintf(b, sizeof(b), f, ap) < 160); va_end(ap); nout++; }
''' + cut('static uint8_t\nbt_le_features(') + cut('static void\nbt_le_own_address(') + r'''
int main(void) {
	assert(bt_le_features(0x2003, 5, 0xf9) == 0xc9 && nout == 1);
	assert(bt_le_features(0x2003, 5, 0xc9) == 0xc9 && bt_le_features(0x2003, 4, 0xff) == 0xff);
	assert(bt_le_features(0x1003, 5, 0xff) == 0xff && nout == 1);
	bt_le = 0; assert(bt_le_features(0x2003, 5, 0xf9) == 0xf9); bt_le = 1;

	uint8_t scan[7] = { 0, 0xe0, 1, 0x30, 0, 1, 1 };
	bt_le_own_address(0x200b, scan, 7); assert(scan[5] == 0 && scan[6] == 1 && scan[1] == 0xe0);
	uint8_t conn[25]; for (int i = 0; i < 25; i++) conn[i] = 3;
	bt_le_own_address(0x200d, conn, 25);
	for (int i = 0; i < 25; i++) assert(conn[i] == (i == 12 ? 2 : 3));
	uint8_t adv[15] = { 0 }; adv[5] = 1; bt_le_own_address(0x2006, adv, 15); assert(adv[5] == 0);
	uint8_t en[2] = { 1, 1 }; bt_le_own_address(0x200c, en, 2); assert(en[0] == 1 && en[1] == 1);
	scan[5] = 1; bt_le_own_address(0x200b, scan, 5); assert(scan[5] == 1);       /* cut short: left alone */
	bt_le_own_address(0x2005, adv, 6); bt_le_own_address(0x200b, scan, 7); assert(scan[5] == 1);
	bt_le_own_address(0x0c03, adv, 0); bt_le_own_address(0x200b, scan, 7); assert(scan[5] == 0);
	bt_le = 0; scan[5] = 1; bt_le_own_address(0x200b, scan, 7); assert(scan[5] == 1);
	return 0; }
'''
with tempfile.TemporaryDirectory() as d:
    src, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
    open(src, 'w').write(C)
    subprocess.run([os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', '-o', exe, src], check=True)
    subprocess.run([exe], check=True)
assert '*cp = c = bt_le_features(' in bt and 'bt_le_own_address(op, h + 4,' in bt
print('kit 128: ok')
