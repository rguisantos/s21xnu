#!/usr/bin/env python3
"""The kernel's own scaler stand-in (0145 and the patches on it, 0290 last), compiled here and tried: python3 tools/test_conversor.py

The code is taken from the patches, so what is tested is what the kernel gets. Only IOKit, the surfaces and the cache
instructions are made up. Colours are held against BT.601 written out in floating point, planes and strides against
canaries and the address sanitizer, the older formats against the code before 0290, byte for byte.
"""
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'xnu/patches'
FILE = 'iokit/Kernel/arm/SweetMali.cpp'
ON_IT = ('0172-', '0217-', '0218-', '0219-', '0237-', '0238-', '0242-')

FAKE = r'''
#include <cassert>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <new>
#include <string>
#include <vector>
/* (macOS's own headers may have these names) */
#define mach_port_t fake_port_t
#define task_t fake_task_t
#define IOReturn fake_return_t
#define UInt32 fake_u32_t
#define SInt32 fake_s32_t
#define mach_vm_address_t fake_address_t
#define mach_absolute_time fake_time
#undef MACH_PORT_NULL
typedef int IOReturn; typedef uint32_t UInt32; typedef int32_t SInt32; typedef uint64_t io_user_reference_t;
typedef uint64_t mach_vm_address_t; typedef uintptr_t mach_port_t; typedef struct task { int id; } *task_t;
typedef io_user_reference_t OSAsyncReference64[8];
enum { kIOReturnSuccess = 0, kIOReturnUnsupported = (int)0xe00002c7, kIOReturnNotReady = (int)0xe00002d8, kIOReturnNotOpen = (int)0xe00002cd };
#define MACH_PORT_NULL ((mach_port_t)0)
#define __unused __attribute__((unused))
#define APPLE_KEXT_OVERRIDE override
#define OSDeclareDefaultStructors(c) public: c() {} virtual ~c() {} private:
#define OSDefineMetaClassAndStructors(c, s)
#define OSSafeReleaseNULL(o) do { if (o) { (o)->release(); (o) = NULL; } } while (0)
#define OSTypeAlloc(c) (new c)
#define kIOUserClientClassKey "IOUserClientClass"
static std::vector<std::string> said;
extern "C" void sweet_mali_log_str(const char *s) { said.push_back(s); }
static std::map<std::string, int> bootargs;
static bool PE_parse_boot_argn(const char *n, void *v, size_t) { auto i = bootargs.find(n); if (i == bootargs.end()) return false; *(int *)v = i->second; return true; }
static uint64_t ticks;
static uint64_t mach_absolute_time() { return ticks += 1000; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t; }
static const char *process = "MobileSafari";
static void proc_selfname(char *b, int n) { snprintf(b, n, "%s", process); }
static SInt32 OSIncrementAtomic(volatile SInt32 *p) { return (*p)++; }
#ifndef __APPLE__
static char *kstrnstr(const char *s, const char *f, size_t) { return (char *)strstr(s, f); }
#define strnstr kstrnstr
#if defined(__GLIBC__) && (__GLIBC__ < 2 || (__GLIBC__ == 2 && __GLIBC_MINOR__ < 38))
static size_t strlcpy(char *d, const char *s, size_t n) { snprintf(d, n, "%s", s); return strlen(s); }
#endif
#endif
struct IOMemoryDescriptor { uint64_t len; uint64_t getLength() { return len; } };
#define SWEET_SURFACE_MAX_PLANES 4
struct sweet_surface_plane { uint32_t width, height, bytesPerRow, offset, size; uint16_t bytesPerElement; uint8_t elementWidth, elementHeight; };
struct SweetSurface {
	uint32_t id, width, height, bytesPerRow, offset, pixelFormat, allocSize; uint16_t bytesPerElement; uint32_t planeCount;
	sweet_surface_plane planes[SWEET_SURFACE_MAX_PLANES]; IOMemoryDescriptor *memory; uint8_t *bytes; int refs;
	uintptr_t kernelAddress() { return (uintptr_t)bytes; }
	void release() { refs--; }
};
static std::map<uint32_t, SweetSurface *> table;
static SweetSurface *sweet_surface_copy(uint32_t id) { auto i = table.find(id); if (i == table.end()) return NULL; i->second->refs++; return i->second; }
/* what was written back to memory for the GPU, and what was read fresh */
static uintptr_t clean_lo, clean_hi, inval_lo, inval_hi;
static void sc_dcache(const void *p, uint64_t len, bool invalidate) {
	uintptr_t a = (uintptr_t)p;
	if (invalidate) { inval_lo = a; inval_hi = a + len; } else { clean_lo = a; clean_hi = a + len; }
}
struct IOExternalMethodArguments { const void *structureInput; uint32_t structureInputSize; const uint64_t *scalarInput; uint32_t scalarInputCount;
	uint64_t *scalarOutput; uint32_t scalarOutputCount; void *structureOutput; uint32_t structureOutputSize; };
struct IOExternalMethodDispatch; struct OSObject;
struct message { mach_port_t port; uint64_t func, refcon, arg; int result, nargs; task_t task; };
static std::vector<message> sent;
static std::map<mach_port_t, int> released;
static int send_answer;
struct IOService { virtual ~IOService() {} bool init() { return true; } void release() {} void setProperty(const char *, const char *) {}
	bool attach(IOService *) { return true; } bool start(IOService *) { return true; } void registerService() {}
	static IOService *getResourceService() { static IOService s; return &s; } };
struct IOUserClient { virtual ~IOUserClient() {}
	virtual bool initWithTask(task_t, void *, UInt32) { return true; } virtual void free() {} void terminate() {}
	virtual IOReturn clientClose() { return 0; }
	virtual IOReturn registerNotificationPort(mach_port_t, UInt32, io_user_reference_t) { return kIOReturnUnsupported; }
	virtual IOReturn externalMethod(uint32_t, IOExternalMethodArguments *, IOExternalMethodDispatch *, OSObject *, void *) { return 0; }
	static IOReturn releaseNotificationPort(mach_port_t p) { released[p]++; return 0; }
	static task_t told_task;
	static void setAsyncReference64(OSAsyncReference64 r, mach_port_t p, mach_vm_address_t f, io_user_reference_t c, task_t t) { r[0] = p; r[1] = f; r[2] = c; told_task = t; }
	static IOReturn sendAsyncResult64(OSAsyncReference64 r, IOReturn result, io_user_reference_t a[], UInt32 n) {
		sent.push_back({(mach_port_t)r[0], r[1], r[2], n ? a[0] : 0, result, (int)n, told_task}); return send_answer; } };
task_t IOUserClient::told_task;
#define __private_extern__
'''

