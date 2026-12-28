#!/usr/bin/env python3
"""Host test of the video codec's bring-up (patch 0260): the kernel's own source against a made-up Exynos 2100 (power
domain, clocks, hypervisor, secure monitor, codec firmware). It shows that the code does the steps in Samsung's order,
that every failure ends in a stop, that a lower s21mfc does not reach further, and that a decoded picture that is not the
right one is seen, and that the device (s21mfc=5) gives mediaserverd whole pictures only; not that the phone agrees. The made-up firmware does not decode: it checks the stream and the addresses it
is given and writes a picture made up to have the expected CRC-32. It also checks that the Scion Project's headers (0259)
are the originals. Needs a C compiler."""
import hashlib
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')
sh = open(os.path.join(ROOT, 'xnu/patches/0260-s21-mfc.sh')).read()
src = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", sh, re.S)[1]
dev_h = re.search(r"<<'EOF_SWEET_HDR'\n(.*?)EOF_SWEET_HDR\n", sh, re.S)[1]
assert dev_h == open(os.path.join(ROOT, 'userland/s21mfc/s21_mfc_dev.h')).read(), 'the kernel and the library have different s21_mfc_dev.h'

scion = open(os.path.join(ROOT, 'xnu/patches/0259-s21-mfc-scion-headers.sh')).read()
HEADERS = dict(re.findall(r"cat > bsd/dev/(\S+) <<'EOF_SCION_HDR'\n(.*?)EOF_SCION_HDR\n", scion, re.S))
# drivers/media/mfc/ of Scion-Project/scion-kernel at 00d42ed413d2683aa591f801abf581af106f48d6
ORIGINALS = {
    'hakios.mfc_check.h': '55c94e0d9dbc7b9de504d25fea73c544d8e5e59f8a645014c0627e090c9e34f2',
    'hakios.mfc_stream.h': '955d79674928bc918e0beacc95badd68409f349266fbb6f76bf1c28ca19b5161',
    'hakios.mfc_session.h': '377f5c73cbf87836ede8d05ccb05521cd97c18bd12d397012c929dd5d3af068c',
    'hakios.mfc_selftest.h': '60e909bf3f8d61503c55f0089df3ce43060a28958f8a572729af70bf00671869',
    'hakios.exynos_mfc_test.h': '0caf2f05523dae13f4fc406c48420fb5f98d30780297a4dbba7afc5ecbf2088c',
    'hakios.mfc_hevc_test.h': '09151ae07c39fbef2367eeeaca80a1fcbf2c560c851a83e2efe6cbd282c54ab4',
}
assert set(HEADERS) == set(ORIGINALS)
for name, text in HEADERS.items():
    # this one has no newline at its end in the original
    original = text[:-1] if name == 'hakios.exynos_mfc_test.h' else text
    assert hashlib.sha256(original.encode()).hexdigest() == ORIGINALS[name], name + ' is not the original'


def drop(text, head):
    """without the function that starts with `head`"""
    i = text.index(head)
    return text[:i] + text[text.index('\n}\n', i) + 3:]


src = re.sub(r'#include <[^>]*>\n', '', src)
for f in ('static inline uint32_t\nmf_rd(', 'static inline void\nmf_wr(', 'static uint64_t\nmf_hvc(', 'static uint64_t\nmf_smc(',
          'static void\nmf_msleep('):
    src = drop(src, f)
src = src.replace('__asm__ volatile ("dsb sy" : : : "memory");', '')
# the 1024 words cleared at a reset go through a plain pointer: into the model's memory, as they should

