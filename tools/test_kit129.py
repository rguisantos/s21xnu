#!/usr/bin/env python3
"""Kit 129 (and 0257) host tests: the whole of bsd/dev/s21_bt.c, put together from the patches, run against a made-up UART, clock tree and
controller. The controller answers only at its own rate, goes back to 115200 after its patch, and loses what overflows the FIFO.
Needs a C compiler and patch(1)."""
import glob
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WANT = 'bsd/dev/s21_bt.c'


def driver(d):
    """bsd/dev/s21_bt.c after all the patches"""
    os.makedirs(os.path.join(d, 'bsd/dev'))
    for p in sorted(glob.glob(os.path.join(ROOT, 'xnu/patches/0*.patch'))):
        for part in re.split(r'(?m)^(?=diff --git )', open(p, errors='replace').read()):
            if re.search(r'^\+\+\+ b/' + WANT + '$', part, re.M):
                subprocess.run(['patch', '-p1', '-s', '-F0', '--no-backup-if-mismatch'], input=part, text=True, check=True, cwd=d)
    return open(os.path.join(d, WANT)).read()


HEAD = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int errno_t; typedef uintptr_t vm_offset_t; typedef size_t vm_size_t; typedef uint64_t user_addr_t; typedef char *caddr_t;
typedef unsigned u_int32_t; typedef void *kern_ctl_ref; typedef void *vnode_t; typedef void *vfs_context_t; typedef void *event_t;
typedef int wait_result_t; typedef void *thread_t; typedef void *uio_t; typedef struct mb { uint8_t *d; size_t n; } *mbuf_t;
struct sockaddr_ctl { uint32_t sc_unit; };
struct kern_ctl_reg { char ctl_name[96]; uint32_t ctl_flags, ctl_sendsize, ctl_recvsize; void *ctl_connect, *ctl_disconnect, *ctl_send,
	*ctl_setopt, *ctl_getopt; };
struct dirent { uint16_t d_reclen, d_namlen; char d_name[1]; };
#define LCK_GRP_DECLARE(a, b) int a
#define LCK_MTX_DECLARE(a, b) int a
#define lck_mtx_lock(l) (void)(l)
#define lck_mtx_unlock(l) (void)(l)
#define __printflike(a, b) __attribute__((format(printf, a, b)))
#define __unused __attribute__((unused))
#define NSEC_PER_SEC 1000000000ULL
#define NSEC_PER_MSEC 1000000ULL
#define NULLVP NULL
#define Z_WAITOK 0
#define Z_ZERO 0
#define KERN_SUCCESS 0
#define CTL_FLAG_REG_SOCK_STREAM 1
#define THREAD_UNINT 0
#define THREAD_AWAKENED 0
#define THREAD_CONTINUE_NULL NULL
#define VNODE_LOOKUP_NOFOLLOW 1
#define MAXCOMLEN 16
#define CAST_USER_ADDR_T(x) ((uint64_t)(uintptr_t)(x))
#define FREAD 1
#undef EJUSTRETURN
#define bzero(a, n) memset(a, 0, n)
static uint64_t now_ns = 15 * NSEC_PER_SEC;
static void step(uint64_t ns);
#define mach_absolute_time() (now_ns)
static void absolutetime_to_nanoseconds(uint64_t a, uint64_t *n) { *n = a; }
static void nanoseconds_to_absolutetime(uint64_t a, uint64_t *n) { *n = a; }
static void delay(int us) { step((uint64_t)us * 1000); }
static void delay_for_interval(uint32_t n, uint64_t unit);
#define assert_wait_timeout(...) (void)0
#define thread_block(x) step(1000000)
#define clear_wait(a, b) (void)0
#define current_thread() NULL
#define thread_wakeup(x) (void)(x)
#define thread_deallocate(x) (void)(x)
static void *kalloc_data(size_t n, int f) { (void)f; return calloc(1, n); }
#define kfree_data(p, n) free(p)
static size_t strlcpy_(char *d, const char *s, size_t n) { snprintf(d, n, "%s", s); return strlen(s); }
#define strlcpy strlcpy_
static char klog[1 << 20]; static size_t klen;
static void sweet_mali_log_str(const char *s) { klen += (size_t)snprintf(klog + klen, sizeof(klog) - klen, "%s\n", s); assert(strlen(s) < 219); }
#define printf(...) (void)0
static int says(const char *s) { return strstr(klog, s) != NULL; }

