#!/usr/bin/env python3
"""Host test of patch 0273: every flip and turn of the scaler stand-in, in every pair of formats, against a slow and plain
model, with guard bytes around the rects. Compiles the patch's own source together with 0145's. Needs a C++ compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CXX = os.environ.get('CXX', 'c++')


def read(name):
    with open(os.path.join(ROOT, 'xnu/patches', name), encoding='utf-8') as f:
        return f.read()


added = '\n'.join(x[1:] for x in read('0273-s21-scaler-turn.patch').split('\n') if x.startswith('+') and not x.startswith('+++'))
turn = added.split('/* SC-TURN-BEGIN', 1)[1].split('*/\n', 1)[1].split('/* SC-TURN-END', 1)[0]
base = read('0145-s21-scaler-standin.sh')
c8 = re.search(r'static inline uint8_t\nsc_c8\(int v\)\n\{.*?\n\}\n', base, re.S)[0]
mat = re.search(r'struct sc_mat \{.*?\};\nstatic void\nsc_matrix\(.*?\n\}\n', base, re.S)[0]
plane = re.search(r'struct sc_plane \{.*?\};\n', base, re.S)[0]

C = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
enum { SC_NONE, SC_BGRA, SC_YUV_V, SC_YUV_F, SC_W30R };
#define SC_ONE_PLANE(k) ((k) == SC_BGRA || (k) == SC_W30R)
#include "scaler.inc"
struct img { uint8_t *b; size_t n; struct sc_plane p[2]; };
/* exact-size allocations, so the sanitizer sees any step outside */
static img make(int kind, uint32_t w, uint32_t h)
{
	img i; memset(&i, 0, sizeof(i));
	uint32_t bpr = SC_ONE_PLANE(kind) ? w * 4 + 12 : w + 6, cw = (w + 1) / 2, ch = (h + 1) / 2, cbpr = cw * 2 + 4;
	size_t a = (size_t)bpr * h, c = SC_ONE_PLANE(kind) ? 0 : (size_t)cbpr * ch;
	i.n = a + c; i.b = (uint8_t *)malloc(i.n);
	for (size_t k = 0; k < i.n; k++) { i.b[k] = (uint8_t)rand(); }
	i.p[0] = { i.b, w, h, bpr };
	if (c) { i.p[1] = { i.b + a, cw, ch, cbpr }; }
	return i;
}
/* the model: turn first, then mirror, then upside down, on whole pictures of source coordinates */
static void model(uint32_t opt, uint32_t sw, uint32_t sh, uint32_t dw, uint32_t dh, uint32_t x, uint32_t y, uint32_t *sx, uint32_t *sy)
{
	if (opt & 1) { y = dh - 1 - y; }
	if (opt & 2) { x = dw - 1 - x; }
	if (opt & 4) {          /* clockwise: the left column of the source, read upwards, is the first row */
		*sx = (uint32_t)((double)y * sw / dh); *sy = (uint32_t)((double)(dw - 1 - x) * sh / dw);
	} else { *sx = (uint32_t)((double)x * sw / dw); *sy = (uint32_t)((double)y * sh / dh); }
}
static int near1(int a, int b, int tol) { return abs(a - b) <= tol; }
static void one(int sk, int dk, uint32_t opt, struct sc_rect sr, uint32_t W, uint32_t H, struct sc_rect dr, uint32_t DW, uint32_t DH, bool exact)
{
	img s = make(sk, W, H), d = make(dk, DW, DH);
	uint8_t *was = (uint8_t *)malloc(d.n); memcpy(was, d.b, d.n);
	struct sc_mat m; sc_matrix(sk, H, &m);
	sc_turn_copy(sk, s.p, sr, dk, d.p, dr, &m, opt);
	for (uint32_t y = 0; y < DH; y++) { for (uint32_t x = 0; x < d.p[0].bpr; x++) {
		uint32_t px = SC_ONE_PLANE(dk) ? x / 4 : x;
		if (px < dr.x || px >= dr.x + dr.w || y < dr.y || y >= dr.y + dr.h) { assert(d.b[y * d.p[0].bpr + x] == was[y * d.p[0].bpr + x]); }
	} }
	if (!SC_ONE_PLANE(dk)) { for (uint32_t y = 0; y < d.p[1].h; y++) { for (uint32_t x = 0; x < d.p[1].bpr; x++) {
		uint32_t cx = x / 2; size_t o = (size_t)(d.p[1].p - d.b) + y * d.p[1].bpr + x;
		if (cx < dr.x / 2 || cx >= (dr.x + dr.w + 1) / 2 || y < dr.y / 2 || y >= (dr.y + dr.h + 1) / 2) { assert(d.b[o] == was[o]); }
	} } }
	if (exact) { for (uint32_t y = 0; y < dr.h; y++) { for (uint32_t x = 0; x < dr.w; x++) {
		uint32_t sx, sy; model(opt, sr.w, sr.h, dr.w, dr.h, x, y, &sx, &sy); sx += sr.x; sy += sr.y;
		uint32_t dx = dr.x + x, dy = dr.y + y;
		if (sk == dk && SC_ONE_PLANE(sk)) {
			assert(!memcmp(d.p[0].p + dy * d.p[0].bpr + dx * 4, s.p[0].p + sy * s.p[0].bpr + sx * 4, 4));
		} else if (!SC_ONE_PLANE(sk) && !SC_ONE_PLANE(dk)) {
			assert(d.p[0].p[dy * d.p[0].bpr + dx] == s.p[0].p[sy * s.p[0].bpr + sx]);
			assert(!memcmp(d.p[1].p + dy / 2 * d.p[1].bpr + dx / 2 * 2, s.p[1].p + sy / 2 * s.p[1].bpr + sx / 2 * 2, 2));
		} else {
			int a[3], b[3];
			sc_turn_get(sk, s.p, &m, sx, sy, a);
			if (SC_ONE_PLANE(dk)) {
				sc_turn_get(dk, d.p, &m, dx, dy, b);
				for (int i = 0; i < 3; i++) { assert(near1(a[i], b[i], dk == SC_W30R ? 1 : 0)); }
				if (dk == SC_BGRA) { assert(d.p[0].p[dy * d.p[0].bpr + dx * 4 + 3] == 255); }
			} else {
				double Y = 0.299 * a[0] + 0.587 * a[1] + 0.114 * a[2];
				if (dk == SC_YUV_V) { Y = 16 + Y * 219 / 255; }
				assert(near1(d.p[0].p[dy * d.p[0].bpr + dx], (int)(Y + 0.5), 2));
			}
		}
	} } }
	free(s.b); free(d.b); free(was);
}
int main()
{
	const int kinds[4] = { SC_BGRA, SC_YUV_V, SC_YUV_F, SC_W30R };
	/* a 3x2 picture by hand: 1 2 3 / 4 5 6 */
	uint32_t in[6] = { 1, 2, 3, 4, 5, 6 }, out[6];
	struct sc_plane sp[2] = { { (uint8_t *)in, 3, 2, 12 }, {} }, dp[2] = { { (uint8_t *)out, 2, 3, 8 }, {} };
	sc_turn_copy(SC_BGRA, sp, { 0, 0, 3, 2 }, SC_BGRA, dp, { 0, 0, 2, 3 }, NULL, 4);
	const uint32_t cw[6] = { 4, 1, 5, 2, 6, 3 }, ccw[6] = { 3, 6, 2, 5, 1, 4 }, half[6] = { 6, 5, 4, 3, 2, 1 };
	assert(!memcmp(out, cw, 24));
	sc_turn_copy(SC_BGRA, sp, { 0, 0, 3, 2 }, SC_BGRA, dp, { 0, 0, 2, 3 }, NULL, 7);
	assert(!memcmp(out, ccw, 24));
	dp[0] = { (uint8_t *)out, 3, 2, 12 };
	sc_turn_copy(SC_BGRA, sp, { 0, 0, 3, 2 }, SC_BGRA, dp, { 0, 0, 3, 2 }, NULL, 3);
	assert(!memcmp(out, half, 24));
	for (int a = 0; a < 4; a++) { for (int b = 0; b < 4; b++) { for (uint32_t o = 1; o < 8; o++) {
		bool q = o & 4;
		/* one to one, whole and in part */
		one(kinds[a], kinds[b], o, { 0, 0, 70, 38 }, 70, 38, { 0, 0, q ? 38U : 70U, q ? 70U : 38U }, q ? 38 : 70, q ? 70 : 38, true);
		one(kinds[a], kinds[b], o, { 6, 4, 40, 18 }, 70, 38, { 2, 8, q ? 18U : 40U, q ? 40U : 18U }, 64, 64, true);
		/* half the size: every step is a whole number */
		one(kinds[a], kinds[b], o, { 0, 0, 80, 48 }, 80, 48, { 0, 0, q ? 24U : 40U, q ? 40U : 24U }, 40, 40, SC_ONE_PLANE(kinds[a]) || SC_ONE_PLANE(kinds[b]));
		/* odd sizes and scales: only that nothing outside is read or written */
		for (int i = 0; i < 60; i++) {
			uint32_t W = 1 + (uint32_t)rand() % 60, H = 1 + (uint32_t)rand() % 60, X = 1 + (uint32_t)rand() % 60, Y = 1 + (uint32_t)rand() % 60;
			struct sc_rect sr, dr;
			sr.x = (uint32_t)rand() % W; sr.w = 1 + (uint32_t)rand() % (W - sr.x); sr.y = (uint32_t)rand() % H; sr.h = 1 + (uint32_t)rand() % (H - sr.y);
			dr.x = (uint32_t)rand() % X; dr.w = 1 + (uint32_t)rand() % (X - dr.x); dr.y = (uint32_t)rand() % Y; dr.h = 1 + (uint32_t)rand() % (Y - dr.y);
			one(kinds[a], kinds[b], o, sr, W, H, dr, X, Y, false);
		}
	} } }
	puts("ok");
	return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    for name, body in (('scaler.inc', c8 + plane + mat + turn), ('t.cpp', C)):
        with open(os.path.join(d, name), 'w') as f:
            f.write(body)
    exe = os.path.join(d, 't')
    p = subprocess.run([CXX, '-std=gnu++17', '-O1', '-Wall', '-Wextra', '-Wno-missing-field-initializers', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-I', d, os.path.join(d, 't.cpp'), '-o', exe], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    p = subprocess.run([exe], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0 and p.stdout == 'ok\n', p.stderr[-3000:]
print('scaler turn: ok')
