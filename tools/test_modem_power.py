#!/usr/bin/env python3
"""Modem stage 2 host tests: the power sequence of patch 0282 against a made-up PMU, secure monitor and power firmware.
Compiles the kernel's own source, makes every step fail in turn and checks the order of all writes. Needs a C compiler."""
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
static char logs[16000], ops[4000];
static uint32_t vgpio, conf, status, out, in, sys, ctrl, rev;
static int apm_dead, vg_ok, st_ok, in_ok, off_ok, smc_bad, drop_ctrl, drop_sys, drop_out, apm_off, apm_calls;
static uint64_t us, vg_at, st_at, waited;
static void op(const char *f, ...) { va_list a; size_t n = strlen(ops); va_start(a, f); vsnprintf(ops + n, sizeof(ops) - n, f, a); va_end(a); }
static void pw_log(const char *f, ...) { va_list a; size_t n = strlen(logs); char b[190]; va_start(a, f);
	int l = vsnprintf(b, sizeof(b), f, a); va_end(a); assert(l < (int)sizeof(b) && !strncmp(b, "cp: S21CP2 ", 11));
	snprintf(logs + n, sizeof(logs) - n, "%s\n", b); }
static void delay(int u) { us += (uint64_t)u; waited += (uint64_t)u; }
static void pw_sleep(unsigned ms) { assert(ms <= 100); us += ms * 1000; op("sleep "); }
static uint32_t pw_chip_rev(void) { return rev; }
static uint32_t pw_rd(uint32_t o)
{
	if ((sys & 1u << 9) && vg_ok && us >= vg_at) { vgpio |= 1u << 29; }
	if ((conf & 1) && st_ok && us >= st_at) { status |= 1; if (in_ok) { in |= 1u << 4; } }
	if (!(conf & 1) && off_ok && us >= st_at) { status &= ~1u; in &= ~(1u << 4); }
	switch (o) {
	case PW_VGPIO: return vgpio; case PW_CONF: return conf; case PW_STATUS: return status;
	case PW_OUT: return out; case PW_IN: return in; case PW_SYSOUT: return sys;
	}
	assert(0);
}
static void pw_wr(uint32_t o, uint32_t v)
{
	uint32_t old = pw_rd(o), d = old ^ v;
	assert(strstr(logs, "write"));
	switch (o) {
	case PW_OUT: assert(!(d & ~(1u << 16 | 1u << 22))); op(d & 1u << 22 ? "out22 " : "out16 ");
		assert(!(v & 1u << 16)); out = drop_out ? v & ~(1u << 22) : v; break;
	case PW_SYSOUT: assert(!(d & ~(1u << 9)) && (v & 1u << 9)); op("sys9 "); if (!drop_sys) { sys = v; } if (d) { vg_at = us + 1500; } break;
	case PW_CONF: assert(!(d & ~1u)); op(v & 1 ? "conf1 " : "conf0 ");
		if (v & 1) {            /* the order that hangs the power firmware */
			assert((ctrl & 8) && (sys & 1u << 9) && (vgpio & 1u << 29) && (out & 1u << 22) && us >= vg_at + 280);
		}
		conf = v; st_at = us + 900; break;
	default: assert(0);
	}
}
static uint64_t pw_smc(uint64_t c, uint64_t v, uint64_t r)
{
	assert(r == 0);
	if (c == 3) { assert(v < 2); if (smc_bad == 1 + (int)v) { return 0xFFFFFFFFull; } return (uint64_t)(v ? ctrl >> 16 : ctrl & 0xFFFF) << 16; }
	assert(c == 4 && v == (ctrl | 8)); op("ctrl3 ");
	if (smc_bad == 3) { return 5; }
	if (!drop_ctrl) { ctrl = (uint32_t)v; }
	return 0;
}
static int s21_pmic_rd(unsigned sp, unsigned t, unsigned r, uint8_t *v)
{ assert(sp == 0 && t == 0 && r == 0x0D); apm_calls++; *v = 0x13; return apm_dead || (apm_off && apm_calls >= apm_off) ? -4 : 0; }
#include "power.c"

/* the phone as log 135 found it */
static void fresh(void)
{
	logs[0] = ops[0] = 0; rev = 0x00111b09; conf = status = 0; out = 0x00800003; in = 0xc; sys = 0x80400000; vgpio = 0xcde10000;
	ctrl = 0xA5B40010; vg_ok = st_ok = in_ok = off_ok = 1; us = vg_at = st_at = waited = 0;
	apm_dead = smc_bad = drop_ctrl = drop_sys = drop_out = apm_off = apm_calls = 0;
}
static int has(const char *s) { return strstr(logs, s) != NULL; }
#define END(o) do { if (strcmp(ops, o)) { printf("%s\n%s", ops, logs); assert(0); } } while (0)
#define ON "out16 ctrl3 sys9 out22 conf1 "
#define OFF "out16 conf0 "

