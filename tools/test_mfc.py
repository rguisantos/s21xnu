#!/usr/bin/env python3
"""Host test of the video codec's bring-up (patch 0260): the kernel's own source against a made-up Exynos 2100 (power
domain, clocks, hypervisor, secure monitor, codec firmware). It shows that the code does the steps in Samsung's order,
that every failure ends in a stop, and that a lower s21mfc does not reach further; not that the phone agrees.
Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')
sh = open(os.path.join(ROOT, 'xnu/patches/0260-s21-mfc.sh')).read()
src = re.search(r"<<'EOF_SWEET_SRC'\n(.*?)\nEOF_SWEET_SRC\n", sh, re.S)[1]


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
#define __unused __attribute__((unused))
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
#define VM_WIMG_WCOMB 0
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
static uint32_t arg;
static int PE_parse_boot_argn(const char *n, void *v, int s) { (void)s; assert(!strcmp(n, "s21mfc")); *(uint32_t *)v = arg; return arg != 0; }

static uint32_t mf_rd(volatile uint8_t *b, uint32_t off);
static void mf_wr(volatile uint8_t *b, uint32_t off, uint32_t v);
static uint64_t mf_hvc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4);
static uint64_t mf_smc(uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t *second);
static void mf_msleep(uint32_t ms);
'''

MODEL = r'''
static uint32_t pmu[0x1000], top[0x2000], cmu[0x2000], codec[0x4000], mmu0[0x2400], mmu1[0x2400];
static uint64_t mem[0x200000 / 8];
static int domain_on, verified, allowed, started, inited, maps;
static uint64_t slept;
/* what goes wrong */
static int no_power, bad_smc, bad_restore, bad_sig, no_ap, mute, no_init, bad_ip, stuck_mux;
static char order[64], logs[8000];

void sweet_mali_log_str(const char *s) { assert(!strncmp(s, "mfc: S21MFC", 11)); strcat(logs, s); strcat(logs, "\n"); }
static void step(char c) { size_t n = strlen(order); assert(n < 60); order[n] = c; order[n + 1] = 0; }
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
vm_offset_t ml_io_map_unmappable(vm_offset_t p, vm_size_t s, unsigned f) { (void)f; assert(p == 0xA0000000 && s == sizeof(mem)); return (vm_offset_t)mem; }
static void mf_msleep(uint32_t ms) { slept += ms; }

static uint32_t mf_rd(volatile uint8_t *b, uint32_t off)
{
	uint32_t *r = (uint32_t *)(void *)(uintptr_t)b;
	if (r == cmu || r == codec || r == mmu0 || r == mmu1) { assert(domain_on); }     /* the phone would hang here */
	return r[off / 4];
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
		for (uint32_t i = 0; i < 0x200000; i++) {
			assert(((uint8_t *)mem)[i] == (i < file_bytes ? (uint8_t)(i * 7 + 1) : 0));
		}
		step('V'); verified = !bad_sig; return bad_sig ? 0x5 : 0;
	case 0xC6000102: assert(a1 == 2 && domain_on); step('A'); allowed = !no_ap; return no_ap ? 0x9 : 0;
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

static void run(const char *name, uint32_t steps, int on, uint32_t file, const char *want, const char *say)
{
	memset(pmu, 0, sizeof(pmu)); memset(cmu, 0, sizeof(cmu)); memset(codec, 0, sizeof(codec));
	memset(mem, 0x5a, sizeof(mem));
	memset(mmu0, 0, sizeof(mmu0)); memset(mmu1, 0, sizeof(mmu1));
	mmu0[0] = 2; mmu1[0] = 3; codec[0xF800 / 4] = 5;
	domain_on = on; pmu[PMU_MFC0_STATUS / 4] = (uint32_t)on;
	verified = allowed = started = inited = maps = 0; slept = 0;
	order[0] = logs[0] = 0; file_bytes = file; arg = steps; mf_steps = 0;
	s21_mfc_start();
	if (strcmp(order, want) || !strstr(logs, say)) { printf("%s: order %s, wanted %s; no \"%s\" in\n%s", name, order, want, say, logs); exit(1); }
	assert(slept < 40000);
	assert(inited || !started);                     /* never a processor left running that did not answer */
	if (inited && !bad_ip) { assert(codec[0xF800 / 4] == 0); }
	no_power = bad_smc = bad_restore = bad_sig = no_ap = mute = no_init = bad_ip = stuck_mux = 0;
	printf("ok %s\n", name);
}

int main(void)
{
	run("off", 0, 0, 700000, "", ""); assert(maps == 0 && logs[0] == 0);
	run("unknown step", 9, 0, 700000, "", ""); assert(maps == 0);
	run("look", 1, 0, 700000, "", "every step asked for passed"); assert(maps == 2);
	run("block, domain off", 2, 0, 0, "PTS", "every step asked for passed");
	run("block, domain on", 2, 1, 0, "", "the domain was on");
	run("firmware", 3, 0, 700000, "VPTSARI", "3 PASS: the firmware runs, date 21-10-15");
	run("firmware, domain on", 3, 1, 1048576, "VARI", "3 PASS");
	run("no file", 3, 0, 0, "PTS", "no /usr/bin/mfc_fw.bin (2)"); assert(strstr(logs, "stopped"));
	run("file too long", 3, 1, 1048580, "", "is not usable: error 27");
	run("file too short", 3, 1, 4096, "", "is not usable");
	no_power = 1; run("no power", 3, 0, 700000, "VP", "does not come on");
	bad_smc = 1; run("monitor refuses", 3, 0, 700000, "VPT", "not put back");
	bad_restore = 1; run("S2MPU refuses", 3, 0, 700000, "VPTS", "not put back");
	stuck_mux = 1; run("mux stuck", 3, 1, 700000, "V", "stays busy");
	bad_sig = 1; run("bad signature", 3, 1, 700000, "V", "(refused)"); assert(strstr(logs, "stopped"));
	no_ap = 1; run("no memory for it", 3, 1, 700000, "VA", "gives the firmware no memory");
	mute = 1; run("firmware silent", 3, 1, 700000, "VARx", "does not start");
	no_init = 1; run("SYS_INIT refused", 3, 1, 700000, "VARIx", "SYS_INIT (answer 20 error 7)");
	bad_ip = 1; run("another codec", 3, 1, 700000, "VARI", "not the 1500010c expected"); assert(strstr(logs, "stopped"));
	return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    c = os.path.join(d, 't.c')
    with open(c, 'w') as f:
        f.write(HEAD + src + MODEL)
    subprocess.run([CC, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-g', '-fsanitize=address,undefined',
                    '-o', os.path.join(d, 't'), c], check=True)
    subprocess.run([os.path.join(d, 't')], check=True)
print('mfc: all passed')