HEAD = r'''
#define ARM64_BOARD_CONFIG_SWEET 1
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
/* as the kernel has them (osfmk/libsa/string.h): a write past the member that the pointer names is a panic there, not only one past the object */
#undef memset
#undef memcpy
#undef memmove
#define memset(s, c, n) __builtin___memset_chk(s, c, n, __builtin_object_size(s, 1))
#define memcpy(d, s, n) __builtin___memcpy_chk(d, s, n, __builtin_object_size(d, 1))
#define memmove(d, s, n) __builtin___memmove_chk(d, s, n, __builtin_object_size(d, 1))
#undef __unused
#define __unused __attribute__((unused))
#undef MIN
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define KERN_SUCCESS 0
#define NULLVP NULL
#define FREAD 1
#undef O_NOFOLLOW
#define O_NOFOLLOW 0
#define UIO_READ 0
#define UIO_SYSSPACE 0
#define IO_NOAUTH 0
#define EFBIG_ 27
#include <errno.h>
#define Z_WAITOK 0
#define Z_ZERO 0
#define VM_WIMG_WCOMB 1
#define VM_WIMG_COPYBACK 2
#include <stddef.h>
#include <sys/ioctl.h>
#ifdef __linux__
#include <sys/sysmacros.h>
#endif
#define MAXCOMLEN 16
typedef void *proc_t; typedef uint64_t user_addr_t; typedef char *caddr_t_k;
typedef struct { int held; } lck_mtx_t;
#define LCK_GRP_ATTR_NULL 0
#define LCK_ATTR_NULL 0
static lck_mtx_t the_lock;
static void *lck_grp_alloc_init(const char *n, int a) { (void)n; (void)a; return 0; }
static lck_mtx_t *lck_mtx_alloc_init(void *g, int a) { (void)g; (void)a; return &the_lock; }
static void lck_mtx_lock(lck_mtx_t *l) { assert(!l->held); l->held = 1; }
static void lck_mtx_unlock(lck_mtx_t *l) { assert(l->held); l->held = 0; }
struct cdevsw { int (*d_open)(dev_t, int, int, proc_t); int (*d_close)(dev_t, int, int, proc_t); int d_read, d_write;
	int (*d_ioctl)(dev_t, u_long, caddr_t, int, proc_t); int d_stop, d_reset; void *d_ttys;
	int d_select, d_mmap, d_strategy, d_reserved_1, d_reserved_2, d_type; };
enum { eno_rdwrt, eno_stop, eno_reset, eno_select, eno_mmap, eno_strat, eno_getc, eno_putc, DEVFS_CHAR, UID_ROOT, GID_WHEEL };
static const struct cdevsw *node;
static int cdevsw_add(int i, const struct cdevsw *d) { (void)i; node = d; return 3; }
static void *devfs_make_node(dev_t d, int a, int b, int c, int mode, const char *n) { (void)d; (void)a; (void)b; (void)c;
	assert(mode == 0666 && !strcmp(n, "s21-mfc")); return &node; }
static const char *who = "mediaserverd"; static int uid = 501;
static void *kauth_cred_get(void) { return 0; }
#define kauth_cred_getuid(c) ((void)(c), uid)
static void proc_selfname(char *b, int n) { snprintf(b, (size_t)n, "%s", who); }
static uint64_t mach_absolute_time(void) { static uint64_t t; return t += 1000; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t; }
#define NOWHERE 0xbad000ULL
static int copyin(user_addr_t from, void *to, size_t n) { if (from == NOWHERE) { return EFAULT; } memcpy(to, (void *)(uintptr_t)from, n); return 0; }
static int copyout(const void *from, user_addr_t to, size_t n) { if (to == NOWHERE) { return EFAULT; } memcpy((void *)(uintptr_t)to, from, n); return 0; }
typedef uintptr_t vm_offset_t; typedef size_t vm_size_t; typedef int wait_result_t; typedef void *thread_t;
typedef void *vnode_t; typedef void *vfs_context_t; typedef char *caddr_t_;
static vnode_t rootvnode = (vnode_t)1;
static void *kalloc_data(size_t n, int f) { (void)f; return calloc(1, n); }
static void kfree_data(void *p, size_t n) { (void)n; free(p); }
static vfs_context_t vfs_context_kernel(void) { return 0; }
#define vfs_context_ucred(c) 0
#define vfs_context_proc(c) 0
static uint32_t file_bytes;
static int vnode_open(const char *p, int a, int b, int c, vnode_t *v, vfs_context_t x) { (void)a; (void)b; (void)c; (void)x;
	assert(!strcmp(p, "/usr/bin/mfc_fw.bin")); *v = (vnode_t)1; return file_bytes ? 0 : ENOENT; }
static void vnode_close(vnode_t v, int f, vfs_context_t x) { (void)v; (void)f; (void)x; }
static int vn_rdwr(int rw, vnode_t v, char *to, int n, off_t at, int a, int b, int c, int *resid, int d) {
	(void)rw; (void)v; (void)a; (void)b; (void)c; (void)d;
	int left = at < file_bytes ? (int)(file_bytes - at) : 0, got = MIN(left, n);
	for (int i = 0; i < got; i++) { to[i] = (char)((at + i) * 7 + 1); }
	*resid = n - got; return 0; }
static int kernel_thread_start(void (*f)(void *, wait_result_t), void *a, thread_t *t) { *t = 0; f(a, 0); return 0; }
static void thread_deallocate(thread_t t) { (void)t; }
static uint32_t arg, window_arg;
static int PE_parse_boot_argn(const char *n, void *v, int s) { (void)s;
	if (!strcmp(n, "s21mfcwin")) { *(uint32_t *)v = window_arg; return window_arg != 0; }
	assert(!strcmp(n, "s21mfc")); *(uint32_t *)v = arg; return arg != 0; }

static uint32_t crc_table(uint32_t i) { for (int k = 0; k < 8; k++) { i = (i & 1) ? 0xEDB88320u ^ (i >> 1) : i >> 1; } return i; }
static uint32_t crc32(uint32_t crc, const void *b, size_t n) {
	const uint8_t *p = b;
	static uint32_t t[256];
	if (t[1] == 0) { for (uint32_t i = 0; i < 256; i++) { t[i] = crc_table(i); } }
	for (crc = ~crc; n > 0; n--) { crc = t[(crc ^ *p++) & 0xff] ^ (crc >> 8); }
	return ~crc; }

static uint32_t mf_rd(volatile uint8_t *b, uint32_t off);
static void mf_wr(volatile uint8_t *b, uint32_t off, uint32_t v);
static uint64_t mf_hvc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4);
static uint64_t mf_smc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t *second);
static void mf_msleep(uint32_t ms);
'''