/* boot arguments */
static const char *args;
static int PE_parse_boot_argn(const char *k, void *v, size_t n) {
	const char *p = strstr(args, k); size_t L = strlen(k);
	if (!p || p[L] != '=') return 0;
	assert(n == 4); *(uint32_t *)v = (uint32_t)strtoul(p + L + 1, NULL, 0); return 1; }
static int PE_parse_boot_arg_str(const char *k, char *v, size_t n) { (void)k; (void)v; (void)n; return 0; }

/* files: the patch, and where the audio plug-in is */
enum vtype { VNON, VREG, VDIR, VBLK, VCHR, VLNK };
static enum vtype plug_in, plug_aside = VDIR; static int dev_link, renames, links, unlinks, fs_fail;
static uint8_t *hcd; static uint32_t hcd_len;
#define vfs_context_kernel() NULL
#define vfs_context_ucred(c) NULL
#define vfs_context_proc(c) NULL
static enum vtype vnode_vtype(vnode_t v) { return (enum vtype)(uintptr_t)v; }
static int vnode_lookup(const char *p, int f, vnode_t *vp, void *c) { (void)c; enum vtype t = VNON;
	if (strstr(p, "HAL/BTAudio")) {
		t = plug_in;
		if (strstr(p, "/Info.plist")) t = plug_in == VDIR || (plug_in == VLNK && dev_link && plug_aside == VDIR && !(f & 1)) ? VREG : VNON;
	} else if (strstr(p, "HAL.disabled/BTAudio")) t = plug_aside;
	*vp = (void *)(uintptr_t)t; return t == VNON ? ENOENT : 0; }
#define vnode_put(v) (void)(v)
#define vnode_open(p, f, m, l, v, c) (*(v) = (void *)1, 0)
#define vnode_close(v, f, c) (void)(v)
#define vn_rdwr(rw, vp, buf, n, off, seg, io, cr, resid, p) ({ uint32_t o_ = (uint32_t)(off), l_ = hcd_len > o_ ? hcd_len - o_ : 0; \
	if (l_ > (uint32_t)(n)) l_ = (uint32_t)(n); memcpy(buf, hcd + o_, l_); *(resid) = (int)(n) - (int)l_; 0; })
#define uio_create(...) NULL
#define uio_addiov(...) (void)0
#define uio_resid(u) 0
#define uio_offset(u) 0
#define uio_free(u) (void)0
#define VNOP_READDIR(...) EIO
#define UIO_SYSSPACE 0
#define UIO_READ 0
#define IO_NOAUTH 0
#define O_NOFOLLOW 0
static int s21_bt_rename(const char *a, const char *b) { enum vtype *x = strstr(a, "HAL/") ? &plug_in : &plug_aside, *y = x == &plug_in ? &plug_aside : &plug_in;
	assert(strcmp(a, b) && *x == VDIR && *y == VNON); if (fs_fail) return EIO; renames++; *y = *x; *x = VNON; return 0; }
static int s21_bt_symlink(const char *t, const char *p) { assert(!strcmp(t, "/dev/s21btaudio") && strstr(p, "HAL/BTAudio") && plug_in == VNON);
	if (fs_fail) return EIO; links++; plug_in = VLNK; return 0; }
static int s21_bt_unlink(const char *p) { assert(strstr(p, "HAL/BTAudio") && plug_in == VLNK); unlinks++; plug_in = VNON; return 0; }
typedef struct { int x; } devdirent_t_; typedef struct { void *de_dnp; } devdirent_t; static devdirent_t droot, *dev_root = &droot;
#define DEVFS_LOCK() (void)0
#define DEVFS_UNLOCK() (void)0
static int devfs_make_symlink(void *d, char *n, int m, char *t, devdirent_t **e) { (void)d; (void)m; (void)e;
	assert(!strcmp(n, "s21btaudio") && strstr(t, "HAL.disabled/BTAudioHALPlugin.driver")); dev_link++; return 0; }

