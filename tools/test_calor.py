#!/usr/bin/env python3
"""Heat kit host tests (patch 0280): the scheduler half (osfmk/kern/s21_cool.c, whole file) against a made-up clutch
scheduler, and the load governor's clocks. Both come from the patch's own text. Needs a C compiler."""
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.environ.get('CC', 'cc')
PATCH = open(os.path.join(ROOT, 'xnu/patches/0280-s21-heat.patch')).read()


def new_side(path):
    """The lines of one file as the patch leaves them, hunk after hunk."""
    part = re.search(r'^\+\+\+ b/%s\n(.*?)(?=^diff --git|\Z)' % re.escape(path), PATCH, re.S | re.M)[1]
    return ''.join(l[1:] for l in part.splitlines(True) if l[0] in ' +')


def run(src, name):
    with tempfile.TemporaryDirectory() as d:
        c, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
        with open(c, 'w') as f:
            f.write(src)
        subprocess.run([CC, '-pthread', '-std=gnu11', '-Wall', '-Wno-unused-function', '-Wno-unused-variable', '-Wno-format', '-O1', '-o', exe, c], check=True)
        r = subprocess.run([exe], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit('%s: %s' % (name, r.stderr))
        print(r.stdout.strip())


# ---- 1. the scheduler half ----
cool = new_side('osfmk/kern/s21_cool.c')
cool = re.sub(r'^#include .*\n', '', cool, flags=re.M)
head = re.sub(r'^#include .*\n', '', new_side('osfmk/kern/s21_cool.h'), flags=re.M)

SCHED = r'''
#define ARM64_BOARD_CONFIG_SWEET 1
#define MACH_KERNEL_PRIVATE 1
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
typedef struct task { int id; uint64_t all_image_info_addr; struct thread *threads; } *task_t;
typedef struct processor { int cpu_id, state, bound; bool rec; struct thread *run; } *processor_t;
typedef int sched_bucket_t;
typedef struct thread { task_t task; processor_t bound_processor, runq, last_processor; int state, sched_mode, sched_pri, base_pri, th_sched_bucket;
	struct thread *next; uint64_t pc, lr, fp; } *thread_t;
typedef void *vm_map_t; typedef uint64_t vm_map_address_t; typedef int kern_return_t; struct arm_saved_state { uint64_t pc, lr, fp; };
enum { PROCESSOR_OFF_LINE, PROCESSOR_IDLE = 4, PROCESSOR_DISPATCHING, PROCESSOR_RUNNING };
enum { TH_MODE_REALTIME = 1, TH_MODE_FIXED, TH_MODE_TIMESHARE };
enum { TH_WAIT = 1, TH_RUN = 4, TH_IDLE = 0x80 };
#define BASEPRI_UTILITY 20
#define BASEPRI_DEFAULT 31
#define BASEPRI_USER_INITIATED 37
#define PROCESSOR_NULL ((processor_t)0)
#define KERN_SUCCESS 0
#define VM_MAP_NULL ((vm_map_t)0)
#define Z_WAITOK 0
#define Z_ZERO 0
#define relaxed 0
#define os_atomic_load(p, o) atomic_load_explicit(p, memory_order_relaxed)
#define os_atomic_store(p, v, o) atomic_store_explicit(p, v, memory_order_relaxed)
#define os_atomic_inc(p, o) atomic_fetch_add_explicit(p, 1, memory_order_relaxed)
#include <stdatomic.h>
#define SCHED(f) s_##f
#define queue_iterate(h, e, t, f) for (e = *(h); e; e = e->next)
static struct task tasks[6];
#define kernel_task (&tasks[0])
static struct processor cpus[8]; static processor_t processor_array[8];
static long bucket_count[8]; static uint32_t rec = 0xf0; static int rec_calls;
unsigned int real_ncpus = 8;
#define NSEC_PER_MSEC 1000000ULL
#define THREAD_CONTINUE_NULL 0
#define TASK_POLICY_RESOURCE_ATTRIBUTE_THROTTLE 1
static processor_t bound_to; static unsigned capped_at;
static processor_t thread_bind(processor_t p) { bound_to = p; return p; }
static int thread_block(int c) { return c; }
static int proc_set_task_ruse_cpu(task_t t, uint16_t policy, uint8_t pct, uint64_t interval, uint64_t deadline, int ent) {
	assert(policy == 1 && interval == 50000000 && deadline == 0 && ent == 0); capped_at = pct; return 0; }
static int s_processor_bound_count(processor_t p) { return p->bound; }
static task_t get_threadtask(thread_t t) { return t->task; }
static void sched_clutch_thread_run_bucket_incr(thread_t t, int b) { if (!t->bound_processor) bucket_count[b]++; }
static void sched_clutch_thread_run_bucket_decr(thread_t t, int b) { if (!t->bound_processor) bucket_count[b]--; }
extern void sched_perfcontrol_update_recommended_cores(uint32_t r);
void sched_perfcontrol_update_recommended_cores(uint32_t r) { rec = r; rec_calls++; }
static int PE_parse_boot_argn(const char *n, void *v, int s) { return 0; }
static char said[40][200]; static int nsaid;
void sweet_mali_log_str(const char *s) { assert(strlen(s) < 190 && nsaid < 40); strcpy(said[nsaid++], s); }
static uint8_t mem[1 << 20];
static int vm_map_read_user(vm_map_t m, uint64_t a, void *to, size_t n) { if (a < 0x1000 || a + n > sizeof(mem)) return 1; memcpy(to, mem + a, n); return 0; }
static vm_map_t get_task_map_reference(task_t t) { return mem; }
static void vm_map_deallocate(vm_map_t m) { }
static void *kalloc_data(size_t n, int f) { return calloc(1, n); }
#define kfree_data(p, n) free(p)
static void task_lock(task_t t) { } static void task_unlock(task_t t) { }
static struct arm_saved_state uss;
static struct arm_saved_state *get_user_regs(thread_t t) { uss.pc = t->pc; uss.lr = t->lr; uss.fp = t->fp; return &uss; }
#define is_saved_state64(u) 1
#define get_saved_state_pc(u) (u)->pc
#define get_saved_state_lr(u) (u)->lr
#define get_saved_state_fp(u) (u)->fp
#define thread_tid(t) ((uint64_t)(t)->th_sched_bucket + 0x500)
static int scnprintf(char *o, size_t n, const char *f, ...) { va_list a; if (!n) return 0; va_start(a, f); int r = vsnprintf(o, n, f, a); va_end(a); return r < (int)n ? r : (int)n - 1; }
''' + head + cool + r'''
#define NT 60
static struct thread th[NT];
static thread_t queue[8][NT]; static int nq[8]; static thread_t mainq[NT]; static int nm;   /* bound queues, clutch */
static int wants(thread_t t) {
	int p = t->base_pri > t->sched_pri ? t->base_pri : t->sched_pri;
	return t->task != kernel_task && t->sched_mode == TH_MODE_TIMESHARE && p <= (t->task == &tasks[2] ? 37 : 20);
}
static void check(void) {
	long c[8] = { 0 };
	for (int i = 0; i < NT; i++) {
		if (th[i].state == TH_RUN && !th[i].bound_processor) c[th[i].th_sched_bucket]++;
		if (th[i].bound_processor && th[i].task != kernel_task) assert(th[i].bound_processor->cpu_id < 4);
	}
	assert(!memcmp(c, bucket_count, sizeof(c)));
}
static void enqueue(thread_t t) {                   /* thread_setrun() */
	assert(t->state == TH_RUN && !t->runq);
	s21_cool_setrun(t);
	if (t->task != kernel_task && t->bound_processor) assert(wants(t));
	if (t->bound_processor) { processor_t p = t->bound_processor; t->runq = p; queue[p->cpu_id][nq[p->cpu_id]++] = t; p->bound++; }
	else { t->runq = &cpus[4]; mainq[nm++] = t; }
}
static void idle_or_next(processor_t p) {           /* thread_select() */
	int c = p->cpu_id;
	p->run = NULL; p->state = PROCESSOR_IDLE;
	if (nq[c]) { p->run = queue[c][0]; memmove(queue[c], queue[c] + 1, sizeof(thread_t) * --nq[c]); p->bound--; }
	else if ((rec >> c & 1) && nm) { p->run = mainq[0]; memmove(mainq, mainq + 1, sizeof(thread_t) * --nm); }
	if (p->run) { p->run->runq = NULL; p->state = PROCESSOR_RUNNING; assert(!p->run->bound_processor || p->run->bound_processor == p); }
}
static uint64_t slot(uint64_t at, uint64_t v) { memcpy(mem + at, &v, 8); return at + 8; }
int main(void) {
	for (int i = 0; i < 8; i++) { cpus[i].cpu_id = i; cpus[i].state = PROCESSOR_IDLE; processor_array[i] = &cpus[i]; }
	for (int i = 0; i < NT; i++) {
		th[i].task = &tasks[i % 6]; th[i].state = TH_WAIT; th[i].sched_mode = TH_MODE_TIMESHARE; th[i].th_sched_bucket = i % 5;
		th[i].base_pri = th[i].sched_pri = 31;
	}
	th[0].bound_processor = &cpus[0];               /* a bound kernel thread stays where it is */
	assert(s21_cool_cap(&tasks[2], 20) == 0 && capped_at == 20 && s21_cool_cap(&tasks[2], 300) == 0 && capped_at == 100);
	s21_cool_run_on(7); assert(bound_to == &cpus[7]); s21_cool_run_on(~0U); assert(!bound_to);
	/* off: nothing moves */
	s21_cool_set_task(0, &tasks[2]);
	th[1].base_pri = th[1].sched_pri = 4; s21_cool_unblock(&th[1]); assert(!th[1].bound_processor);
	s21_cool_step(4); assert(rec_calls == 0);
	s21_cool_set_bits(S21_COOL_BG | S21_COOL_X1);
	long hops = 0, little = 0, bigbg = 0, ticks = 0;
	srand(7);
	for (long n = 0; n < 400000; n++) {
		thread_t t = &th[rand() % NT];
		int what = rand() % 10;
		if (what < 4 && t->state == TH_WAIT) {                          /* thread_go() */
			t->state = TH_RUN; s21_cool_unblock(t);
			sched_clutch_thread_run_bucket_incr(t, t->th_sched_bucket);
			enqueue(t);
		} else if (what == 4) {                                         /* a new priority, wherever the thread is */
			static const int pri[] = { 4, 20, 31, 37, 47 };
			t->base_pri = pri[rand() % 5]; t->sched_pri = t->base_pri + (rand() % 8 == 0 ? 20 : 0);
			if (rand() % 40 == 0) { t->sched_mode = TH_MODE_REALTIME; t->base_pri = t->sched_pri = 97; } else t->sched_mode = TH_MODE_TIMESHARE;
		} else if (what == 5) {                                         /* the running thread blocks */
			processor_t p = &cpus[rand() % 8];
			if (p->run) { p->run->state = TH_WAIT; sched_clutch_thread_run_bucket_decr(p->run, p->run->th_sched_bucket); idle_or_next(p); }
		} else if (what >= 8) {                                         /* a quantum ends */
			processor_t p = &cpus[rand() % 8]; thread_t r = p->run;
			if (r) {
				processor_t was = r->bound_processor;
				s21_cool_quantum(r, p);
				if (r->task == kernel_task) assert(r->bound_processor == was && s21_cool_bound(r, p) == 0);
				if (r->bound_processor && r->task != kernel_task) assert(s21_cool_bound(r, p) == (r->bound_processor == p ? 2 : 1));
				ticks++;
				if (wants(r)) { if (p->cpu_id < 4) little++; else bigbg++; }
				if (s21_cool_bound(r, p) == 1 || nq[p->cpu_id] || (!(rec >> p->cpu_id & 1) && s21_cool_bound(r, p) != 2 && r->task != kernel_task)) {
					hops++; p->run = NULL; enqueue(r); idle_or_next(p);
				}
			}
		} else {
			idle_or_next(cpus[rand() % 8].run ? &cpus[0] : &cpus[rand() % 8]);
			/* idle_or_next() on a busy cpu 0 would drop its thread: put it back first */
		}
		for (int c = 0; c < 8; c++) if (!cpus[c].run) idle_or_next(&cpus[c]);
		check();
	}
	if (!(ticks > 1000 && little > 5 * bigbg)) { fprintf(stderr, "%ld ticks, little %ld, big %ld\n", ticks, little, bigbg); return 1; }
	/* a thread the UI waits for leaves the A55 at once when it is put on a queue or its quantum ends */
	struct thread u = { .task = &tasks[3], .state = TH_RUN, .sched_mode = TH_MODE_TIMESHARE, .base_pri = 47, .sched_pri = 47, .bound_processor = &cpus[1] };
	s21_cool_setrun(&u); assert(!u.bound_processor);
	/* the X1 */
	rec_calls = 0;
	s21_cool_step(1); assert(rec_calls == 0);
	s21_cool_step(2); assert(rec == 0x70); s21_cool_step(4); assert(rec_calls == 1);
	s21_cool_step(1); assert(rec == 0xf0 && rec_calls == 2);
	s21_cool_step(3); s21_cool_set_bits(0); s21_cool_step(3); assert(rec == 0xf0 && rec_calls == 4);    /* phase "before" */
	s21_cool_set_bits(3); s21_cool_step(3); assert(rec == 0x70);
	/* a sample: image+offset, a broken frame chain ends it */
	struct { uint32_t v, n; uint64_t a; } all = { 17, 2, 0x3000 };
	memcpy(mem + 0x2000, &all, sizeof(all));
	uint64_t im[6] = { 0x40000, 0x5000, 0, 0x80000, 0x5100, 0 }; memcpy(mem + 0x3000, im, sizeof(im));
	strcpy((char *)mem + 0x5000, "/usr/libexec/coreduetd"); strcpy((char *)mem + 0x5100, "/usr/lib/system/libdispatch.dylib");
	slot(slot(0x6000, 0x6100), 0x40abc); slot(slot(0x6100, 0x6000), 0x80010);
	struct thread s = { .task = &tasks[4], .state = TH_RUN, .pc = 0x80123, .lr = 0x41000, .fp = 0x6000, .sched_pri = 31, .base_pri = 31 };
	tasks[4].threads = &s; tasks[4].all_image_info_addr = 0x2000; nsaid = 0;
	s21_cool_sample(&tasks[4], "coreduetd", 80);
	assert(nsaid == 1 && strstr(said[0], "busy coreduetd 80%") && strstr(said[0], " libdispatch.dylib+123 coreduetd+1000 coreduetd+abc libdispatch.dylib+10"));
	printf("scheduler half ok: %ld quanta, background on the A55s %ld, on the big cores %ld, %ld hops\n", ticks, little, bigbg, hops);
	return 0;
}
'''
SCHED = SCHED.replace("idle_or_next(cpus[rand() % 8].run ? &cpus[0] : &cpus[rand() % 8]);\n\t\t\t/* idle_or_next() on a busy cpu 0 would drop its thread: put it back first */", ";")
run(SCHED, 'scheduler half')

# the hooks sit where the accounting needs them
sp = new_side('osfmk/kern/sched_prim.c')
assert sp.index('s21_cool_unblock(thread);') < sp.index('new_run_count = SCHED(run_count_incr)(thread);')
assert sp.index('s21_cool_setrun(thread);') < sp.index('if (thread->bound_processor == PROCESSOR_NULL) {')
assert 's21_cool_quantum(thread, processor);' in new_side('osfmk/kern/priority.c')

# ---- 2. the governor ----
mali = open(os.path.join(ROOT, 'xnu/patches/0280-s21-heat.patch')).read()
gov = new_side('bsd/dev/sweet_mali.c')


def cut(text, start, end='\n}\n'):
    i = text.index(start)
    return text[i:text.index(end, i) + len(end)]


setup = cut(gov, 'static int g2_quiet;', 'g2_dsu_on ? "follows" : "stays");\n}\n') + cut(gov, 'static int\ng2_heard(', '\twaits = dsu < g2_dsu || mif < g2_mif || bus < g2_int;\n\treturn up && bad ? -1 : waits || bad;\n}\n')
dom = cut(gov, '#define G2_RUNGS 6', '\n};\n')
i = gov.index('\tfor (unsigned i = 0; i < G2_N; i++) {\n\t\tstruct g2dom *d = &g2[i];\n\t\tint want = rungs[i]')
APPLY = gov[i:gov.index('\tif (follow) {\n\t\twaits |=', i)]       # the clusters and the GPU are asked here
gap = '\t\t\tchanged = 1;\n'      # the patch leaves out three unchanged lines before this one
assert APPLY.count(gap) == 1
APPLY = APPLY.replace(gap, '\t\t\t}\n\t\t\td->cur = want;\n\t\t\td->khz = khz;\n' + gap)
GOV = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define NSEC_PER_MSEC 1000000ULL
static uint32_t arg_mif = 676000; static long mif = 3172000, dsu = 1586000; static int asked;
static struct { int id; } D[7] = { { 0 }, { 6 }, { 2 }, { 3 }, { 4 }, { 5 }, { 1 } }; static long bus = 400000; static int busat;
static int PE_parse_boot_argn(const char *n, void *v, int s) { if (!strcmp(n, "s21mif")) *(uint32_t *)v = arg_mif; return 1; }
static int dead; static uint32_t first;
static int64_t acd_xfer(uint32_t id, uint32_t w, uint32_t type, uint32_t ms) { assert(type == 0 && (id == 0 || id == 6 || id == 1)); if (id == 1) { busat = ++asked; if (dead) return -1; bus = w; return w; } if (!asked++) first = id; if (dead) return -1; if (id) dsu = w; else mif = w; return w; }
static void mali_log(const char *f, ...) { }
static uint32_t cpu_measure_mhz(void) { return 533; }
static void nanoseconds_to_absolutetime(uint64_t n, uint64_t *a) { *a = n; }
""" + dom + '\n' + setup + r"""
#define G2_N 4
static unsigned g2_cool_said = 9; static long clk[8];
static int apply(int hold, uint32_t to[4], const int rungs[4]) {
	uint64_t now = 0, ms300 = 0; int waits = 0, changed = 0;
#define acd_xfer(id, w, t, ms) (dead >> ((id) - 2) & 1 ? -1 : (clk[id] = (w), (int64_t)(w)))
""" + APPLY + r"""
#undef acd_xfer
	return waits + 0 * changed;
}
static int pick(int i, int step, int busy_rung, int cap, int idle, int quiet) {
	/* the last lines of gov2_run() for one domain, as patched */
	struct g2dom *d = &g2[i]; int n = 0; while (n < G2_RUNGS && d->rung[n]) n++;
	int want = busy_rung < n ? busy_rung : n - 1, top = n - 1 - step;
	if (cap || idle) want = cap && g2_quiet && d->cool ? 1 : 0;
	if (top < 0) top = 0;
	if (want > top) want = top;
	while (quiet && g2_quiet_khz[i] && want > 0 && d->rung[want] > g2_quiet_khz[i]) want--;
	return (step >= 5 && d->cool ? d->cool : d->rung[want]) / 1000;
}
int main(void) {
	uint64_t ms = NSEC_PER_MSEC;
	g2[1].rung[4] = 2808000; g2[2].rung[4] = 2912000;               /* sweetgovturbo=1, as the kits boot */
	int before[4][7][2];
	for (int i = 0; i < 4; i++) for (int s = 0; s < 6; s++) { before[i][s][0] = pick(i, s, 9, 0, 0, 0); before[i][s][1] = pick(i, s, 9, s >= 4, 0, 0); }
	int head = g2[1].rung[g2[1].head], tail = g2[2].rung[g2[2].tail];
	g2_cool_setup();
	for (int i = 0; i < 4; i++) for (int s = 0; s < 6; s++) {        /* a finger on the glass: the same clocks as before at every step */
		assert(pick(i, s, 9, 0, 0, 0) == before[i][s][0]);
		assert(pick(i, s, 9, s >= 4, 0, 0) == before[i][s][1]);
		assert(pick(i, s, 9, 0, 0, 1) <= before[i][s][0]);
	}
	assert((int)g2[1].rung[g2[1].head] == head && (int)g2[2].rung[g2[2].tail] == tail);
	assert(pick(1, 0, 9, 0, 0, 1) == 1456 && pick(2, 0, 9, 0, 0, 1) == 1456 && pick(0, 0, 9, 0, 0, 1) == 1378 && pick(3, 0, 9, 0, 0, 1) == 858);
	assert(pick(1, 0, 9, 0, 1, 1) == 533 && pick(2, 0, 9, 0, 1, 0) == 533 && pick(1, 4, 9, 1, 0, 1) == 1040);
	/* the cache: at least what the device tree's tables ask, for every rung; never over the old 1586 */
	static const uint32_t a55[][2] = { { 1066000, 650000 }, { 1378000, 962000 }, { 1794000, 1170000 } };
	static const uint32_t big[][2] = { { 533000, 267000 }, { 1040000, 650000 }, { 1456000, 962000 }, { 1768000, 1170000 }, { 1872000, 1274000 },
		{ 2080000, 1378000 }, { 2288000, 1586000 }, { 2808000, 1586000 }, { 2912000, 1586000 } };
	for (int i = 0; i < 3; i++) assert(g2_need(g2_dsu_a55, a55[i][0]) == a55[i][1]);
	for (int i = 0; i < 9; i++) { assert(g2_need(g2_dsu_big, big[i][0]) >= big[i][1]); assert(g2_need(g2_dsu_big, big[i][0]) <= 1586000); }
	/* quiet: both come down, once, after 500 ms; busy: 1352; a finger: up at once, before the cluster */
	uint32_t low[4] = { 1066000, 533000, 533000, 130000 }, high[4] = { 1794000, 2808000, 2912000, 676000 }, mid[4] = { 1378000, 1456000, 533000, 130000 };
	g2_dsu = 1586000; g2_mif = 3172000; g2_dsu_ok = g2_mif_ok = 0;
	assert(g2_follow(1, low, 0, 0, 1000 * ms) == 1 && asked == 0);   /* never down on the way up */
	assert(g2_follow(0, low, 0, 0, 1000 * ms) == 0 && dsu == 650000 && mif == 676000 && asked == 2);
	assert(g2_follow(0, low, 0, 0, 1100 * ms) == 0 && asked == 2);
	g2_follow(1, mid, 0, 1, 1200 * ms); assert(dsu == 962000 && mif == 1352000);
	g2_follow(1, high, 1, 1, 1300 * ms); assert(dsu == 1586000 && mif == 3172000);
	assert(g2_follow(0, low, 0, 0, 1700 * ms) == 1 && dsu == 1586000 && mif == 3172000);
	assert(g2_follow(0, low, 0, 0, 1801 * ms) == 0 && dsu == 650000 && mif == 676000);
	g2_follow(1, low, 1, 0, 1900 * ms); assert(mif == 2028000);
	g2_follow(1, low, 1, 0, 5000 * ms); assert(g2_follow(0, low, 0, 0, 5400 * ms) == 1 && mif == 2028000);   /* held from the last need */
	/* phases: the cache at the old clock, the memory not under 1352 */
	g2_dsu_on = 0; g2_mif_low = 1352000; g2_follow(0, low, 0, 0, 9000 * ms); assert(dsu == 1586000 && mif == 1352000);
	/* the memory first on the way up, last on the way down */
	g2_dsu_on = 1; g2_mif_low = 676000; g2_follow(0, low, 0, 0, 10000 * ms); assert(dsu == 650000 && mif == 676000);
	asked = 0; g2_follow(1, high, 1, 1, 10100 * ms); assert(asked == 2 && first == 0);
	asked = 0; g2_follow(0, low, 0, 0, 11000 * ms); assert(asked == 2 && first == 6);
	/* no answer on the way up: it says so, remembers the low clock and asks again; after 50 in a row it gives up waiting */
	dead = 1; assert(g2_follow(1, high, 0, 0, 12000 * ms) == -1 && g2_dsu == 650000 && g2_mif == 676000);
	dead = 0; assert(g2_follow(1, high, 0, 0, 12100 * ms) == 0 && dsu == 1586000 && mif == 3172000 && g2_silent == 0);
	dead = 1; assert(g2_follow(0, low, 0, 0, 13000 * ms) != 0 && g2_dsu == 650000 && g2_mif == 676000);     /* down: counted as low */
	for (int i = 0; i < 40; i++) g2_follow(1, high, 0, 0, 14000 * ms);
	assert(g2_follow(1, high, 0, 0, 14000 * ms) == 0 && g2_silent > 50); dead = 0;
	/* the clusters: held while the cache or the memory did not answer; one that did not answer counts with the higher clock */
	int rl[4] = { 0, 0, 0, 0 }, rh[4] = { 2, 4, 4, 3 }; uint32_t t[4]; g2_silent = 0;
	for (int i = 0; i < 4; i++) g2[i].khz = 0, g2[i].cur = -1;
	memcpy(t, low, 16); assert(!apply(0, t, rl) && clk[3] == 533000 && g2[1].khz == 533000);
	memcpy(t, high, 16); assert(apply(1, t, rh) && clk[3] == 533000 && g2[1].khz == 533000 && clk[2] == 1066000);
	assert(!apply(0, t, rh) && clk[3] == 2808000 && clk[4] == 2912000);
	memcpy(t, low, 16); assert(!apply(1, t, rl) && clk[3] == 533000);       /* down is never held */
	memcpy(t, high, 16); apply(0, t, rh); dead = 2;
	memcpy(t, low, 16); assert(apply(0, t, rl) && t[1] == 2808000 && g2[1].khz == 2808000 && t[2] == 533000);
	dead = 0; memcpy(t, low, 16); assert(!apply(0, t, rl) && clk[3] == 533000 && t[1] == 533000);
	dead = 2; memcpy(t, high, 16); assert(apply(0, t, rh) && t[1] == 2808000);      /* up, no answer, then down again: it is asked */
	dead = 0; clk[3] = 9; memcpy(t, low, 16); assert(!apply(0, t, rl) && clk[3] == 533000 && !g2_unsure);
	/* s21mif=0: the memory goes back to the boot's clock once and is never asked again */
	g2_mif = 676000; g2_mif_boot = 3172000; mif = 7; g2_mif_low = 0; g2_follow(1, high, 1, 1, 20000 * ms); assert(mif == 3172000);
	mif = 7; g2_follow(0, low, 0, 0, 30000 * ms); assert(mif == 7 && dsu == 650000);
	/* the interconnect: never asked while s21int is 0; slow only with the memory at its least, up before the memory, down after it */
	assert(busat == 0);
	g2_mif_low = 676000; g2_mif_boot = 3172000; g2_int_low = 200000; g2_int = g2_int_boot = 400000; g2_mif = 676000; g2_dsu = 650000;
	g2_follow(1, mid, 0, 1, 40000 * ms); assert(g2_follow(0, low, 0, 0, 40400 * ms) == 1 && bus == 400000);    /* 500 ms after the last need */
	assert(g2_follow(0, low, 0, 0, 40600 * ms) == 0 && bus == 200000 && mif == 676000);
	asked = busat = 0; g2_follow(1, mid, 0, 1, 41000 * ms); assert(bus == 400000 && busat == 1 && mif == 1352000);
	assert(g2_follow(0, low, 0, 0, 41200 * ms) == 1 && bus == 400000);
	asked = busat = 0; assert(g2_follow(0, low, 0, 0, 41600 * ms) == 0 && bus == 200000 && busat == asked && mif == 676000);
	g2_follow(1, low, 1, 0, 42000 * ms); assert(bus == 400000 && mif == 2028000);   /* a finger */
	g2_mif_low = 421000; g2_follow(0, low, 0, 0, 43000 * ms); assert(bus == 200000 && mif == 421000);
	dead = 1; assert(g2_follow(1, low, 1, 0, 44000 * ms) == -1 && g2_int == 200000); dead = 0;
	g2_int_low = 0; g2_follow(0, low, 0, 0, 45000 * ms); assert(bus == 400000);     /* turned off: as the boot left it, once */
	busat = 0; g2_follow(1, high, 1, 1, 46000 * ms); g2_follow(0, low, 0, 0, 47000 * ms); assert(busat == 0);
	printf("governor ok: idle 533 MHz, untouched at most 1456 MHz, thermal steps as before, cache and memory follow\n");
	return 0;
}
"""
run(GOV, 'governor')
for want in ('want = sweet_thermal_cap && g2_quiet && d->cool ? 1 : 0;', 'while (quiet && g2_quiet_khz[i] && want > 0 && d->rung[want] > g2_quiet_khz[i])',
             'g2_cool_setup();', 'if (!idle || sweet_thermal_cap || waits) {'):
    assert want in gov, want
assert gov.index('hold = g2_follow(1, after,') < gov.index('uint32_t khz = to[i];') < gov.index('waits |= g2_follow(0, to,')
assert 's21_cool_step(cs);' in new_side('bsd/dev/sweet_tmu.c')

# ---- 3. the phases: each adds one thing and leaves it on; the blocks go off before, in every mode ----
mon = new_side('bsd/dev/s21_cool_mon.c')
body = mon[mon.index('up < 20ULL * NSEC_PER_SEC'):mon.index('crash:cool phases over')]
order = ['s21_cool_pd(group)', 'if (!lab) {', 'phases start', 's21_panel_rest(cl_panel != 0);', 's21_cool_least(cl_mif, cl_int);', 'cl_phase("as kit 5")',
         's21_gpu_save(cl_gpu & 3);', 'cl_phase("lighter drawing")', 's21_gpu_save(cl_gpu);', 'cl_phase("GPU rests")', 's21_cool_dark(1) == 0', 'cl_phase("dark")',
         's21_cool_dark(0);', 'cl_rest_deep(deep)']
at = [body.index(o) for o in order]
assert at == sorted(at), order
assert body.index('cl_all_on();', body.index('s21_cool_dark(0);')) < body.index('cl_rest_deep(deep)')
allon = mon[mon.index('cl_all_on(void)\n{'):mon.index('cl_real(void)')]
for o in ('s21_panel_rest(cl_panel != 0);', 's21_cool_least(cl_mif, cl_int);', 's21_gpu_save(cl_gpu);'):
    assert o in allon
deep = mon[mon.index('cl_rest_deep(uint32_t want)\n{'):mon.index('cl_thread(void *arg')]
order = ['s21_cool_run_on(0);', 's21_cool_guard(25);', 's21_c2_set(mask)', 'cl_phase(step[i].what)', 's21_cool_guard(0);', 'for (unsigned n = 1;;', 'cl_watch(0)']
at = [deep.index(o) for o in order]
assert at == sorted(at), order
assert "bigbusy >= 85, now);\n" in gov and 'maxbusy >= 85, now)' not in gov

# the panel: the trigger is open while a picture is copied and for 25 ms after it, then masked; once a second it opens anyway
gpu = new_side('iokit/Kernel/arm/SweetMali.cpp')
PANEL = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define SMB_DECON_TRIG_CON (0x30 / 4)
#define SMB_TRIG_MASK_DECON (1U << 4)
#define __asm__
#define volatile(...)
static uint32_t regs[64]; static uint32_t *smb_decon = regs; static int smb_te = 1; static uint64_t t;
static uint64_t mach_absolute_time(void) { return t; }
static void nanoseconds_to_absolutetime(uint64_t n, uint64_t *a) { *a = n; }
''' + re.sub(r'\n__asm__[^\n]*', '', gpu[gpu.index('#define SMB_DECON_FRAMES'):gpu.index('/*\n * 0201: a second framebuffer', gpu.index('#define SMB_DECON_FRAMES'))]
    if '/*\n * 0201: a second framebuffer' in gpu[gpu.index('#define SMB_DECON_FRAMES'):] else gpu[gpu.index('#define SMB_DECON_FRAMES'):]).replace('extern "C" ', '').replace('static volatile int', 'static int').replace('__asm__ volatile ("dsb sy" ::: "memory");', '') + r'''
#define MASKED ((regs[0xc] >> 4) & 1)
int main(void) {
	uint64_t ms = 1000000, open = 0, n = 0;
	regs[0xc] = 0x3061; t = 100 * ms;
	for (; t < 2000 * ms; t += 8333333) { s21_panel_tick(t); assert(regs[0xc] == 0x3061); }      /* off: nothing is written */
	s21_panel_rest(1); s21_panel_wake(); s21_panel_shown(); uint64_t shown = t;
	for (int i = 0; i < 1200; i++) { t += 8333333; s21_panel_tick(t); if (t - shown < 25 * ms) assert(!MASKED); if (t - shown > 34 * ms && t - shown < 900 * ms) assert(MASKED); n++; open += !MASKED; }
	assert(open * 100 / n <= 5 && open >= 20);                                                    /* ten seconds: the second's own */
	for (int i = 0; i < 3 || !MASKED; i++) { t += 8333333; s21_panel_tick(t); }
	s21_panel_wake(); assert(regs[0xc] == 0x3061); t += 9 * ms; s21_panel_shown(); s21_panel_tick(t + 1); assert(!MASKED);
	open = n = 0;
	for (int i = 0; i < 1200; i++) { t += 8333333; s21_panel_tick(t); n++; open += !MASKED; if (i % 10 == 0) { s21_panel_wake(); assert(!MASKED); s21_panel_shown(); } }
	assert(open * 100 / n < 45);                                                                  /* 12 pictures a second */
	open = n = 0;
	for (int i = 0; i < 1200; i++) { t += 8333333; s21_panel_tick(t); n++; open += !MASKED; if (i % 2 == 0) { s21_panel_wake(); s21_panel_shown(); } }
	assert(open >= n - 2);                                                                        /* 60 a second: never masked */
	for (int i = 0; i < 9; i++) { t += 8333333; s21_panel_tick(t); }
	assert(MASKED); s21_panel_rest(0); s21_panel_tick(t += ms); assert(regs[0xc] == 0x3061);      /* off again */
	for (int i = 0; i < 300; i++) { t += 8333333; s21_panel_tick(t); assert(!MASKED); }
	printf("panel ok: masked 25 ms after a picture, open for the next one, once a second in any case\n"); return 0; }
'''
run(PANEL, 'panel')
fb = new_side('iokit/Kernel/arm/SweetFramebuffer.cpp')
assert fb.count('s21_panel_wake();') == 3 and fb.count('s21_panel_shown();') == 3 and fb.count('s21_panel_tick(now);') == 1

# the bus clocks: sources, dividers and PLLs as the registers say
BUSES = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t vm_offset_t; static uint32_t top[0x1000]; static char last[256];
static vm_offset_t ml_io_map(uint64_t p, size_t n) { assert(p % 0x4000 == 0 && n == 0x4000); return (vm_offset_t)top; }
static void sweet_mali_log_str(const char *s) { snprintf(last, sizeof(last), "%s", s); }
''' + cut(mon, 'enum { P0, P1', '\tsweet_mali_log_str(ln);\n}\n') + cut(mon, 'static const struct { const char *name; uint32_t pa; } cl_cmu[]', '\tsweet_mali_log_str(ln);\n}\n') + r'''
int main(void) {
	for (int i = 0; i < 5; i++) top[(0x18c + 0x40 * i) / 4] = 1u << 31 | (uint32_t)(100 + 10 * i) << 16 | 2 << 8 | (i == 1);
	top[0x107c / 4] = 1; top[0x1810 / 4] = 1; top[0x1010 / 4] = 2; top[0x180c / 4] = 1; top[0x1088 / 4] = 3; top[0x800 / 4] = 1u << 28;
	cl_buses(); assert(strstr(last, "bus0 910 bus1 178 hsi1 910 dpub 1690") && strstr(last, "plls 1300 715 1560 1690 1820") && strlen(last) < 189);
	cl_gating(); assert(strstr(last, "top 10") && strstr(last, "dpuf0 10") && strlen(last) < 189);
	printf("buses ok\n"); return 0; }
'''
run(BUSES, 'buses')

# coreduetd's system calls: counted by number, error and command from many threads, the most asked first, names of failures
CALLS = r"""
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define NSEC_PER_SEC 1000000000ULL
#define relaxed 0
#define os_atomic_load(p, o) __atomic_load_n(p, __ATOMIC_RELAXED)
#define os_atomic_inc(p, o) __atomic_add_fetch(p, 1, __ATOMIC_RELAXED)
#define os_atomic_inc_orig(p, o) __atomic_fetch_add(p, 1, __ATOMIC_RELAXED)
#define os_atomic_cmpxchg(p, a, b, o) ({ uint64_t e_ = (a); __atomic_compare_exchange_n(p, &e_, (b), 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED); })
typedef uint64_t user_addr_t;
static uint64_t clock_ns = 61 * NSEC_PER_SEC;
static uint64_t mach_absolute_time(void) { return clock_ns; }
static void absolutetime_to_nanoseconds(uint64_t a, uint64_t *o) { *o = a; }
static int copyinstr(user_addr_t a, char *b, size_t n, size_t *l) { if (a < 4096) return 14; snprintf(b, n, "%s", (char *)a); return 0; }
static char all[4096]; static int lines;
static void sweet_mali_log_str(const char *s) { assert(strlen(s) < 190); lines++; strncat(all, s, sizeof(all) - strlen(all) - 2); strcat(all, "\\n"); }
""" + cut(mon, '#define CM_SC 64', '\tsweet_mali_log_str(ln);\n}\n\nstatic void\ncm_streams').replace('\nstatic void\ncm_streams', '') + r"""
static void *many(void *x) { uint64_t a[8] = { 3, 0xc0304a6f }; for (int i = 0; i < 100000; i++) { s21_cool_sc(3, 0, a); if (i % 10 == 0) s21_cool_sc(242, 25, a); } return x; }
int main(void) {
	pthread_t t[4]; uint64_t a[8] = { 0 };
	cm_calls(); assert(lines == 0);                                 /* nothing asked yet */
	for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, many, 0);
	for (int i = 0; i < 4; i++) pthread_join(t[i], 0);
	a[0] = (uint64_t)"/no/such"; s21_cool_sc(5, 2, a);
	cm_calls();
	assert(strstr(all, "calls 61s in 61s: 3 x400000 242e25/c0304a6f x40000 5e2 x1") && strstr(all, "call 242 error 25 cmd c0304a6f") && strstr(all, "call 5 error 2 cmd 0 /no/such"));
	int was = lines; cm_calls(); assert(lines == was);              /* once a minute */
	clock_ns += 60 * NSEC_PER_SEC; s21_cool_sc(3, -1, a); all[0] = 0; cm_calls(); assert(strstr(all, "in 60s: 3e255 x1"));
	for (unsigned c = 100; c < 200; c++) s21_cool_sc(c, 9, a);      /* a full table loses the new, keeps the old */
	assert(lines <= 2 + 12); s21_cool_sc(3, 0, a); assert(cm_sc[0].n > 0);
	for (int i = 0; i < 40; i++) { clock_ns += 60 * NSEC_PER_SEC; cm_calls(); } assert(lines <= 24);
	printf("calls ok: four threads, none lost, the most asked first\\n"); return 0; }