int main(void)
{
	fresh(); pw_run(); END(ON "sleep " OFF);
	assert(has("done: power on ok, power off ok, power firmware ok") && apm_calls == 3 && !(conf & 1) && !(status & 1));
	assert(ctrl == 0xA5B40018 && out == 0x00C00003 && sys == 0x80400200);
	/* a second run on what the first one leaves behind */
	logs[0] = ops[0] = 0; apm_calls = 0; pw_run(); assert(has("done: power on ok, power off ok, power firmware ok"));

	/* refusals: nothing written */
	for (uint32_t r = 0; r < 16; r++) { if (r != 1) { fresh(); rev = r << 20 | 0x11b09; pw_run(); END(""); assert(has("not EVT1") && !apm_calls); } }
	fresh(); status = 1; off_ok = 0; pw_run(); END(""); assert(has("already on"));
	fresh(); conf = 1; pw_run(); END(""); assert(has("already on"));
	fresh(); apm_dead = 1; pw_run(); END(""); assert(has("stop: no power firmware"));

	/* a step fails: no power request afterwards */
	for (int k = 1; k <= 3; k++) { fresh(); smc_bad = k; pw_run(); END(k == 3 ? "out16 ctrl3 " : "out16 "); assert(has("refused") && has("power on FAILED") && sys == 0x80400000); }
	fresh(); drop_ctrl = 1; pw_run(); END("out16 ctrl3 "); assert(has("did not keep bit 3"));
	fresh(); vg_ok = 0; pw_run(); END("out16 ctrl3 sys9 "); assert(has("wait VGPIO cde10000 TIMED OUT") && waited <= 201000);
	fresh(); drop_sys = 1; vgpio |= 1u << 29; pw_run(); END("out16 ctrl3 sys9 out22 "); assert(has("no power request"));
	fresh(); drop_out = 1; pw_run(); END("out16 ctrl3 sys9 out22 "); assert(has("no power request"));

	/* the request fails: it is taken back, once, and every wait ends */
	fresh(); st_ok = 0; pw_run(); END(ON OFF); assert(has("wait CP_STATUS 00000000 TIMED OUT") && has("power on FAILED, power off ok") && !(conf & 1) && waited <= 203000);
	fresh(); in_ok = 0; pw_run(); END(ON OFF); assert(has("wait CP_IN 0000000c TIMED OUT") && !(conf & 1) && !(status & 1));
	fresh(); off_ok = 0; pw_run(); END(ON "sleep " OFF); assert(has("power on ok, power off FAILED") && !(conf & 1) && waited <= 403000);
	/* the power firmware dies on the way: said, and the power still goes off */
	fresh(); apm_off = 2; pw_run(); END(ON "sleep " OFF); assert(has("on: power firmware DOES NOT ANSWER") && has("power off ok, power firmware FAILED"));
	puts("modem stage 2: order, limits, refusals and way back ok");
	return 0;
}
'''


def main():
    sh = open(os.path.join(ROOT, 'xnu/patches/0282-s21-modem-power.sh')).read()
    src = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", sh, re.S)[1]
    patch = open(os.path.join(ROOT, 'xnu/patches/0283-s21-p3s-modem-power-start.patch')).read()
    code = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    body = src[src.index('/* HOST-TEST-BEGIN'):src.index('/* HOST-TEST-END')]
    tested = re.sub(r'/\*.*?\*/', '', body, flags=re.S)

    # one store and one monitor call, both behind the functions the test replaces; no disk, no modem memory, no PMIC write
    assert re.findall(r'[^\n]*volatile[^\n]*', code) == [
        '\treturn *(const volatile uint32_t *)(pw_pmu + off);',
        '\treturn *(const volatile uint32_t *)(pw_chipid + 0x10);',
        '\t*(volatile uint32_t *)(pw_pmu + off) = val;',
        '\t__asm__ volatile ("smc #0"']
    assert 'volatile' not in tested and 'asm' not in tested and 'ml_io' not in tested
    for bad in ('ufs', 'radio', 'pmic_wr', 'ml_io_write', '0x88', '0x89', '0x1402', '0x3910', '0x3914'):
        assert bad not in code, bad
    assert re.findall(r'ml_io_map\((PW_\w+)', code) == ['PW_CHIPID', 'PW_PMU']
    assert '0x82000700ULL' in code and code.count('pw_smc(PW_SMC_WRITE') == 1
    assert 'if (on != 2) {\n\t\treturn;' in code
    assert not re.search(r'^-(?!--)', patch, re.M), 'the patch takes lines away'
    assert [l for l in patch.splitlines() if re.match(r'\+(?!\+\+)', l)][0] == '+\textern void s21_modem_power_start(void);'

    defs = '\n'.join(re.findall(r'^#define PW_\w+ .*$', src, re.M))
    with tempfile.TemporaryDirectory() as d:
        for n, t in (('defs.h', defs), ('power.c', body), ('t.c', '#include "defs.h"\n' + C)):
            open(os.path.join(d, n), 'w').write(t + '\n')
        exe = os.path.join(d, 't')
        subprocess.run([CC, '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-o', exe, os.path.join(d, 't.c')], check=True)
        subprocess.run([exe], check=True)


main()