/* user space */
static char me[17] = "bluetoothd"; static uint32_t w_magic = 0xfeedfacf, w_bl = 0x97ffffff;
#define proc_selfname(b, n) snprintf(b, (size_t)(n), "%s", me)
static int copyin(user_addr_t u, void *k, size_t n) { assert(n == 4);
	if (u == 0x104000000ULL) memcpy(k, &w_magic, 4); else if (u == 0x104000000ULL + 0xf3b4c) memcpy(k, &w_bl, 4); else return EFAULT;
	return 0; }

/* what bluetoothd gets and sends */
static int kernel_thread_start(void (*f)(void *, wait_result_t), void *a, thread_t *t);
static uint8_t got[65536]; static uint32_t ngot;
static int ctl_enqueuedata(void *c, uint32_t u, const void *d, size_t n, int f) { (void)c; (void)u; (void)f; memcpy(got + ngot, d, n); ngot += (uint32_t)n; return 0; }
#define mbuf_len(m) ((m)->n)
#define mbuf_data(m) ((m)->d)
#define mbuf_next(m) ((mbuf_t)NULL)
#define mbuf_freem(m) (void)(m)
#define mbuf_pkthdr_len(m) ((m)->n)
static int mbuf_copydata(mbuf_t m, size_t o, size_t n, void *d) { memcpy(d, m->d + o, n); return 0; }
static int published; static uint64_t published_at, registered_at;
static void s21_bluetooth_publish(const uint8_t *a, uint32_t s) { assert(a[0] == 2 && s); published++; published_at = now_ns; }
static errno_t ctl_register(struct kern_ctl_reg *r, kern_ctl_ref *c) { (void)r; *c = (void *)1; registered_at = now_ns; return 0; }
static void (*client)(void);    /* another thread, turned as the time goes by */

/* the registers: clocks and pins are memory; the UART is a model */
static uint8_t cmu[0x4000], top_[0x4000], sw[0x1000], alive_[0x1000], cmgp_[0x1000], p0_[0x1000];
static uint32_t src_hz = 400000000U; static int ip0_dead, top_absent;
static vm_offset_t ml_io_map(uint64_t p, size_t n) { (void)n;
	switch (p) { case 0x10700000: return (vm_offset_t)cmu; case 0x1A330000: return top_absent ? 0 : (vm_offset_t)top_;
	case 0x10721000: return (vm_offset_t)sw; case 0x10840000: return 1; case 0x15850000: return (vm_offset_t)alive_;
	case 0x14E30000: return (vm_offset_t)cmgp_; case 0x10430000: return (vm_offset_t)p0_; }
	abort(); }
#define R32(b, o) (*(uint32_t *)((b) + (o)))
static uint32_t reg[0x40]; static uint8_t txf[256], rxf[256]; static uint32_t txn, rxn, overruns;
static double txacc, rxacc;
static uint32_t clk(void) {
	uint32_t m = R32(cmu, 0x1000) & 3, d = (R32(cmu, 0x1800) & 15) + 1;
	if (m == 0) return 26000000U / d;
	assert(m == 1);
	if (!(R32(cmu, 0x610) & 16)) return 26000000U / d;
	if (ip0_dead || !(R32(top_, 0x20d8) & (1U << 21))) return 0;
	return src_hz / d; }
static double host_baud(void) { return clk() / (double)((reg[0x28 / 4] + 1) * 16 + reg[0x2c / 4]); }
static int near_(double a, double b) { return a > b * 0.97 && a < b * 1.03; }

/* the controller */
static uint32_t c_baud, c_next, c_records, c_patched, c_boots; static int c_mute_fast, c_reset_slow, c_cts_hold; static uint64_t c_deaf;
static uint8_t cq[2000], co[8192]; static uint32_t cn, con; 
static uint16_t ops[20000]; static uint32_t nops;
static bool powered(void) { return R32(cmgp_, 0x104) & 1; }
static void c_out(const uint8_t *p, uint32_t n) { assert(con + n <= sizeof(co)); memcpy(co + con, p, n); con += n; }
static void c_cc(uint16_t op, uint8_t st, const uint8_t *p, uint32_t n) {
	uint8_t e[7 + 64] = { 4, 0x0e, (uint8_t)(4 + n), 1, (uint8_t)op, (uint8_t)(op >> 8), st }; if (n) memcpy(e + 7, p, n); c_out(e, 7 + n); }