"""
run(CALLS.replace('\\n', '\n'), 'calls')
sysc = new_side('bsd/dev/arm/systemcalls.c')
assert sysc.index('s21_cool_sc_pid') < sysc.index('s21_cool_sc(code, error,')

# the deep rest (osfmk/arm64/s21_c2.c, whole file) against a made-up chip: what is set before a core goes and after it is back
c2 = re.sub(r'^#include .*\n', '', new_side('osfmk/arm64/s21_c2.c'), flags=re.M)
i, j = c2.index('static int64_t __attribute__((noinline))\nc2_psci('), c2.index('/* questions only: the version')
asm = c2[i:j]
assert '0xC4000001ULL' in asm and 'C2_STATE' in asm and 'C2_ENTRY' in asm and 'c2_smc != 0, 0xC4000001ULL, C2_STATE, C2_ENTRY, 0' in asm
assert asm.index('if (smc) {') < asm.index('"smc #0"') < asm.index('} else {') < asm.index('"hvc #0"') and 'c2_smc = 1;' in c2[:i]
c2 = c2[:i] + 'static int32_t c2_suspend(void);\nstatic int64_t c2_psci(bool smc, uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3) { return smc ? 0x10001 : -1; }\n' + c2[j:]
DEEP = r"""
#define ARM64_BOARD_CONFIG_SWEET 1
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t vm_offset_t; typedef size_t vm_size_t;
typedef struct { unsigned cpu_number; uint64_t rtcPop; uint32_t cpu_signal; } cpu_data_t;
#define SIGPdisabled 0x80000000U
#define DSB_SY 0
#define DSB_ISH 0
#define ISB_SY 0
#define os_atomic_load(p, o) __atomic_load_n(p, __ATOMIC_SEQ_CST)
#define __builtin_arm_dsb(x) ((void)0)
#define __builtin_arm_isb(x) ((void)0)
#define __builtin_arm_wfe() ((void)0)
#define os_atomic_xchg(p, v, o) __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST)
#define os_atomic_store(p, v, o) __atomic_store_n(p, v, __ATOMIC_SEQ_CST)
#define os_atomic_andnot(p, v, o) __atomic_fetch_and(p, ~(v), __ATOMIC_SEQ_CST)
static uint64_t now = 1000, sys[5] = { 11, 22, 0, 0, 1023 }, called_by;
static uint64_t *sysreg(const char *n) { return &sys[n[0] == 'T' ? 0 : n[0] == 'C' ? 1 : n[0] == 'M' ? 2 : !strcmp(n, "ISR_EL1") ? 3 : 4]; }
#define __builtin_arm_rsr64(n) (*sysreg(n))
#define __builtin_arm_wsr64(n, v) (*sysreg(n) = (v))
static uint32_t mct[0x400], pig[0x400], gicd[0x4000], low[0x1000], palive[0x1000]; static int mct_dead, gic_ups; static char last[300];
extern void sweet_secondary_entry(void); void sweet_secondary_entry(void) { }
static uint64_t ml_static_vtop(vm_offset_t v) { return (uint64_t)v + 0x800000000ULL; }
vm_offset_t ml_io_map(vm_offset_t a, vm_size_t n) { return (vm_offset_t)(a == 0x10040000 ? mct : a == 0x15870000 ? pig : a == 0x10200000 ? gicd : a == 0x80300000 ? low : a == 0x15860000 ? palive : 0); }
static uint64_t started; 
static uint64_t mach_absolute_time(void) {              /* one tick is a nanosecond here */
	now += 1000;
	uint32_t *l = &mct[(0x300 + 0x700) / 4];
	if (l[0x20 / 4] == 3 && !mct_dead) { if (!started) started = now; if (now - started >= (uint64_t)(l[2] & 0x7fffffff) * 1000 / 13) l[0x30 / 4] = 1; } else { started = 0; l[0x30 / 4] = 0; }
	return now;
}
static void absolutetime_to_nanoseconds(uint64_t a, uint64_t *n) { *n = a; }
static void nanoseconds_to_absolutetime(uint64_t n, uint64_t *a) { *a = n; }
static int PE_parse_boot_argn(const char *n, void *v, int s) { return 0; }
void sweet_mali_log_str(const char *s) { assert(strlen(s) < 190); strcpy(last, s); }
void pe_init_fiq(void) { gic_ups++; }
""" + c2.replace('__asm__ volatile ("sev");', '') + r"""
static jmp_buf reset; static int answer, went; static unsigned who;     /* answer 1: the power goes; else what the call returns */
static uint32_t rested_bits(void) { return pig[0x200 / 4]; }
static int32_t c2_suspend(void) {
	uint32_t *l = &mct[(0x300 + 0x100 * who) / 4];
	assert((rested_bits() & ~(1u << who)) == 0 && l[0x20 / 4] == 3 && l[0x34 / 4] == 1 && (l[2] >> 31) && (pig[0x200 / 4] >> who & 1) && c2[who].until > now && !c2_lock);
	for (unsigned i = 0; i < 8; i++) assert(palive[0x860 / 4 + i] == (i == who));        /* the firmware is told: C2, this core only */
	went++; now += 3000000;
	if (answer != 1) return answer;
	now += 2000000; sys[1] = 0xdead; sys[2] = 0xa001;
	longjmp(reset, 1);
}
static bool idle(unsigned cpu, uint64_t in) {
	cpu_data_t d = { cpu, now + in, (uint32_t)called_by };
	who = cpu; pig[0x108 / 4] = 0xffff; pig[0x208 / 4] = 0; pig[0x10c / 4] = 0;       /* everything pending: only its own may be cleared */
	if (setjmp(reset)) { s21_c2_woken(&d); assert(pig[0x10c / 4] == (who < 6 ? 0x101u << who : 1u << who)); return true; }
	return s21_c2_idle(&d);
}
static void still(unsigned cpu) {      /* nothing of a rest is left */
	uint32_t *l = &mct[(0x300 + 0x100 * cpu) / 4];
	assert((l[0x20 / 4] & 7) == 0 && l[0x34 / 4] == 0 && !(pig[0x200 / 4] >> cpu & 1) && !c2[cpu].until && !c2_lock && sys[1] == 22 && sys[2] == 0 && palive[0x860 / 4 + cpu] == 0);
}
int main(int argc, char **argv) {
#ifdef DEAD_TIMER
	mct_dead = 1;
#endif
#ifdef NO_ENTRY
	assert(!idle(7, 9000000) && s21_c2_set(0xfe) == -1 && c2_mask == 0 && !idle(7, 9000000) && went == 0);
	return 0;
#endif
	uint64_t e = ml_static_vtop((vm_offset_t)&sweet_secondary_entry);
	low[0] = 0x58000050; low[1] = 0xd61f0200; low[2] = (uint32_t)e; low[3] = (uint32_t)(e >> 32);
#ifdef DEAD_TIMER
	assert(s21_c2_set(0xfe) == -2 && c2_mask == 0 && !idle(7, 9000000) && went == 0);
	return 0;
#endif
	int got = s21_c2_set(0x81); if (got) fprintf(stderr, "%d %s\n", got, last);
	assert(got == 0 && c2_mask == 0x80 && strstr(last, "deep: 80"));
	for (unsigned i = 1; i < 8; i++) {
		uint32_t id = 32 + 0x3b3 + i;
		assert(((uint64_t *)gicd)[(0x6000 + 8 * id) / 8] == (uint64_t)i << 8 && ((uint8_t *)gicd)[0x400 + id] == 0xa0);
	}
	assert(gicd[(0x100 + 0x3d0 / 32 * 4) / 4] != 0 && gicd[(0x180 + 0x3d0 / 32 * 4) / 4] != 0);
	mct[(0x300 + 0x500 + 0x20) / 4] = 3; mct[(0x300 + 0x500 + 0x34) / 4] = 1;                /* its interrupt taken after all: the cause ends */
	assert(s21_c2_irq(979 + 5) && (mct[(0x300 + 0x500 + 0x20) / 4] & 7) == 0 && mct[(0x300 + 0x500 + 0x34) / 4] == 0);
	assert(!s21_c2_irq(979) && !s21_c2_irq(987) && !s21_c2_irq(500));
	answer = 1;
	assert(!idle(0, 9000000) && !idle(4, 9000000) && !idle(7, 3000000) && went == 0);      /* CPU 0, one not asked for, too short */
	assert(idle(7, 9000000) && went == 1 && gic_ups == 1 && c2[7].back == 1 && c2[7].rested >= 5000000); still(7);
	assert(((mct[(0x300 + 0x700 + 8) / 4] & 0x7fffffff)) == (9000000 - 1000 - 200000) * 13ULL / 1000);
	assert(idle(7, ~0ULL - now - 5) && c2[7].back == 2); still(7);                          /* no deadline: a second at most */
	assert((mct[(0x300 + 0x700 + 8) / 4] & 0x7fffffff) == (1000000000ULL - 200000) * 13 / 1000);
	answer = 0; assert(idle(7, 9000000) && c2[7].cancelled == 1 && gic_ups == 3); still(7);         /* an interrupt was waiting */
	int w = went;                                                   /* an interrupt or a signal there before the call: it does not go */
	sys[3] = 0x80; assert(idle(7, 9000000)); still(7); sys[3] = 0;
	sys[4] = 1; assert(idle(7, 9000000)); still(7); sys[4] = 1023;
	called_by = 1; assert(idle(7, 9000000)); still(7); called_by = SIGPdisabled; assert(went == w && c2[7].called == 3 && c2[7].goes == 3);
	answer = -3; s21_c2_set(0xfe);
	for (int i = 0; i < 3; i++) { assert(idle(5, 9000000)); still(5); }
	assert(!idle(5, 9000000) && c2_mask == 0xde);                    /* three refusals: this core stays with WFI */
	s21_c2_say(); assert(strstr(last, " 7:2/3 1 3 0") && strstr(last, " 5:0/3 3 0 -3 0 9"));
	for (int i = 1; i < 8; i++) { c2[i].goes += 100000; c2[i].back += 100000; c2[i].cancelled += 10000; c2[i].called += 1000; }
	s21_c2_say(); assert(strstr(last, " 7:1") && strstr(last, "more:"));      /* every core has its place, on two lines */
	for (int i = 1; i < 8; i++) { c2[i].goes = c2[i].back = c2[i].cancelled = c2[i].called = 0; }
	assert(s21_c2_lost() == 0); c2[6].until = now; now += 4000000000ULL; assert(s21_c2_lost() == 6); c2[6].until = 0; assert(s21_c2_lost() == 0);
	low[2] ^= 4; assert(!idle(7, 9000000));                         /* somebody wrote over the entry */
	printf("deep rest ok\n");
	return 0;
}
"""
run('#define NO_ENTRY\n' + DEEP, 'deep rest, no entry')
run('#define DEAD_TIMER\n' + DEEP, 'deep rest, dead timer')
run(DEEP, 'deep rest')

# the Wi-Fi's sleep: tried once a network is joined, off for good if one is lost in it
wifi = cut(new_side('bsd/dev/redwood_bcm4375.c'), 'int s21_wifi_rest(int on);')
run(r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define WLC_SET_PM 86
#define THREAD_NULL ((void *)0)
enum { REDWOOD_STA_IDLE, REDWOOD_STA_JOINED };
static struct { int phase; } sta_state; static bool flow_up; static void *ioctl_owner; static unsigned lost_count; static uint32_t pm_now = 9; static int calls, err_next;
static int ioctl(uint32_t c, void *b, uint32_t l, uint32_t n) { assert(c == 86 && l == 4); calls++; if (err_next) return err_next; pm_now = *(uint32_t *)b; return 0; }
#define blog(...) ((void)0)
""" + wifi + r"""
int main(void) {
	assert(s21_wifi_rest(1) == 0 && calls == 0);
	sta_state.phase = REDWOOD_STA_JOINED; flow_up = true; err_next = -5; assert(s21_wifi_rest(1) == 0); err_next = 0;
	assert(s21_wifi_rest(1) == 1 && pm_now == 2); int c = calls; assert(s21_wifi_rest(1) == 1 && calls == c);
	lost_count++; assert(s21_wifi_rest(1) == -1 && pm_now == 0); c = calls; assert(s21_wifi_rest(1) == -1 && calls == c);
	printf("wifi rest ok\n"); return 0; }
""", 'wifi')
print('phases ok')