COMMON = r'''
/* a surface with its bytes at the end of its own allocation: one byte too far is seen by the sanitizer */
struct Pic {
	SweetSurface s; IOMemoryDescriptor m; uint8_t *raw;
	Pic(uint32_t id, uint32_t fmt, uint32_t w, uint32_t h, uint32_t stride0, uint32_t stride1 = 0, int style = 0, uint64_t cut = 0) {
		memset(&s, 0, sizeof(s));
		s.id = id; s.pixelFormat = fmt; s.width = w; s.height = h;
		uint64_t len;
		bool four22 = fmt == 0x34323266 || fmt == 0x34323276, planar = four22 || fmt == 0x34323066 || fmt == 0x34323076;
		s.bytesPerElement = 4;          /* what SweetSurface says of a planar one too (log: "2 planes, bpe 4") */
		if (!planar) {
			s.bytesPerRow = stride0; len = (uint64_t)stride0 * h;
		} else {
			uint32_t ch = four22 ? h : (h + 1) / 2;
			s.planeCount = 2; s.bytesPerRow = w * 4;
			s.planes[0] = { w, h, stride0, 0, stride0 * h, 1, 1, 1 };
			/* style 0: CoreVideo, width / 2 of two bytes. 1: WebKit's optionsForBiplanarSurface, the full width of one byte */
			s.planes[1] = { style ? w : (w + 1) / 2, ch, stride1, stride0 * h, stride1 * ch, (uint16_t)(style ? 1 : 2), 1, 1 };
			len = (uint64_t)stride0 * h + (uint64_t)stride1 * ch;
		}
		len -= cut;
		raw = (uint8_t *)malloc(len ? len : 1); memset(raw, 0xA5, len);
		m.len = len; s.memory = &m; s.bytes = raw; s.allocSize = (uint32_t)len; table[id] = &s;
	}
	~Pic() { table.erase(s.id); assert(s.refs == 0); free(raw); }
	uint8_t *y(uint32_t row) { return raw + s.planes[0].offset + (uint64_t)row * s.planes[0].bytesPerRow; }
	uint8_t *c(uint32_t row) { return raw + s.planes[1].offset + (uint64_t)row * s.planes[1].bytesPerRow; }
	uint32_t *px(uint32_t row) { return (uint32_t *)(raw + (uint64_t)row * s.bytesPerRow); }
};
static const uint32_t F_BGRA = 0x42475241, F_420F = 0x34323066, F_420V = 0x34323076, F_422F = 0x34323266, F_422V = 0x34323276, F_W30R = 0x77333072;
static uint32_t seed = 1;
static uint32_t rnd() { seed = seed * 1664525u + 1013904223u; return seed >> 8; }
static char why[128];
static int go(uint32_t a, uint32_t b, const uint32_t *req = NULL) { return sc_transfer(a, b, req, req ? 0x170 : 0, "MobileSafari", why, sizeof(why)); }
static uint64_t fnv(const uint8_t *p, uint64_t n) { uint64_t h = 1469598103934665603ull; while (n--) h = (h ^ *p++) * 1099511628211ull; return h; }
/* the formats from before 0290, in every pairing, with strides and rects of all kinds: printed, to be compared */
static void older() {
	const uint32_t f[] = { F_BGRA, F_420F, F_420V, F_W30R };
	for (int i = 0; i < 1600; i++) {
		uint32_t sf = f[i % 4], df = f[(i / 4) % 4], sw = 1 + rnd() % 90, sh = 1 + rnd() % 70, dw = i % 3 ? sw : 1 + rnd() % 90, dh = i % 3 ? sh : 1 + rnd() % 70;
		if (i % 50 == 0) { sh = 720 + rnd() % 9; dh = sh; }
		bool sp = sf == F_420F || sf == F_420V, dp = df == F_420F || df == F_420V;
		Pic s(1, sf, sw, sh, (sp ? sw : sw * 4) + 4 * (rnd() % 5), (sw + 1) / 2 * 2 + rnd() % 9), d(2, df, dw, dh, (dp ? dw : dw * 4) + 4 * (rnd() % 5), (dw + 1) / 2 * 2 + rnd() % 9);
		for (uint64_t k = 0; k < s.m.len; k++) s.raw[k] = (uint8_t)rnd();
		uint32_t req[92] = { 1, 2 };
		if (i % 5 == 0) {
			req[0x58 / 4] = rnd() % dw; req[0x5c / 4] = rnd() % dh; req[0x60 / 4] = 1 + rnd() % dw; req[0x64 / 4] = 1 + rnd() % dh;
			req[0x28 / 4] = (rnd() % sw) << 16; req[0x30 / 4] = (rnd() % sh) << 16; req[0x38 / 4] = (1 + rnd() % sw) << 16; req[0x40 / 4] = (1 + rnd() % sh) << 16;
		}
		int r = go(1, 2, req);
		printf("%d %d %016llx %s\n", i, r, (unsigned long long)fnv(d.raw, d.m.len), why);
	}
}
'''