static void c_cmd(void) {
	uint16_t op = (uint16_t)(cq[1] | cq[2] << 8); static const uint8_t ver[8] = { 11, 0xcb, 0x20, 11, 0x0f, 0, 1, 0 };
	if (nops < 20000) ops[nops++] = op;
	switch (op) {
	case 0x1001: c_cc(op, 0, ver, 8); break;
	case 0x1009: c_cc(op, 0, ver, 6); break;
	case 0xfc18: c_cc(op, 0, NULL, 0); c_next = cq[6] | cq[7] << 8 | (uint32_t)cq[8] << 16 | (uint32_t)cq[9] << 24; break;
	case 0xfc4c: c_records++; c_cc(op, 0, NULL, 0); break;
	case 0xfc4e: c_patched = 1; c_cc(op, 0, NULL, 0); c_next = 115200; c_deaf = now_ns + 200000000ULL; break;
	case 0x0c03: if (c_reset_slow) c_next = 115200; c_cc(op, 0, NULL, 0); break;
	case 0x0405: { uint8_t e[7] = { 4, 0x0f, 4, 0, 1, 5, 4 }; c_out(e, 7);
		uint8_t f[14] = { 4, 3, 11, 0, 0x0b, 0, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 1, 0 }; c_out(f, 14); break; }
	default: c_cc(op, op == 0xfd48 ? 1 : 0, NULL, 0); }
}
static void c_byte(uint8_t b) {
	if (!near_(host_baud(), c_baud) || now_ns < c_deaf || (c_mute_fast && c_baud != 115200)) return;
	if (cn == 0 && b != 1 && b != 2) return;
	cq[cn++] = b;
	if (cq[0] == 1 && cn >= 4 && cn == 4U + cq[3]) { c_cmd(); cn = 0; }
	else if (cq[0] == 2 && cn >= 5 && cn == 5U + (cq[3] | cq[4] << 8)) cn = 0; }
static bool afc(void) { return reg[0x0c / 4] & 16; }
static void step(uint64_t ns) {
	static int depth;
	while (ns) {
		uint64_t d = ns < 20000 ? ns : 20000;
		static bool was; bool on = powered();
		if (on && !was) { c_baud = 115200; c_next = c_records = c_patched = 0; cn = con = 0; c_boots++; c_deaf = now_ns + 100000000ULL; }
		was = on;
		now_ns += d; ns -= d;
		double b = host_baud() * (double)d / 1e10;
		txacc += (afc() && on && c_cts_hold) ? 0 : b;
		while (txacc >= 1 && txn) { uint8_t c = txf[0]; memmove(txf, txf + 1, --txn); txacc -= 1; if (on) c_byte(c); }
		if (!txn) txacc = 0;
		if (on && con) {
			rxacc += c_baud * (double)d / 1e10;
			/* RTS: worked by the UART when its pin is, else held low */
			bool pin = ((R32(alive_, 0) >> 8) & 15) == 2; uint32_t lim = pin && afc() ? 128 : 1000;
			uint32_t k = 0;
			while (rxacc >= 1 && k < con && rxn < lim) { uint8_t c = near_(host_baud(), c_baud) ? co[k] : (uint8_t)(co[k] ^ 0x5a);
				if (rxn < 256) rxf[rxn++] = c; else { overruns++; reg[0x14 / 4] |= 1; }
				k++; rxacc -= 1; }
			if (rxn >= lim) rxacc = 0;
			memmove(co, co + k, con -= k);
		} else rxacc = 0;
		if (!con && c_next) { c_baud = c_next; c_next = 0; }
	}
	if (client && !depth) { depth = 1; client(); depth = 0; }
}
static uint32_t sim_rd(uint32_t o) {
	step(100);
	switch (o) {
	case 0x18: return (rxn & 255) | (rxn == 256 ? 256U : 0) | ((txn & 255) << 16) | (txn == 256 ? 1U << 24 : 0);
	case 0x10: return txn ? 0 : 4;
	case 0x24: { uint8_t c = rxf[0]; assert(rxn); memmove(rxf, rxf + 1, --rxn); return c; }
	case 0x14: { uint32_t v = reg[5]; reg[5] = 0; return v; }
	case 0x1c: return c_cts_hold ? 0 : 1; }
	return reg[o / 4]; }