MODEL = r'''
static uint32_t pmu[0x1000], top[0x2000], cmu[0x2000], codec[0x4000], mmu0[0x2400], mmu1[0x2400];
static uint64_t mem[0x8000000 / 8];
/* the processor's cached view of the pictures: what it last loaded, and what it loaded it as */
static uint8_t cache[0x6000000], loaded[0x6000000];
void FlushPoC_DcacheRegion(vm_offset_t va, size_t n)
{
	size_t i = (size_t)((uint8_t *)va - cache);
	assert(i + n <= sizeof(cache));
	for (; n > 0; n--, i++) {
		uint8_t *ram = (uint8_t *)mem + 0x2000000 + i;
		if (cache[i] != loaded[i]) { *ram = cache[i]; }
		cache[i] = loaded[i] = *ram;
	}
}
static uint32_t window_pieces;
static int no_window;
static void while_waiting(void);
static int domain_on, verified, allowed, started, inited, maps;
static uint64_t slept;
/* what goes wrong */
static int no_power, bad_smc, bad_restore, bad_sig, no_ap, mute, no_init, bad_ip, stuck_mux, bad_header, bad_picture, hang, busy, bad_close;
static int opened, playing, frame, frames_total, flagged;
static uint32_t kept[2], kept_slot;
static char order[512], logs[64000];

void sweet_mali_log_str(const char *s) { assert(!strncmp(s, "mfc: S21MFC", 11)); strcat(logs, s); strcat(logs, "\n"); }
static void step(char c) { size_t n = strlen(order); assert(n < 500); order[n] = c; order[n + 1] = 0; }
vm_offset_t ml_io_map(vm_offset_t p, vm_size_t s) { maps++;
	switch (p) {
	case MF_PMU: assert(s <= sizeof(pmu)); return (vm_offset_t)pmu;
	case MF_CMU_TOP: assert(s <= sizeof(top)); return (vm_offset_t)top;
	case MF_CMU: assert(s <= sizeof(cmu)); return (vm_offset_t)cmu;
	case MF_REGS: assert(s <= sizeof(codec)); return (vm_offset_t)codec;
	case MF_MMU0: assert(s <= sizeof(mmu0)); return (vm_offset_t)mmu0;
	case MF_MMU1: assert(s <= sizeof(mmu1)); return (vm_offset_t)mmu1;
	}
	abort(); }
vm_offset_t ml_io_map_unmappable(vm_offset_t p, vm_size_t s, unsigned f) {
	if (p == 0xA0000000) { assert(s == 0x2000000 && f == VM_WIMG_WCOMB); return (vm_offset_t)mem; }
	assert(p == 0xA2000000 && s == sizeof(cache) && f == VM_WIMG_COPYBACK); return (vm_offset_t)cache; }
static void mf_msleep(uint32_t ms) { slept += ms; if (ms == 25000) { while_waiting(); } }

static uint32_t mf_rd(volatile uint8_t *b, uint32_t off)
{
	uint32_t *r = (uint32_t *)(void *)(uintptr_t)b;
	if (r == cmu || r == codec || r == mmu0 || r == mmu1) { assert(domain_on); }     /* the phone would hang here */
	return r[off / 4];
}
static uint8_t *at(uint32_t a, uint32_t bytes) { assert(a >= 0xA0200000 && (uint64_t)a + bytes <= 0xA8000000 && (a >= 0xA2000000 || a + bytes <= 0xA2000000)); return (uint8_t *)mem + (a - 0xA0000000); }
static void answer(uint32_t a);
#define C(o) codec[(o) / 4]
static void given(uint32_t from, uint32_t bytes)
{
	const struct mfc_selftest t = mfc_selftest_of((uint32_t)playing);
	assert(C(MFC_R_D_STREAM_SIZE) == bytes && C(MFC_R_D_CPB_OFFSET) == 0 && C(MFC_R_INSTANCE_ID) == 3);
	assert(!memcmp(at(C(MFC_R_D_CPB_ADDR), C(MFC_R_D_CPB_SIZE)), t.stream + from, bytes));
}
/* a picture whose CRC-32 is `want`: noise, its last four bytes solved for */
static void picture(uint8_t *y, uint8_t *uv, uint32_t want)
{
	uint32_t c, x = ~want;
	for (int i = 0; i < 176 * 144; i++) { y[i] = (uint8_t)rand(); }
	for (int i = 0; i < 176 * 72; i++) { uv[i] = (uint8_t)rand(); }
	c = ~crc32(crc32(0, y, 176 * 144), uv, 176 * 72 - 4);
	for (int k = 0; k < 4; k++) {
		uint32_t j = 0;
		while (crc_table(j) >> 24 != x >> 24) { j++; }
		x = ((x ^ crc_table(j)) << 8) | j;
	}
	x ^= c;
	memcpy(uv + 176 * 72 - 4, &x, 4);
}
static void session(uint32_t cmd)
{
	assert(inited);
	switch (cmd) {
	case MFC_H2R_OPEN_INSTANCE:
		assert(!opened);
		playing = C(MFC_R_CODEC_TYPE) == 17;
		assert(playing || C(MFC_R_CODEC_TYPE) == 0);
		assert(C(MFC_R_CONTEXT_MEM_SIZE) == 0x200000);
		for (uint32_t i = 0; i < 0x200000; i++) { assert(at(C(MFC_R_CONTEXT_MEM_ADDR), 0x200000)[i] == 0); }
		opened = 1; frame = 0; kept[0] = kept[1] = 0; C(MFC_R_RET_INSTANCE_ID) = 3; step('O'); answer(2); break;
	case MFC_H2R_SEQ_HEADER:
		given(0, mfc_selftest_header_bytes((uint32_t)playing)); step('H');
		if (bad_header) { C(R_ERROR_CODE) = 0x21; answer(32); break; }
		C(MFC_R_D_DISPLAY_WIDTH) = 176; C(MFC_R_D_DISPLAY_HEIGHT) = 144;
		C(MFC_R_D_MIN_FIRST_PLANE) = 176 * 144 + 64; C(MFC_R_D_MIN_SECOND_PLANE) = 176 * 72 + 64;
		C(MFC_R_D_MIN_NUM_DPB) = 2; C(MFC_R_D_MIN_NUM_MV) = 3; C(MFC_R_D_MIN_SCRATCH) = 300001;
		answer(3); if (busy) { C(R_FW_STATUS) = 0; } break;
	case MFC_H2R_INIT_BUFFERS:
		assert(C(MFC_R_D_FIRST_STRIDE) == 176 && C(MFC_R_D_SECOND_STRIDE) == 176 && C(MFC_R_D_NUM_MV) == 3);
		(void)at(C(MFC_R_D_SCRATCH_ADDR), C(MFC_R_D_SCRATCH_SIZE)); assert(C(MFC_R_D_SCRATCH_SIZE) >= 300001);
		for (uint32_t i = 0; i < 3; i++) { (void)at(C(MFC_R_D_MV0 + 4 * i), C(MFC_R_D_MV_SIZE)); }
		step('B'); answer(4); break;
	case MFC_H2R_NAL_START: {
		const struct mfc_selftest t = mfc_selftest_of((uint32_t)playing);
		uint32_t slot = 0, y, uv;
		assert(frame < 6);
		given(t.units[frame], t.units[frame + 1] - t.units[frame]);
		while (C(MFC_R_D_DYNAMIC_LOWER) != 1u << slot) { slot++; assert(slot < 32); }
		y = C(MFC_R_D_FIRST_DPB0 + 4 * slot); uv = C(MFC_R_D_SECOND_DPB0 + 4 * slot);
		assert(y >= 0xA2000000 && uv >= y + C(MFC_R_D_FIRST_SIZE));
		(void)at(uv, C(MFC_R_D_SECOND_SIZE));
		step('F'); frames_total++;
		if (hang && frame == 2) { C(R_FW_STATUS) = 0; break; }
		picture(at(y, 176 * 144), at(uv, 176 * 72), t.crc[frame]);
		if (bad_picture && frame == 4) { at(y, 1000)[999] ^= 1; }
		C(MFC_R_D_DECODED_STATUS) = 1; C(MFC_R_D_DECODED_FIRST) = y; C(MFC_R_D_DISPLAY_STATUS) = 1;
		C(MFC_R_D_DISPLAY_FIRST) = y; C(MFC_R_D_DISPLAY_SECOND) = uv; C(MFC_R_D_RET_TAG_TOP) = C(MFC_R_D_PICTURE_TAG);
		/* the firmware keeps this picture and the one before: neither may be given again */
		assert(y != kept[0] && y != kept[1]);
		C(MFC_R_D_USED_LOWER) = 1u << slot | (frame > 0 ? 1u << kept_slot : 0);
		kept[1] = kept[0]; kept[0] = y; kept_slot = slot;
		if (flagged && frame == 1) { C(R_ERROR_CODE) = 0x45; }
		frame++; answer(13); break; }
	case MFC_H2R_CLOSE_INSTANCE:
		assert(opened && C(MFC_R_INSTANCE_ID) == 3);
		step('C'); if (bad_close) { answer(32); break; }
		opened = 0; answer(6); break;
	default: abort();
	}
}
static void answer(uint32_t a) { codec[R_R2H_CMD / 4] = a; codec[R_R2H_INT / 4] = 1; codec[R_FW_STATUS / 4] = 1; }
static void mf_wr(volatile uint8_t *b, uint32_t off, uint32_t v)
{
	uint32_t *r = (uint32_t *)(void *)(uintptr_t)b;
	assert(r != top);                               /* CMU_TOP is only read */
	if (r == cmu || r == codec || r == mmu0 || r == mmu1) { assert(domain_on); }
	r[off / 4] = v;
	if (r == pmu) {
		assert(off == PMU_MFC0_CONF && (v & 1));
		step('P');
		if (!no_power) { domain_on = 1; pmu[PMU_MFC0_STATUS / 4] = 1; }
	} else if (r == cmu && off == CMU_USER_MUX && stuck_mux) {
		r[off / 4] |= 1u << 16;
	} else if (r == codec) {
		if (off == R_RISC_ON && v == 1) {
			assert(verified && allowed && codec[R_RISC_BASE / 4] == 0xA0000000 && codec[R_RESET / 4] == 0);
			assert(!(mmu0[0] & 3) && !(mmu1[0] & 3));
			step('R'); started = 1;
			if (!mute) { answer(12); }
		} else if (off == R_RISC_ON) {
			step('x'); started = 0;
		} else if (off == R_H2R_CMD && v != 0) {
			assert(codec[R_FW_STATUS / 4] & 1);     /* no command to a firmware that takes none */
		} else if (off == R_H2R_INT && v == 1 && codec[R_H2R_CMD / 4] != 1) {
			codec[R_ERROR_CODE / 4] = 0;
			session(codec[R_H2R_CMD / 4]);
		} else if (off == R_H2R_INT && v == 1) {
			assert(started && codec[R_H2R_CMD / 4] == 1 && codec[R_CTX_ADDR / 4] == 0xA0100000 && codec[R_CTX_SIZE / 4] == 0x8000);
			step('I');
			codec[R_FW_VERSION / 4] = 0x4e211015;
			codec[R_MFC_VERSION / 4] = bad_ip ? 0x1500010d : 0x1500010c;
			if (no_init) { codec[R_ERROR_CODE / 4] = 7; answer(32); } else { inited = 1; answer(1); }
		}
	}
}
static uint64_t mf_hvc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4)
{
	switch (f) {
	case 0xC6000110:
		assert(a1 == 2 && a2 == 0xA0000000 && a3 == file_bytes && a4 == 0x100000);
		assert(domain_on);
		for (uint32_t i = 0; i < 0x400000; i++) {
			assert(((uint8_t *)mem)[i] == (i >= 0x200000 ? 0x5a : i < file_bytes ? (uint8_t)(i * 7 + 1) : 0));
		}
		step('V'); verified = !bad_sig; return bad_sig ? 0x5 : 0;
	case 0xC6000102: assert(a1 == 2 && domain_on); step('A'); allowed = !no_ap; return no_ap ? 0x9 : 0;
	case 0xC6000100: assert(a1 == 2 && verified && allowed && !started && a2 == 0xA0200000 + window_pieces * 0x8000ULL && a3 == 0x8000 && a4 == 3);
		window_pieces++; return no_window ? 0x2003 : 0;
	case 0xC6000109: return 1u << 14;
	case 0xC6000108: assert(a1 == 1 && a2 == 14 && domain_on); step('S'); return bad_restore ? 0x77 : 0;
	}
	abort();
}
static uint64_t mf_smc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t *second)
{
	assert(f == 0x82000410 && a1 == 1 && a2 == 0x18610204 && a3 == 2 && domain_on);
	step('T'); *second = 14; return bad_smc ? 1 : 0;
}

static void while_waiting(void) { if (node != NULL) { assert(node->d_open(0, 0, 0, 0) == ENXIO); } }

static int start(struct s21_mfc_open *o, uint32_t codec)
{
	const struct mfc_selftest t = mfc_selftest_of(codec);
	*o = (struct s21_mfc_open){ .abi = S21_MFC_ABI, .codec = codec, .header = (uintptr_t)t.stream, .header_bytes = mfc_selftest_header_bytes(codec) };
	return node->d_ioctl(0, S21_MFC_OPEN, (caddr_t)o, 0, 0);
}
static uint8_t y_out[200 * 144 + 1], uv_out[190 * 72 + 1];
static struct s21_mfc_decode unit;
static int decode(uint32_t codec, uint32_t i)
{
	const struct mfc_selftest t = mfc_selftest_of(codec);
	memset(y_out, 0xee, sizeof(y_out)); memset(uv_out, 0xee, sizeof(uv_out));
	unit = (struct s21_mfc_decode){ .stream = (uintptr_t)(t.stream + t.units[i]), .bytes = t.units[i + 1] - t.units[i], .y = (uintptr_t)y_out, .uv = (uintptr_t)uv_out,
		.y_stride = 200, .uv_stride = 190, .tag = 7000 + i, .flags = i == 0 ? S21_MFC_SYNC : 0 };
	return node->d_ioctl(0, S21_MFC_DECODE, (caddr_t)&unit, 0, 0);
}
/* the picture as the client has it, by its CRC-32; nothing written beside it */
static int right_picture(uint32_t codec, uint32_t i)
{
	uint32_t crc = 0;
	for (int r = 0; r < 144; r++) { crc = crc32(crc, y_out + r * 200, 176); for (int c = 176; c < 200; c++) { assert(y_out[r * 200 + c] == 0xee); } }
	for (int r = 0; r < 72; r++) { crc = crc32(crc, uv_out + r * 190, 176); for (int c = 176; c < 190; c++) { assert(uv_out[r * 190 + c] == 0xee); } }
	assert(y_out[200 * 144] == 0xee && uv_out[190 * 72] == 0xee);
	return crc == mfc_selftest_of(codec).crc[i];
}
static int untouched(void) { for (size_t i = 0; i < sizeof(y_out); i++) { if (y_out[i] != 0xee) { return 0; } } return 1; }

static void device(void)
{
	struct s21_mfc_open o;
	uint32_t room;

	who = "SpringBoard"; assert(node->d_open(0, 0, 0, 0) == EPERM); uid = 0; assert(node->d_open(0, 0, 0, 0) == 0); assert(node->d_close(0, 0, 0, 0) == 0);
	who = "mediaserverd"; uid = 501;
	assert(node->d_open(0, 0, 0, 0) == 0); assert(node->d_open(0, 0, 0, 0) == EBUSY);
	assert(decode(0, 0) == ENXIO); assert(node->d_ioctl(0, 1, 0, 0, 0) == ENOTTY);
	for (uint32_t codec = 0; codec < 2; codec++) {          /* the second without closing the first */
		assert(start(&o, codec) == 0 && o.verdict == 0 && o.width == 176 && o.height == 144 && o.pictures > 4);
		for (uint32_t i = 0; i < 6; i++) {
			assert(decode(codec, i) == 0 && unit.shown && !unit.shown_damaged && unit.shown_tag == 7000 + i);
			assert(right_picture(codec, i));
		}
	}
	room = o.stream_room;
	assert(strstr(logs, "session 1 ends: 6 units in, 6 pictures out, 0 dropped, 0 errors") && opened);
	printf("ok device: two sessions\n");
	/* a flagged picture and all that lean on it are not given; a new session is clean */
	flagged = 1; assert(start(&o, 0) == 0);
	assert(decode(0, 0) == 0 && right_picture(0, 0));
	for (uint32_t i = 1; i < 6; i++) { assert(decode(0, i) == 0 && unit.shown && unit.shown_damaged && untouched()); }
	flagged = 0; assert(start(&o, 0) == 0 && decode(0, 0) == 0 && right_picture(0, 0));
	/* an access unit that is not whole */
	unit.bytes = room + 1; assert(node->d_ioctl(0, S21_MFC_DECODE, (caddr_t)&unit, 0, 0) == EFBIG);
	assert(decode(0, 1) == 0 && unit.shown_damaged && untouched());
	printf("ok device: no broken picture is given\n");
	/* arguments */
	o.abi = 1; assert(node->d_ioctl(0, S21_MFC_OPEN, (caddr_t)&o, 0, 0) == EINVAL); assert(start(&o, 2) == EINVAL);
	o.codec = 0; o.header_bytes = 4097; assert(node->d_ioctl(0, S21_MFC_OPEN, (caddr_t)&o, 0, 0) == EINVAL);
	o.header_bytes = 40; o.header = NOWHERE; assert(node->d_ioctl(0, S21_MFC_OPEN, (caddr_t)&o, 0, 0) == EFAULT);
	assert(start(&o, 0) == 0); assert(decode(0, 0) == 0);
	unit.y_stride = 100; assert(node->d_ioctl(0, S21_MFC_DECODE, (caddr_t)&unit, 0, 0) == EINVAL);
	assert(start(&o, 0) == 0); unit.y_stride = 200; unit.y = NOWHERE; assert(node->d_ioctl(0, S21_MFC_DECODE, (caddr_t)&unit, 0, 0) == EFAULT);
	assert(!opened && decode(0, 1) == ENXIO);
	bad_header = 1; assert(start(&o, 0) == EBADMSG && !opened); bad_header = 0;
	assert(start(&o, 1) == 0 && node->d_close(0, 0, 0, 0) == 0 && !opened);
	printf("ok device: arguments\n");
	/* the block stops answering in the middle: it is given to nobody again */
	assert(node->d_open(0, 0, 0, 0) == 0 && start(&o, 0) == 0 && decode(0, 0) == 0 && decode(0, 1) == 0);
	hang = 1; assert(decode(0, 2) == EIO && !started); hang = 0;
	assert(decode(0, 3) == EIO && start(&o, 0) == EIO && node->d_close(0, 0, 0, 0) == 0 && node->d_open(0, 0, 0, 0) == ENXIO);
	assert(strstr(logs, "5 FAIL: the firmware is not understood"));
	printf("ok device: a block that stops answering\n");
	opened = 0;
}

static void run(const char *name, uint32_t steps, int on, uint32_t file, const char *want, const char *say)
{
	memset(pmu, 0, sizeof(pmu)); memset(cmu, 0, sizeof(cmu)); memset(codec, 0, sizeof(codec));
	memset(mem, 0x5a, 0x3000000); memset(cache, 0x5a, 0x1000000); memset(loaded, 0x5a, 0x1000000);
	mf_ready = mf_right[0] = mf_right[1] = false; node = NULL; window_pieces = 0; mf_sessions = 0; memset(&mf_user, 0, sizeof(mf_user));
	mf_mem = mf_pics = NULL;
	memset(mmu0, 0, sizeof(mmu0)); memset(mmu1, 0, sizeof(mmu1));
	mmu0[0] = 2; mmu1[0] = 3; codec[0xF800 / 4] = 5;
	domain_on = on; pmu[PMU_MFC0_STATUS / 4] = (uint32_t)on;
	verified = allowed = started = inited = maps = opened = frames_total = 0; slept = 0;
	order[0] = logs[0] = 0; file_bytes = file; arg = steps; mf_steps = 0;
	s21_mfc_start();
	if (strcmp(order, want) || !strstr(logs, say)) { printf("%s: order %s, wanted %s; no \"%s\" in\n%s", name, order, want, say, logs); exit(1); }
	assert(slept < 45000);
	assert(inited || !started);                     /* never a processor left running that did not answer */
	if (inited && !bad_ip) { assert(codec[0xF800 / 4] == 0); }
	no_power = bad_smc = bad_restore = bad_sig = no_ap = mute = no_init = bad_ip = stuck_mux = bad_header = bad_picture = hang = busy = bad_close = no_window = 0; window_arg = 0;
	printf("ok %s\n", name);
}

int main(void)
{
	run("off", 0, 0, 700000, "", ""); assert(maps == 0 && logs[0] == 0);
	run("unknown step", 9, 0, 700000, "", ""); assert(maps == 0);
	run("look", 1, 0, 700000, "", "every step asked for passed"); assert(maps == 2);
	run("block, domain off", 2, 0, 0, "PTS", "every step asked for passed");
	run("block, domain on", 2, 1, 0, "", "the domain was on");
	run("firmware", 3, 0, 700000, "PTSVARI", "3 PASS: the firmware runs, date 21-10-15"); assert(window_pieces == 0);
	run("firmware, domain on", 3, 1, 1048576, "VARI", "3 PASS");
	run("no file", 3, 0, 0, "PTS", "no /usr/bin/mfc_fw.bin (2)"); assert(strstr(logs, "stopped"));
	run("file too long", 3, 1, 1048580, "", "is not usable: error 27");
	run("file too short", 3, 1, 4096, "", "is not usable");
	no_power = 1; run("no power", 3, 0, 700000, "P", "does not come on");
	bad_smc = 1; run("monitor refuses", 3, 0, 700000, "PT", "not put back");
	bad_restore = 1; run("S2MPU refuses", 3, 0, 700000, "PTS", "not put back");
	stuck_mux = 1; run("mux stuck", 3, 1, 700000, "", "stays busy");
	bad_sig = 1; run("bad signature", 3, 1, 700000, "V", "(refused)"); assert(strstr(logs, "stopped"));
	no_ap = 1; run("no memory for it", 3, 1, 700000, "VA", "gives the firmware no memory");
	window_arg = 1; run("window asked for", 3, 1, 700000, "VARI", "opens the session's memory"); assert(window_pieces == 0x7E00000 / 0x8000);
	window_arg = no_window = 1; run("window refused", 3, 1, 700000, "VARI", "refuses to open memory to the codec: 2003 at a0200000"); assert(window_pieces == 1);
	mute = 1; run("firmware silent", 3, 1, 700000, "VARx", "does not start");
	no_init = 1; run("SYS_INIT refused", 3, 1, 700000, "VARIx", "SYS_INIT (answer 20 error 7)");
	bad_ip = 1; run("another codec", 3, 1, 700000, "VARI", "not the 1500010c expected"); assert(strstr(logs, "stopped"));
#define VIDEO "OHBFFFFFFC"
	run("two videos", 4, 0, 700000, "PTSVARI" VIDEO VIDEO, "HEVC PASS: 6 of 6");
	assert(strstr(logs, "H.264 PASS: 6 of 6") && strstr(logs, "every step asked for passed") && started && !strstr(logs, "WRONG"));
	assert(node == NULL && !mf_ready);
	bad_picture = 1; run("a wrong picture", 4, 1, 700000, "VARI" VIDEO VIDEO, "H.264 FAIL: 5 of 6"); assert(strstr(logs, "WRONG") && strstr(logs, "stopped;"));
	bad_header = 1; run("header refused", 4, 1, 700000, "VARIOHCOHC", "H.264 stopped at SEQ_HEADER"); assert(!strstr(logs, "PASS: 6"));
	hang = 1; run("a frame never comes", 4, 1, 700000, "VARIOHBFFFx", "4 FAIL: the firmware is not understood any more"); assert(!started);
	busy = 1; run("takes no command", 4, 1, 700000, "VARIOHx", "H.264 stopped at INIT_BUFFERS"); assert(!started);
	bad_close = 1; run("close refused", 4, 1, 700000, "VARI" VIDEO "x", "H.264 FAIL: 6 of 6"); assert(!started);
	no_ap = 1; run("step 4 without step 3", 4, 1, 700000, "VA", "stopped"); assert(frames_total == 0);

	/* the device */
#define READY "VARI" VIDEO VIDEO
	run("device", 5, 1, 700000, READY, "/dev/s21-mfc ready: H.264 HEVC"); assert(node != NULL);
	device();
	bad_sig = 1; run("device without a block", 5, 1, 700000, "V", "stopped"); assert(node->d_open(0, 0, 0, 0) == ENXIO);
	no_power = 1; run("device without power", 5, 0, 700000, "P", "stopped"); assert(node->d_open(0, 0, 0, 0) == ENXIO);
	bad_picture = 1; run("device after a wrong picture", 5, 1, 700000, READY, "H.264 FAIL: 5 of 6"); assert(node->d_open(0, 0, 0, 0) == ENXIO);
	mf_right[1] = true; mf_ready = true;            /* HEVC alone */
	struct s21_mfc_open o; assert(node->d_open(0, 0, 0, 0) == 0 && start(&o, 0) == 0 && o.verdict == S21_MFC_LEAVE_CODEC && !opened);
	assert(start(&o, 1) == 0 && o.verdict == 0 && opened); assert(node->d_close(0, 0, 0, 0) == 0 && !opened);
	printf("ok a codec that failed is not offered\n");
	return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    c = os.path.join(d, 't.c')
    for name, text in HEADERS.items():
        with open(os.path.join(d, name), 'w') as f:
            f.write(text)
    with open(os.path.join(d, 's21_mfc_dev.h'), 'w') as f:
        f.write(dev_h.replace('#include <sys/ioccom.h>', '#include <sys/ioctl.h>'))
    with open(c, 'w') as f:
        f.write(HEAD + src + MODEL)
    subprocess.run([CC, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unknown-pragmas', '-g', '-fsanitize=address,undefined',
                    '-o', os.path.join(d, 't'), c], check=True)
    subprocess.run([os.path.join(d, 't')], check=True)
print('mfc: all passed')