# ---- 4. the power-off of unused blocks, against a made-up chip ----
pd = re.sub(r'^#include .*\n', '', new_side('bsd/dev/s21_cool_pd.c'), flags=re.M)
a, b = pd.index('static uint64_t\npd_call('), pd.index('static inline uint32_t\npd_rd(')
pd = pd[:a] + 'static uint64_t pd_call(int, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t *);\n' + pd[b:]
# every access goes through the model, so the order can be checked
pd = pd.replace('	return *(volatile uint32_t *)(base + off);', '	return model_rd(base, off);')
pd = pd.replace('	*(volatile uint32_t *)(base + off) = v;\n	__asm__ volatile ("dsb sy" ::: "memory");', '	model_wr(base, off, v);')
assert pd.count('model_') == 2
CHIP = r"""
#define ARM64_BOARD_CONFIG_SWEET 1
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t vm_offset_t, vm_size_t; typedef struct processor { int id; } *processor_t; typedef void *event_t;
#define PROCESSOR_NULL ((processor_t)0)
#define THREAD_UNINT 0
#define THREAD_CONTINUE_NULL ((void *)0)
#define NSEC_PER_MSEC 1000000
static struct processor cpus[8]; processor_t processor_array[8]; static processor_t bound;
static uint32_t pmu[0x4000 / 4]; static int guard, guard_cpu, refuse, monitor_no, told, kept, cmu_done, lines, order[32], norder; static uint32_t told_smc;
static struct { uint32_t base; uint32_t conf, parent; } chip[] = {      /* parents from the device tree's pd- nodes */
	{ 0x19a00000, 0x2b80, 0x2b00 }, { 0x19900000, 0x2b00, 0x2a80 }, { 0x19800000, 0x2a80, 0x2c80 }, { 0x17c00000, 0x2c80, 0 },
	{ 0x16900000, 0x2200, 0x2180 }, { 0x16800000, 0x2180, 0x1f00 }, { 0x16600000, 0x1f00, 0 }, { 0x18000000, 0x3300, 0x2700 },
	{ 0x15c00000, 0x2700, 0 }, { 0x17500000, 0x1f80, 0x2600 }, { 0x17400000, 0x2600, 0 }, { 0x16e00000, 0x3100, 0x1e80 },
	{ 0x17000000, 0x1e80, 0 }, { 0x17a00000, 0x3200, 0x3180 }, { 0x17800000, 0x3180, 0 }, { 0x17700000, 0x2d00, 0 },
	{ 0x18800000, 0x2800, 0 }, { 0x18600000, 0x2780, 0 }, { 0x18900000, 0x2680, 0 } };
#define CHIPS (sizeof(chip) / sizeof(chip[0]))
static vm_offset_t ml_io_map_(vm_offset_t a, vm_size_t n) { assert(n == 0x4000); return a; }
#define ml_io_map ml_io_map_
static int on(uint32_t conf) { return pmu[(conf + 4) / 4] & 1; }
static uint32_t model_rd(vm_offset_t b, uint32_t off) {
	if (b == 0x15860000) return pmu[off / 4];
	for (unsigned i = 0; i < CHIPS; i++) if (chip[i].base == b) { assert(on(chip[i].conf)); return 0x01000001; }   /* an off block must not be touched */
	assert(0); return 0; }
static void model_wr(vm_offset_t b, uint32_t off, uint32_t v) {
	assert(guard && bound && bound->id < 4 && bound->id != guard_cpu);
	if (b == 0x15860000) {
		for (unsigned i = 0; i < CHIPS; i++) if (chip[i].conf == off) {
			if ((v & 1) == 0) {
				assert(told_smc == chip[i].base + 0x10204 && cmu_done);
				for (unsigned k = 0; k < CHIPS; k++) if (chip[k].parent == off) assert(!on(chip[k].conf));  /* children first */
				order[norder++] = off;
			}
			pmu[off / 4] = v; if ((int)off != refuse || (v & 1)) pmu[off / 4 + 1] = (pmu[off / 4 + 1] & ~1u) | (v & 1);
			told_smc = 0; cmu_done = 0; return; }
		assert(0); }
	for (unsigned i = 0; i < CHIPS; i++) if (chip[i].base == b) { assert(on(chip[i].conf) && told_smc); if (off == 0x800) { assert(!(v >> 24 & 1)); cmu_done = 1; } else assert((v & 7) == 4); return; }
	assert(0); }
static uint64_t pd_call(int monitor, uint64_t f, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t *second) {
	if (f == 0xC6000109ULL) return 0xfffff;
	if (monitor) { assert(f == 0x82000410ULL && a1 == 0 && a3 == 2); told++; told_smc = (uint32_t)a2; *second = 5; return (int)a2 == monitor_no ? 7 : 0; }
	assert(f == 0xC6000108ULL && a1 == 0 && a2 == 5 && told_smc); kept++; return 0; }
static void sweet_mali_log_str(const char *s) { assert(!strncmp(s, "crash:cool ", 11)); lines++; }
static void s21_cool_guard(uint32_t s) { guard = s != 0; guard_cpu = bound ? bound->id : -1; }
static processor_t thread_bind(processor_t p) { processor_t o = bound; bound = p; return o; }
static int thread_block(void *c) { return 0; }
static int assert_wait_timeout(event_t e, int i, uint32_t n, uint32_t s) { return 0; }
#define extern static __attribute__((unused))
""" + pd.replace('extern processor_t processor_array[];\n', '') + r"""
#undef extern
static void all_on(void) { memset(pmu, 0xff, sizeof(pmu)); norder = told = kept = 0; pd_stop = 0; }
int main(void) {
	for (int i = 0; i < 8; i++) { cpus[i].id = i; processor_array[i] = &cpus[i]; }
	all_on();
	assert(s21_cool_pd(1) == 7 && s21_cool_pd(2) == 9 && s21_cool_pd(4) == 3 && told == 19 && kept == 19 && norder == 19);
	assert(!guard && !bound);
	for (uint32_t c = 0x1880; c < 0x3380; c += 0x80) { int ours = 0; for (unsigned i = 0; i < CHIPS; i++) ours |= chip[i].conf == c; assert(on(c) == !ours); }
	assert(s21_cool_pd(1) == 0 && told == 19);                      /* twice does nothing */
	all_on(); monitor_no = 0x17c10204; assert(s21_cool_pd(1) == 6 && on(0x2c80)); monitor_no = 0;       /* the monitor says no: left on */
	all_on(); refuse = 0x2600; assert(s21_cool_pd(2) == 3 && on(0x2600) && (pmu[0x2600 / 4] & 1) && on(0x1e80));  /* it refuses: on again, stop */
	assert(s21_cool_pd(4) == 0 && on(0x2780) && !guard && !bound);
	printf("blocks ok: 19 off, children first, monitor and hypervisor told, a refusal stops it\n");
	return 0;
}
"""
run(CHIP, 'blocks')
# sweet_mali.c keeps a line by its first word; the "dvfs" room is full before the phases begin
for f in ('bsd/dev/s21_cool_mon.c', 'osfmk/kern/s21_cool.c', 'bsd/dev/sweet_mali.c', 'bsd/dev/s21_cool_pd.c'):
    assert '"dvfs cool' not in new_side(f), f