static void sim_wr(uint32_t o, uint32_t v) {
	if (o == 0x20) { assert(txn < 256); txf[txn++] = (uint8_t)v; return; }
	if (o == 0x08) { if (v & 2) rxn = 0; if (v & 4) txn = 0; v &= ~6U; }
	reg[o / 4] = v; }
'''

TAIL = r'''
static void delay_for_interval(uint32_t n, uint64_t unit) { step(n * unit); }
/* threads: the bring-up runs at once; the reader is turned by hand */
static int nth; static int kernel_thread_start(void (*f)(void *, wait_result_t), void *a, thread_t *t) { *t = NULL; nth++;
	if (f == bt_start) f(a, 0); else assert(f == bt_reader); return 0; }
static void turn(int ms) { while (ms-- > 0) { (void)bt_uart_drain(); bt_deliver(); step(1000000); } }
static void host(const uint8_t *p, size_t n) { uint8_t b[1200]; memcpy(b, p, n); struct mb m = { b, n }; assert(bt_send(NULL, 1, NULL, &m, 0) == 0); }
static void cmd(uint16_t op) { uint8_t c[4] = { 1, (uint8_t)op, (uint8_t)(op >> 8), 0 }; host(c, 4); turn(12); }

static uint64_t ready_at; static void loads(void) { if (now_ns >= ready_at) bt_ready = true; }