OLD_MAIN = 'int main() { older(); }\n'

NEW_MAIN = r'''
static int near8(int got, double want, double tol) { return fabs(got - (want < 0 ? 0 : want > 255 ? 255 : want)) <= tol; }
/* BT.601 as written in the standard (JFIF for the full range) */
static void ref601(double R, double G, double B, bool full, double *Y, double *Cb, double *Cr) {
	double y = 0.299 * R + 0.587 * G + 0.114 * B, u = (B - y) / 1.772, v = (R - y) / 1.402;
	*Y = full ? y : 16 + y * 219 / 255; *Cb = 128 + (full ? u : u * 224 / 255); *Cr = 128 + (full ? v : v * 224 / 255);
}
static uint32_t bgra(int r, int g, int b) { return 0xFF000000u | r << 16 | g << 8 | b; }

static void colours() {
	double worst[2][3] = {};
	for (int full = 0; full < 2; full++) {
		/* a lattice over the whole cube, flat pairs */
		for (int g = 0; g <= 255; g += 5) {
			Pic s(1, F_BGRA, 104, 52, 104 * 4), d(2, full ? F_422F : F_422V, 104, 52, 104, 104);
			for (int r = 0; r < 52; r++) for (int b = 0; b < 52; b++) s.px(r)[2 * b] = s.px(r)[2 * b + 1] = bgra(r * 5, g, b * 5);
			assert(go(1, 2) == 0);
			for (int r = 0; r < 52; r++) for (int b = 0; b < 52; b++) {
				double Y, U, V;
				ref601(r * 5, g, b * 5, full, &Y, &U, &V);
				int got[3] = { d.y(r)[2 * b], d.c(r)[2 * b], d.c(r)[2 * b + 1] }; double want[3] = { Y, U, V };
				assert(d.y(r)[2 * b] == d.y(r)[2 * b + 1]);
				for (int k = 0; k < 3; k++) { assert(near8(got[k], want[k], 1.5)); worst[full][k] = fmax(worst[full][k], fabs(got[k] - fmin(want[k], 255))); }
			}
		}
	}
	printf("ok  colours against BT.601, 140608 of them in each range: at most Y %.2f Cb %.2f Cr %.2f off in 422f, %.2f %.2f %.2f in 422v (of 255)\n",
	    worst[1][0], worst[1][1], worst[1][2], worst[0][0], worst[0][1], worst[0][2]);
	/* full range is full range: the ends, and no colour in any grey */
	Pic s(1, F_BGRA, 256, 1, 1024), f(2, F_422F, 256, 1, 256, 256), v(3, F_422V, 256, 1, 256, 256);
	for (int i = 0; i < 256; i++) s.px(0)[i] = bgra(i, i, i);
	assert(go(1, 2) == 0 && go(1, 3) == 0);
	for (int i = 0; i < 256; i++) { assert(f.y(0)[i] == i && f.c(0)[i] == 128 && v.c(0)[i] == 128); assert(near8(v.y(0)[i], 16 + i * 219 / 255.0, 1)); }
	assert(f.y(0)[0] == 0 && f.y(0)[255] == 255 && v.y(0)[0] == 16 && v.y(0)[255] == 235);
	puts("ok  greys: 422f runs 0 to 255 and 422v 16 to 235, with no tint");
}

static void planes() {
	/* chroma of every line and of every pair, the mean of its two pixels, U before V */
	Pic s(1, F_BGRA, 6, 4, 24), d(2, F_422F, 6, 4, 8, 8);
	for (int y = 0; y < 4; y++) for (int x = 0; x < 6; x++) s.px(y)[x] = y & 1 ? bgra(0, 0, 255) : bgra(255, 0, 0);
	s.px(0)[2] = bgra(0, 0, 0); s.px(0)[3] = bgra(200, 100, 50);
	assert(go(1, 2) == 0);
	for (int y = 0; y < 4; y++) { assert(y & 1 ? d.c(y)[0] == 255 && d.c(y)[1] < 128 : d.c(y)[0] < 128 && d.c(y)[1] == 255); }
	double Y, U, V;
	ref601(100, 50, 25, true, &Y, &U, &V);
	assert(near8(d.c(0)[2], U, 1.1) && near8(d.c(0)[3], V, 1.1));
	puts("ok  planes: a line of CbCr for every line (4:2:0 would have half), each pair the mean of its two pixels, Cb first");
}

/* one picture, with canaries: the pixels against a second, plain way of doing it */
static void against(uint32_t w, uint32_t h, uint32_t ss, uint32_t s0, uint32_t s1, int style, bool full, uint32_t rx, uint32_t ry, uint32_t rw, uint32_t rh) {
	Pic s(1, F_BGRA, w, h, ss), d(2, full ? F_422F : F_422V, w, h, s0, s1, style);
	for (uint64_t k = 0; k < s.m.len; k++) s.raw[k] = (uint8_t)rnd();
	uint32_t req[92] = { 1, 2 };
	bool part = rw != 0;
	if (part) {
		req[0x58 / 4] = rx; req[0x5c / 4] = ry; req[0x60 / 4] = rw; req[0x64 / 4] = rh;
		req[0x28 / 4] = rx << 16; req[0x30 / 4] = ry << 16; req[0x38 / 4] = rw << 16; req[0x40 / 4] = rh << 16;
	} else { rw = w; rh = h; }
	assert(go(1, 2, req) == 0);
	for (uint32_t y = 0; y < h; y++) {
		bool in = y >= ry && y < ry + rh;
		for (uint32_t x = 0; x < s0; x++) {
			if (in && x >= rx && x < rx + rw) { uint32_t p = s.px(y)[x]; double Y, U, V; ref601(p >> 16 & 255, p >> 8 & 255, p & 255, full, &Y, &U, &V); assert(near8(d.y(y)[x], Y, 1.2)); }
			else assert(d.y(y)[x] == 0xA5);
		}
		for (uint32_t c = 0; c < s1 / 2; c++) {
			double R = 0, G = 0, B = 0; int n = 0;
			for (uint32_t x = 2 * c; x < 2 * c + 2; x++) if (in && x >= rx && x < rx + rw) { uint32_t p = s.px(y)[x]; R += p >> 16 & 255; G += p >> 8 & 255; B += p & 255; n++; }
			if (n) { double Y, U, V; ref601(R / n, G / n, B / n, full, &Y, &U, &V); assert(near8(d.c(y)[2 * c], U, 1.6) && near8(d.c(y)[2 * c + 1], V, 1.6)); }
			else assert(d.c(y)[2 * c] == 0xA5 && d.c(y)[2 * c + 1] == 0xA5);
		}
		if (s1 & 1) assert(d.c(y)[s1 - 1] == 0xA5);
	}
	/* the GPU reads what was written: both planes cleaned, the source read fresh */
	assert(clean_lo <= (uintptr_t)d.raw && clean_hi >= (uintptr_t)d.c(h - 1) + s1 && inval_lo <= (uintptr_t)s.raw && inval_hi >= (uintptr_t)s.px(h - 1) + ss);
}
static void strides() {
	int n = 0;
	for (uint32_t w = 1; w <= 33; w++) for (int k = 0; k < 24; k++, n++) {
		uint32_t h = 1 + rnd() % 7, pairs = (w + 1) / 2 * 2;
		against(w, h, w * 4 + 4 * (rnd() % 9), w + rnd() % 20, pairs + rnd() % 20, k & 1, k & 2, 0, 0, 0, 0);
	}
	printf("ok  strides: %d pictures 1 to 33 wide, odd ones too, rows of every length, nothing written outside them\n", n);
	for (int k = 0; k < 800; k++) {
		uint32_t w = 2 + rnd() % 40, h = 2 + rnd() % 9, rx = rnd() % w, ry = rnd() % h;
		against(w, h, w * 4, w + 3, w + 7, k & 1, k & 2, rx, ry, 1 + rnd() % (w - rx), 1 + rnd() % (h - ry));
	}
	puts("ok  parts of a picture: 800 rects, odd starts and ends too, nothing written outside them");
	against(1125, 2436, 4608, 1152, 1152, 1, true, 0, 0, 0, 0);
	against(1125, 2436, 4500, 1125, 1126, 1, true, 0, 0, 0, 0);
	puts("ok  Safari's page: 1125 x 2436, as WebKit describes it (plane 1 of the full width, one byte an element)");
}

static void scaled_and_back() {
	/* flat areas survive BGRA -> 422 -> BGRA, at any height (one matrix both ways) and through 4:2:0 */
	const uint32_t to[] = { F_422F, F_422V };
	int worst = 0;
	for (uint32_t h : { 8u, 800u }) for (uint32_t f : to) for (int k = 0; k < 40; k++) {
		int r = rnd() % 256, g = rnd() % 256, b = rnd() % 256;
		Pic s(1, F_BGRA, 9, h, 40), m(2, f, 9, h, 12, 12), e(3, F_BGRA, 9, h, 36);
		for (uint32_t y = 0; y < h; y++) for (int x = 0; x < 9; x++) s.px(y)[x] = bgra(r, g, b);
		assert(go(1, 2) == 0 && go(2, 3) == 0);
		for (uint32_t y = 0; y < h; y++) for (int x = 0; x < 9; x++) { uint32_t p = e.px(y)[x];
			int off = abs((int)(p >> 16 & 255) - r); off = off > abs((int)(p >> 8 & 255) - g) ? off : abs((int)(p >> 8 & 255) - g); off = off > abs((int)(p & 255) - b) ? off : abs((int)(p & 255) - b);
			worst = off > worst ? off : worst; assert(p >> 24 == 255); }
	}
	assert(worst <= 4);
	printf("ok  there and back: a flat colour returns within %d of 255\n", worst);
	Pic s(1, F_BGRA, 64, 32, 256), d(2, F_422F, 20, 10, 32, 32);
	for (int y = 0; y < 32; y++) for (int x = 0; x < 64; x++) s.px(y)[x] = x < 32 ? bgra(255, 0, 0) : bgra(0, 255, 0);
	assert(go(1, 2) == 0 && d.y(9)[2] == 77 && d.y(0)[19] == 149 && d.c(9)[1] == 255 && d.c(9)[19] == 21);
	/* 4:2:2 and 4:2:0 between them: the planes moved, the chroma line of each */
	Pic a(3, F_420F, 8, 6, 8, 8), b(4, F_422F, 8, 6, 8, 8), c(5, F_420F, 8, 6, 8, 8);
	for (uint64_t k = 0; k < a.m.len; k++) a.raw[k] = (uint8_t)rnd();
	assert(go(3, 4) == 0 && go(4, 5) == 0 && !memcmp(a.raw, c.raw, a.m.len));
	for (int y = 0; y < 6; y++) assert(!memcmp(a.y(y), b.y(y), 8) && !memcmp(a.c(y / 2), b.c(y), 8));
	puts("ok  scaled, and 4:2:0 to 4:2:2 and back");
}

static void refused() {
	Pic s(1, F_BGRA, 1125, 40, 4608);
	#define NO(what, ...) do { Pic d(2, F_422F, 1125, 40, __VA_ARGS__); what; uint64_t was = fnv(d.raw, d.m.len); assert(go(1, 2) == -1 && !strcmp(why, "plane layout out of range") && fnv(d.raw, d.m.len) == was); assert(go(2, 1) == -1); } while (0)
	NO(, 1152, 1125, 1);                                    /* no room for the last CbCr of an odd width */
	NO(, 1152, 1152, 1, 1);                                 /* the memory one byte short */
	NO(d.s.planes[1].height = 20, 1152, 1152, 1);           /* chroma for half the lines: that is 4:2:0 */
	NO(d.s.planes[1].width = 561, 1152, 1152, 0);
	NO(d.s.planes[0].bytesPerRow = 1000, 1152, 1152, 0);
	NO(d.s.planes[1].offset = 0xfffffff0u, 1152, 1152, 0);
	NO(d.s.planes[0].width = 0, 1152, 1152, 0);
	Pic x(6, 0x78343232, 1125, 40, 4608); x.s.planeCount = 2;
	assert(go(1, 6) == -1 && strstr(why, "BGRA(0 planes, bpe 4) -> x422(2 planes, bpe 4) not handled"));
	/* surfaces of any shape at all: refused or done, never outside their memory (the sanitizer watches) */
	int done = 0;
	const uint32_t f[] = { F_BGRA, F_420F, F_420V, F_422F, F_422V, F_W30R };
	for (int i = 0; i < 60000; i++) {
		uint32_t id = 10;
		std::vector<Pic *> v;
		for (int k = 0; k < 2; k++) {
			uint32_t w = 1 + rnd() % 24, h = 1 + rnd() % 12; uint32_t fmt = f[rnd() % 6]; bool one = fmt == F_BGRA || fmt == F_W30R;
			Pic *p = new Pic(id++, fmt, w, h, one ? w * 4 : w + 1, w + 1, rnd() & 1, 0);
			if (rnd() & 1) { uint32_t *q[] = { &p->s.width, &p->s.height, &p->s.bytesPerRow, &p->s.offset, &p->s.planes[0].width, &p->s.planes[0].height, &p->s.planes[0].bytesPerRow, &p->s.planes[0].offset, &p->s.planes[1].width, &p->s.planes[1].height, &p->s.planes[1].bytesPerRow, &p->s.planes[1].offset };
				*q[rnd() % 12] = rnd() % 5 ? rnd() % 40 : (rnd() & 1 ? 16384 : 0xffffff00u + rnd() % 256); }
			if (p->s.width > 16384) p->s.width = 16384;     /* SweetSurface refuses more */
			if (p->s.height > 16384) p->s.height = 16384;
			for (int j = 0; j < 2; j++) { if (p->s.planes[j].width > 16384) p->s.planes[j].width = 16384; if (p->s.planes[j].height > 16384) p->s.planes[j].height = 16384; }
			v.push_back(p);
		}
		uint32_t req[92] = { 10, 11 };
		if (rnd() & 1) for (int o : { 0x28, 0x2c, 0x30, 0x34, 0x38, 0x3c, 0x40, 0x44, 0x58, 0x5c, 0x60, 0x64 }) req[o / 4] = rnd() % 3 ? (o < 0x58 && !(o & 4) ? (rnd() % 30) << 16 : rnd() % 30) : rnd() << 8;
		done += go(10, 11, req) == 0;
		for (Pic *p : v) delete p;
	}
	printf("ok  refused what does not fit, and 60000 surfaces of random shapes (%d of them converted) stayed inside their memory\n", done);
}

/* the request as Safari sends it (log 157): words at 008, 00c = 1, 010, 014 = 1, 018, 01c = 1, 020 = 3000, 024 = 8 */
static IOReturn call(AppleM2ScalerCSCDriverUserClient &c, uint32_t a, uint32_t b, bool cb = true, uint32_t flags = 0x3000, uint32_t size = 0x170) {
	uint32_t w[92] = { a, b };
	if (cb) { w[2] = 0x9ed63d04; w[3] = 1; w[4] = 0x1003c180; w[5] = 1; w[6] = 0x100381d0; w[7] = 1; }
	w[8] = flags; w[9] = 8;
	IOExternalMethodArguments x = {}; x.structureInput = w; x.structureInputSize = size;
	return c.externalMethod(1, &x, NULL, NULL, NULL);
}
static int lines(const char *with) { int n = 0; for (auto &l : said) n += l.find(with) != std::string::npos; return n; }
static void safari() {
	task me = { 7 };
	Pic s(1, F_BGRA, 1125, 2436, 4608), d(2, F_422F, 1125, 2436, 1152, 1152, 1), bad(3, 0x78343232, 1125, 2436, 4608);
	alignas(16) static uint8_t room[sizeof(AppleM2ScalerCSCDriverUserClient)];
	memset(room, 0x5a, sizeof(room));       /* a field left unset shows on every host */
	AppleM2ScalerCSCDriverUserClient &c = *new (room) AppleM2ScalerCSCDriverUserClient;
	assert(c.initWithTask(&me, NULL, 0));
	said.clear();
	assert(call(c, 1, 2) == 0 && sent.empty() && lines("CALLER NOT TOLD") == 1);     /* no port yet */
	assert(c.registerNotificationPort(0x501, 1, 0) == kIOReturnUnsupported && c.registerNotificationPort(0x502, 0, 0) == 0);
	assert(call(c, 1, 2) == 0 && sent.size() == 1);
	message m = sent[0];
	assert(m.port == 0x502 && m.func == 0x19ed63d04ull && m.refcon == 0x11003c180ull && m.nargs == 1 && m.arg == 0x1100381d0ull && m.result == 0 && m.task == &me);
	assert(lines("crash:conv S21CONV1 #2 MobileSafari BGRA 1125x2436 -> 422f 1125x2436") == 1 && lines("caller told") == 1 && lines("FAILED") == 0);
	assert(call(c, 1, 3) == 0 && sent.size() == 1 && lines("dst 1125x2436") >= 1);     /* refused: as before, no message */
	assert(call(c, 1, 99) == 0 && sent.size() == 1);
	assert(call(c, 1, 2, false) == 0 && sent.size() == 1);                              /* nobody asked */
	assert(call(c, 1, 2, true, 0x3400) == 0 && sent.size() == 1);                       /* SkipAsyncCallback */
	assert(call(c, 1, 2, true, 0x3000, 0x20) == 0 && sent.size() == 1);                 /* a short request is not read past its end */
	for (auto &l : said) assert(l.size() < 175);
	size_t before = said.size();
	for (int i = 0; i < 1000; i++) assert(call(c, 1, 1) == 0);
	assert(sent.size() == 1001 && said.size() - before <= 12);
	/* another port takes the first one's place, and each is given back once */
	assert(c.registerNotificationPort(0x503, 0, 0) == 0 && released[0x502] == 1 && call(c, 1, 2) == 0 && sent.back().port == 0x503);
	c.clientClose(); assert(released[0x503] == 0); c.free(); assert(released[0x503] == 1 && released[0x502] == 1 && released.size() == 2);
	assert(s.s.refs == 0 && d.s.refs == 0);
	puts("ok  Safari's request: converted, and told once with its own three words; never for a refused one; the port given back once");
}
static void switched_off(int v) {
	task me = { 7 };
	Pic s(1, F_BGRA, 20, 4, 80), d(2, F_422F, 20, 4, 20, 20, 1);
	AppleM2ScalerCSCDriverUserClient c;
	c.initWithTask(&me, NULL, 0);
	assert(c.registerNotificationPort(0x502, 0, 0) == (v & 2 ? 0 : kIOReturnUnsupported));
	assert(call(c, 1, 2) == 0 && sent.size() == (v == 3 ? 1u : 0u) && lines("FAILED (format BGRA(0 planes, bpe 4) -> 422f(2 planes, bpe 4) not handled)") == !(v & 1));
	assert(call(c, 1, 1) == 0 && sent.size() == (v == 3 ? 2u : v & 2 ? 1u : 0u));
	c.free();
	printf("ok  s21sc422=%d\n", v);
}
int main(int argc, char **argv) {
	if (argc > 1 && !strcmp(argv[1], "older")) { older(); return 0; }
	if (argc > 1) { bootargs["s21sc422"] = atoi(argv[1]); switched_off(atoi(argv[1])); return 0; }
	colours(); planes(); strides(); scaled_and_back(); refused(); safari();
}
'''