print('kept lines ok')

# ---- the texts that the workflow and the packer look for in the kernel are still in the patch ----
import ast  # noqa: E402
flow = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '.github', 'workflows', 'xnu.yml')).read()
flow = flow[flow.index('- name: Verify the heat patch (0280) is in'):]
flow = flow[:flow.index('- name:', 10)]
body = ''.join(l[1:] for l in PATCH.splitlines(True) if l[:1] in '+ ')
texts = [s for loop in re.findall(r'for s in (.*?); do', flow) for s in re.findall(r"'([^']*)'", loop)]
packer = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pack_calor.py')).read()
marks = ast.literal_eval(packer[packer.index('MARKS = ') + 8:packer.index('\nKIT6')])
texts += [m.decode() for m in marks if b'S21AUD1' not in m and b'S21BT128' not in m and b'S21CONV1' not in m and b'S21HOT126' not in m]
# and the lines of source that the workflow greps for, each in its own file
asked = re.findall(r"grep -q '([^']*)' dxb/xnu/(\S+)", flow)
assert len(asked) > 10
for line, name in asked:
    assert re.search('^' + re.escape(line[1:]) if line[0] == '^' else re.escape(line), new_side(name), re.M), (line, name)
gone = [s for s in texts if s not in body]
assert len(texts) > 12 and not gone, gone
print('checked texts ok: %d' % len(texts))