int main(int argc, char **argv) {
	(void)argc; args = argv[1]; const char *t = argv[2]; void *u;
	struct sockaddr_ctl sc = { 1 };
	uint32_t n = 0, recs = 600; hcd = malloc(400000);
	memcpy(hcd, bt_hcd_pre, 11); n = 11;
	for (uint32_t i = 0; i < recs; i++) { hcd[n] = 0x4c; hcd[n + 1] = 0xfc; hcd[n + 2] = 250; memset(hcd + n + 3, (int)i, 250); n += 253; }
	hcd[n] = 0x4e; hcd[n + 1] = 0xfc; hcd[n + 2] = 4; n += 7; hcd_len = n;
	R32(cmu, 0x1000) = R32(cmu, 0x1800) = 0; R32(top_, 0x18d0) = 1;
	if (strstr(t, "gate")) R32(top_, 0x20d8) = 0; else R32(top_, 0x20d8) = 1U << 21;
	if (strstr(t, "dead")) ip0_dead = 1;
	if (strstr(t, "notop")) top_absent = 1;
	if (strstr(t, "mute")) c_mute_fast = 1;
	if (strstr(t, "back")) c_reset_slow = 1;
	if (strstr(t, "src200")) src_hz = 200000000U;
	if (strstr(t, "src800")) src_hz = 800000000U;
	if (strstr(t, "plugin")) { plug_in = VDIR; plug_aside = VNON; }
	if (strstr(t, "link")) plug_in = VLNK;
	if (strstr(t, "none")) plug_aside = VNON;
	if (strstr(t, "two")) plug_in = VDIR;
	if (strstr(t, "full")) fs_fail = 1;
	uint64_t t0 = now_ns;
	s21_bt_init();
	double took = (double)(now_ns - t0) / 1e9;
	fprintf(stderr, "%-28s %-34s %u baud, clock %u, %.1f s, records %u, power-ups %u\n", t, args, bt_speed, bt_clk_hz, took, c_records, c_boots);
	assert(bt_ready && !bt_failed && c_patched && c_records == recs && published == 1 && nth == 2);
	assert(published_at < t0 + 1000000000ULL);              /* Bluetooth is announced at once */
	bool fast = strstr(t, "slow") == NULL;
	assert(bt_speed == (fast ? 3000000U : 115200U) && c_baud == bt_speed && near_(host_baud(), bt_speed) && bt_rts == fast);
	assert(fast ? took < 6 : took > 13);
	assert(((R32(alive_, 0) >> 8) & 15) == (fast ? 2 : 1));                 /* RTS: the UART's, or a GPIO held low */
	if (!fast) assert(clk() == 26000000U && !(R32(alive_, 4) & 4));
	/* the audio plug-in: there with this kernel, and with the next one only if it is meant to stay */
	int want = strstr(args, "s21btaudio=") ? strstr(args, "s21btaudio=")[11] - '0' : -1;
	vnode_t v; int here = vnode_lookup(BT_AUDIO "/Info.plist", 0, &v, NULL) == 0, had = dev_link; dev_link = 0;
	int next = vnode_lookup(BT_AUDIO "/Info.plist", 0, &v, NULL) == 0; dev_link = had;
	bool odd = strstr(t, "none") || strstr(t, "two") || strstr(t, "full");
	if (!odd && want == 1) assert(here && !next && plug_in == VLNK && plug_aside == VDIR && dev_link == 1 && says("through the link: 0 0"));
	if (!odd && want == 2) assert(here && next && plug_in == VDIR && plug_aside == VNON && !dev_link);
	if (!odd && want == 0) assert(!here && plug_in == VNON && plug_aside == VDIR && !dev_link);
	if (want == -1 || strstr(t, "none") || strstr(t, "two")) assert(!renames && !links && !unlinks && !dev_link);
	if (strstr(t, "full")) assert(!next && plug_aside == VDIR);
	if (strstr(t, "link") && want == 1) assert(!renames && !links && !unlinks);
	if (strstr(t, "only")) return 0;

	/* bluetoothd comes */
	assert(bt_connect(NULL, &sc, &u) == 0 && bt_connect(NULL, &sc, &u) == EBUSY);
	cmd(0x0c03); turn(20);
	assert(c_reset_slow ? 1 : (ngot == 7 && got[6] == 0));
	if (c_reset_slow) return 0;
	for (int i = 0; i < 50; i++) cmd(0xfce9);
	cmd(0xfd48); cmd(0xfd48); cmd(0x0405); turn(3000);
	assert(!says(" fce9") && says("cc fd48 status 0x1") && says("connected: status, type 0 0x1"));
	char *f = strstr(klog, "cc fd48"); assert(f && !strstr(f + 1, "cc fd48"));
	assert(!strstr(klog, "aa:bb") && !strstr(klog, "AA:BB") && !strstr(klog, "aabb"));

	/* a long answer while the reader sleeps: with RTS worked by the UART nothing is lost */
	ngot = 0; uint8_t big[1005] = { 2, 0x0b, 0x20, 0xe8, 3 }; for (int i = 5; i < 1005; i++) big[i] = (uint8_t)(i * 7);
	for (int k = 0; k < 5; k++) c_out(big, sizeof(big));
	step(fast ? 30000000 : 5000000); turn(600); assert(ngot == 5 * sizeof(big));
	for (int k = 0; k < 5; k++) assert(fast ? !memcmp(got + k * 1005, big, 1005) : 1);
	if (fast) assert(overruns == 0);

	/* music: 5 s of 660 byte packets, about 330 kbit/s */
	uint64_t m0 = now_ns; big[3] = 0x94; big[4] = 2;
	for (int k = 0; k < 320; k++) { host(big, 5 + 660); turn(1); if (now_ns < m0 + (uint64_t)k * 16000000ULL) step(m0 + (uint64_t)k * 16000000ULL - now_ns); }
	double s = (double)(now_ns - m0) / 1e9; turn(5100);
	fprintf(stderr, "    5.1 s of music took %.1f s\n", s); assert(fast ? s < 5.3 : s > 10); assert(says(": ACL out "));

	/* CTS held: it goes on without */
	c_cts_hold = 1; uint64_t h0 = now_ns; host(big, 665); assert(now_ns - h0 < 1000000000ULL && says("holds CTS")); c_cts_hold = 0;

	/* bluetoothd again */
	turn(100); bt_disconnect(NULL, 1, NULL); sc.sc_unit = 2; assert(bt_connect(NULL, &sc, &u) == 0 && bt_speed == c_baud && c_boots == (fast ? 1U : c_boots));
	uint32_t boots = c_boots; bt_disconnect(NULL, 2, NULL); c_baud = 115200; assert(bt_connect(NULL, &sc, &u) == 0 && c_baud == bt_speed && boots == c_boots);

	/* a client while the controller loads, and one that finds it never does */
	bt_disconnect(NULL, 2, NULL); bt_ready = false; ready_at = now_ns + 3000000000ULL; client = loads; h0 = now_ns;
	assert(bt_connect(NULL, &sc, &u) == 0 && now_ns - h0 > 2900000000ULL && now_ns - h0 < 5000000000ULL && says(" ms for the controller: ready"));
	client = NULL;
	bt_disconnect(NULL, 2, NULL); bt_ready = false; h0 = now_ns; assert(bt_connect(NULL, &sc, &u) == EAGAIN);
	assert(now_ns - h0 > 19000000000ULL && now_ns - h0 < 24000000000ULL);
	bt_failed = true; h0 = now_ns; assert(bt_connect(NULL, &sc, &u) == ENXIO && now_ns - h0 < 1000000ULL); bt_failed = false; bt_ready = true;

	/* the empty slot */
	uint64_t base = 0x104000000ULL, lr = base + 0xf3b50;
	assert(s21_bt_null_call(0, lr) == 1 && says("empty terminate slot"));
	assert(!s21_bt_null_call(4, lr) && !s21_bt_null_call(0, lr + 4) && !s21_bt_null_call(0, 0) && !s21_bt_null_call(0, 0x4000 + 0xf3b50));
	strcpy(me, "SpringBoard"); assert(!s21_bt_null_call(0, lr)); strcpy(me, "bluetoothd");
	w_magic = 0; assert(!s21_bt_null_call(0, lr)); w_magic = 0xfeedfacf; w_bl = 0xd65f03c0; assert(!s21_bt_null_call(0, lr)); w_bl = 0x94000001;
	bt_nullcall = 0; assert(!s21_bt_null_call(0, lr));
	return 0; }