def run(*a, **k):
    return subprocess.run([str(x) for x in a], check=True, **k)


def code(tree, last):
    """the converter's source after the patches up to `last`, ready for the host"""
    target = tree / FILE
    target.parent.mkdir(parents=True)
    target.write_text('')
    run('git', 'init', '-q', tree)
    run('bash', next(PATCHES.glob('0145-s21-scaler*.sh')), cwd=tree, env=dict(os.environ, MACHINE_CONFIG='SWEET'))
    todo = [next(PATCHES.glob(n + '*.patch')) for n in ON_IT] + ([PATCHES / '0290-s21-scaler-422.patch'] if last else [])
    for p in todo:
        run('git', 'apply', '--include=' + FILE, p, cwd=tree)
    text = target.read_text()
    text = text[text.index('/* ---- 0145-s21-scaler-standin.sh'):]
    text = re.sub(r'#include [<"].*[>"]\n', '', text)
    text, n = re.subn(r'static void\nsc_dcache\(.*?\n}\n', '', text, flags=re.S)
    assert n == 1, 'sc_dcache is not where it was'
    return text


def main():
    with TemporaryDirectory() as t:
        t = Path(t)
        jobs = []
        for name, last, main_ in (('before', False, OLD_MAIN), ('now', True, NEW_MAIN)):
            src = t / (name + '.cpp')
            src.write_text(FAKE + code(t / name, last) + COMMON + main_)
            san = ['-fsanitize=address,undefined', '-fno-sanitize-recover=all'] if name == 'now' else []
            jobs.append((name, subprocess.Popen(['c++', '-std=c++17', '-O1', '-g', '-w', *san, str(src), '-o', str(t / (name + '.out'))])))
        for name, j in jobs:
            assert j.wait() == 0, name + ' does not compile'
        env = dict(os.environ, ASAN_OPTIONS='detect_leaks=0')
        was = run(t / 'before.out', stdout=subprocess.PIPE).stdout
        now = run(t / 'now.out', 'older', stdout=subprocess.PIPE, env=env).stdout
        assert was == now, 'a format from before 0290 changed'
        print('ok  BGRA, 420f, 420v and w30r: %d transfers, byte for byte as before' % was.count(b'\n'), flush=True)
        run(t / 'now.out', env=env)
        for v in ('0', '1', '2'):
            run(t / 'now.out', v, env=env)
    print('test_conversor passed')


if __name__ == '__main__':
    sys.exit(main())