# the GPU: the CPU asleep while it works, its cores off between jobs (sweet_mali.c, 0280's block and the wait itself) against a made-up GPU
gm = new_side('bsd/dev/sweet_mali.c')
block = gm[gm.index('#define MALI_JOB_INTID 371U'):gm.index('/* ---- job submission (polling) ---- */')]
assert gm.index('mali_awake();                   /* 0280: before') < gm.index('ctx_activate(&ctxs[id]);')
assert 's21_gpu_irq(intid)' in new_side('osfmk/arm64/sleh.c')
GPU = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t vm_offset_t; typedef size_t vm_size_t; typedef void *event_t;
#define __asm__ (void)0; //
#define THREAD_UNINT 0
#define THREAD_TIMED_OUT 1
#define THREAD_CONTINUE_NULL 0
#define R_GPU_IRQ_RAW 0x20U
#define R_GPU_IRQ_CLEAR 0x24U
#define R_GPU_CMD 0x30U
#define R_SHADER_READY 0x140U
#define R_SHADER_PWRON 0x180U
#define R_JOB_IRQ_RAW 0x1000U
#define R_JOB_IRQ_MASK 0x1008U
static struct { int up, powered; uint32_t shader_present; } mali = { 1, 1, 0xee0cee };
static uint32_t gicd[0x4000], mask, ready = 0xee0cee; static uint64_t now = 1000, job_end = ~0ULL; static char last[200];
static int no_irq, irqs, cleaned, dead_cache, stuck, recovered, waiting, woke;
bool s21_gpu_irq(uint32_t intid);
static void level(void) { if (now >= job_end && (mask & 2) && !no_irq) { irqs++; assert(s21_gpu_irq(371) && mask == 0); } }
static uint32_t rd(uint32_t o) { now += 300; return o == R_JOB_IRQ_RAW ? (now >= job_end ? 2 : 0) : o == R_SHADER_READY ? ready : o == R_JOB_IRQ_MASK ? mask : o == R_GPU_IRQ_RAW ? (cleaned ? 1u << 17 : 0) : 0; }
static void wr(uint32_t o, uint32_t v) {
	if (o == R_JOB_IRQ_MASK) { mask = v; level(); }
	if (o == R_GPU_CMD) { assert(v == 8 && ready); cleaned = !dead_cache; }
}
static uint32_t wait_reg(uint32_t o, uint32_t m, uint32_t w, uint32_t ms) { return (rd(o) & m) == w ? 0 : 0xffffffffU; }
static int power_block(uint32_t on, uint32_t rdy, uint32_t m, int want, const char *n) { assert(on == R_SHADER_PWRON && rdy == R_SHADER_READY && m == 0xee0cee && (want || cleaned)); if (stuck) return -1; ready = want ? m : 0; cleaned = 0; return 0; }
static void mali_recover(const char *w) { recovered++; ready = 0xee0cee; stuck = 0; }
static void mali_log(const char *f, ...) { }
static void sweet_mali_log_str(const char *s) { assert(strlen(s) < 150); strcpy(last, s); }
static vm_offset_t ml_io_map(vm_offset_t a, vm_size_t n) { assert(a == 0x10200000); return (vm_offset_t)gicd; }
static uint64_t mach_absolute_time(void) { return now += 100; }
static void nanoseconds_to_absolutetime(uint64_t n, uint64_t *a) { *a = n; }
static void absolutetime_to_nanoseconds(uint64_t n, uint64_t *a) { *a = n; }
static uint64_t until;
static void assert_wait_deadline(event_t e, int i, uint64_t t) { waiting = 1; woke = 0; until = t; }
static void thread_wakeup(event_t e) { if (waiting) { waiting = 0; woke = 1; } }
static int thread_block(int c) {
	if (waiting) { if (job_end < until && !no_irq) { if (now < job_end) now = job_end; level(); } else now = until; }
	int r = woke ? 0 : THREAD_TIMED_OUT; waiting = woke = 0; return r;
}
void s21_gpu_rest_soon(void) { }
"""  + re.sub(r'__asm__ volatile \([^;]*;', '', block) + r"""
int main(void) {
	uint64_t ms = 1000000;
	assert(!s21_gpu_rest() && !s21_gpu_irq(370) && !s21_gpu_irq(979) && s21_gpu_saves() == 0);
	mali_awake(); assert(ready);                                    /* nothing was off: nothing happens */
	s21_gpu_save(7);
	assert(((uint64_t *)gicd)[(0x6000 + 8 * 371) / 8] == 0 && ((uint8_t *)gicd)[0x400 + 371] == 0xa0 && gicd[(0x100 + 44) / 4] == 1u << 19);
	job_end = now + 10 * ms;                                        /* a job of 10 ms: the interrupt ends the wait, on the way a few naps of 2 ms */
	uint64_t t = now; assert(mali_nap(2 | 2 << 16, 230) == 2 && now - job_end < 5000 && irqs == 1 && mask == 0 && mali_sleeps <= 6);
	job_end = now + 50; assert(mali_nap(2, 230) == 2 && mask == 0);   /* it ends just before the sleep */
	no_irq = 1; job_end = now + 5 * ms; assert(mali_nap(2, 230) == 2 && now - job_end < 2 * ms + 5000);        /* no interrupt ever: 2 ms late at most */
	job_end = ~0ULL; t = now; assert(mali_nap(2, 230) == 0 && now - t >= 230 * ms && now - t < 233 * ms && mask == 0);   /* a job that never ends */
	assert(s21_gpu_rest() && ready == 0 && !s21_gpu_rest()); mali_awake(); assert(ready == 0xee0cee);
	s21_gpu_say(); assert(strstr(last, "save 7") && strstr(last, "off 1 times"));
	stuck = 1; assert(s21_gpu_rest() && s21_gpu_saves() == 3 && !s21_gpu_rest()); mali_awake(); assert(recovered == 1 && ready == 0xee0cee); /* they did not go off: never again, and a reset before the job */
	s21_gpu_save(7); dead_cache = 1; cleaned = 0; assert(!s21_gpu_rest() && ready == 0xee0cee && s21_gpu_saves() == 3);
	printf("gpu ok: the wait sleeps, the cores rest between jobs\n"); return 0; }