'''

with tempfile.TemporaryDirectory() as d:
    c = driver(d)
    c = re.sub(r'^#include .*$', '', c, flags=re.M)
    c = re.sub(r'^extern (vm_offset_t ml_io_map|void sweet_mali|void s21_bluetooth|int s21_bt_rename|int s21_bt_symlink|int s21_bt_unlink).*$', '', c, flags=re.M)
    for a, b in (('return *(volatile uint32_t *)(bt_uart + off);', 'return sim_rd(off);'),
                 ('*(volatile uint32_t *)(bt_uart + off) = v;', 'sim_wr(off, v);'),
                 ('__asm__ volatile ("dmb ish" ::: "memory");', '')):
        assert a in c
        c = c.replace(a, b)
    src, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
    open(src, 'w').write('#define ARM64_BOARD_CONFIG_SWEET 1\n' + HEAD + c + TAIL)
    subprocess.run([os.environ.get('CC', 'cc'), '-O1', '-g', '-w', '-Werror=implicit-function-declaration',
                    '-Werror=int-conversion', '-fsanitize=undefined', '-fno-sanitize-recover', '-o', exe, src], check=True)
    for a, name in (('sweetbt=2 s21btaudio=1', 'fast'), ('sweetbt=2', 'fast gate'), ('sweetbt=2', 'fast src200'),
                    ('sweetbt=2', 'fast src800'), ('sweetbt=2 s21btaudio=0', 'fast plugin'),
                    ('sweetbt=2 s21btaudio=1', 'fast plugin only'), ('sweetbt=2 s21btaudio=1', 'fast link only'),
                    ('sweetbt=2 s21btaudio=0', 'fast link only'), ('sweetbt=2 s21btaudio=2', 'fast link only'),
                    ('sweetbt=2 s21btaudio=2', 'fast only'), ('sweetbt=2 s21btaudio=2', 'fast plugin only'), ('sweetbt=2', 'fast link only'),
                    ('sweetbt=2 s21btaudio=1', 'fast none only'), ('sweetbt=2 s21btaudio=1', 'fast two only'),
                    ('sweetbt=2 s21btaudio=1', 'fast full only'), ('sweetbt=2', 'slow mute'),
                    ('sweetbt=2', 'slow dead'), ('sweetbt=2', 'slow notop'), ('sweetbt=2 bt_baud=115200', 'slow asked'),
                    ('sweetbt=2', 'fast back')):
        subprocess.run([exe, a, name], check=True)

PATCH = open(os.path.join(ROOT, 'xnu/patches/0256-s21-p3s-bt-fast-early-off-audio.patch')).read()
assert '+\t\t\t\tset_saved_state_pc(state, get_saved_state_lr(state));' in PATCH and '+s21_bt_rename(' in PATCH
LINK = open(os.path.join(ROOT, 'xnu/patches/0257-s21-p3s-bt-audio-plugin-link.patch')).read()
assert '+s21_bt_symlink(' in LINK and '+s21_bt_unlink(' in LINK
print('kit 129: ok')
