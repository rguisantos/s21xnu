#!/usr/bin/env python3
"""Writes xnu/patches/0272-s21-camera-3j1-tables.sh from Samsung's is-cis-3j1-setB.h (GPL-2.0).

Usage: import_3j1.py path/to/is-cis-3j1-setB.h
The file is in Exy2100-LOS/android_kernel_samsung_p3s, commit 1c0a146d413e72d25404993f698e1b0160a31963, under
drivers/media/platform/exynos/camera/sensor/module_framework/cis/. Nothing but the three tables is copied."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'xnu/patches/0272-s21-camera-3j1-tables.sh')
TABLES = (('sensor_3j1_setfile_B_Global', 'cm_3j1_global'),
          ('sensor_3j1_setfile_B_1824x1368_30fps', 'cm_3j1_1824x1368'),
          ('sensor_3j1_dual_single_settings', 'cm_3j1_single'))

HEAD = r'''#!/bin/bash
# S5K3J1 register tables for sweet_camera.c. Written by tools/camera/import_3j1.py: do not edit by hand.
# The tables are Samsung's, GPL-2.0 (LICENSES/GPL-2.0.txt); LICENSES/README.md says where they come from.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -d bsd/dev ]] || exit 1

cat > bsd/dev/sweet_camera_3j1.h <<'EOF_SWEET_SRC'
/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Samsung Exynos SoC series Sensor driver
 *
 * Copyright (c) 2016 Samsung Electronics Co., Ltd
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License version 2 as
 * published by the Free Software Foundation.
 *
 * S5K3J1S_EVT0_Ver_0.44MF_201111_forVendor: three tables of is-cis-3j1-setB.h from Samsung's kernel for the SM-G998B
 * (mirror Exy2100-LOS/android_kernel_samsung_p3s, commit 1c0a146d413e72d25404993f698e1b0160a31963).
 * Changed for the S21 iOS port (2026-12-28): other names, and each entry packed as address, data, bytes.
 * bytes 0 = wait that many microseconds.
 */
#ifndef SWEET_CAMERA_3J1_H
#define SWEET_CAMERA_3J1_H
struct cm_reg { uint16_t addr, data; uint8_t bytes; };
'''


def table(text, name):
    body = re.search(r'const u32 %s\[\] = \{(.*?)\};' % name, text, re.S)[1]
    body = re.sub(r'/\*.*?\*/|//[^\n]*', '', body, flags=re.S)
    f = [x.strip() for x in body.split(',') if x.strip()]
    assert len(f) % 3 == 0, name
    out = []
    for a, d, n in zip(f[::3], f[1::3], f[2::3]):
        d, n = int(d, 0), int(n, 0)
        if a == 'I2C_MODE_DELAY':
            a, n = '0', 0
        a = int(a, 0)               # a burst tag would stop here: setB has none
        assert a < 0x10000 and d < (0x100 if n == 1 else 0x10000) and n in (0, 1, 2), (name, a, d, n)
        out.append((a, d, n))
    return out


def main():
    text = open(sys.argv[1]).read()
    s = HEAD
    for src, dst in TABLES:
        t = table(text, src)
        s += '\n/* %s, %d entries */\nstatic const struct cm_reg %s[] = {\n' % (src, len(t), dst)
        for i in range(0, len(t), 5):
            s += '\t' + ' '.join('{ 0x%04X, 0x%04X, %d },' % e for e in t[i:i + 5]) + '\n'
        s += '};\n'
        print(src, len(t))
    s += '#endif /* SWEET_CAMERA_3J1_H */\nEOF_SWEET_SRC\n'
    with open(OUT, 'w') as f:
        f.write(s)


main()