"""
run(GPU, 'gpu')
wd = new_side('iokit/Kernel/arm/SweetMali.cpp')
wd = wd[wd.index('static inline uint32_t\nsmb_wider('):]
wd = wd[:wd.index('\n}\n') + 3]
run(r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define SMB_SC_LW 1125
""" + wd + r"""
int main(void) {
	uint64_t len = 4608ULL * 2436;
	assert(smb_wider(1125, 0, 4608, 0, 4608, len, 2436) == 1128);           /* the whole picture */
	assert(smb_wider(1125, 0, 4544, 0, 4608, 4544ULL * 2436, 2436) == 1128);
	assert(smb_wider(1125, 0, 4500, 0, 4608, 4500ULL * 2436, 2436) == 1125);        /* rows without room */
	assert(smb_wider(1125, 0, 4608, 0, 4608, len - 100, 2436) == 1125);              /* a last row cut short */
	assert(smb_wider(1000, 0, 4608, 0, 4608, len, 2436) == 1000 && smb_wider(1001, 0, 4608, 0, 4608, len, 2436) == 1001); /* what lies to the right is a picture */
	assert(smb_wider(101, 4096, 4608, 4096, 4608, len, 2436) == 104 && smb_wider(1, 4496, 4608, 4496, 4608, len, 1) == 4);
	printf("copy ok\n"); return 0; }
""", 'copy')
