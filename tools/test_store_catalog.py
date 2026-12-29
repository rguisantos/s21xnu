#!/usr/bin/env python3
"""Build the actual 0145 sampler and TCP call sites against small host doubles."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

PATCHES = Path(__file__).resolve().parents[1] / 'xnu/patches'
PATCH = PATCHES / '0145-s21-store-catalog.patch'

HOST = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <signal.h>
#include <dev/s21_store.h>
#define ARM64_BOARD_CONFIG_SWEET 1
#define os_atomic_load(p,m) __atomic_load_n(p,__ATOMIC_RELAXED)
#define os_atomic_store(p,v,m) __atomic_store_n(p,v,__ATOMIC_RELAXED)
#define os_atomic_inc(p,m) __atomic_fetch_add(p,1,__ATOMIC_RELAXED)
#define os_atomic_or(p,v,m) __atomic_fetch_or(p,v,__ATOMIC_RELAXED)
#ifndef __unused
#define __unused __attribute__((unused))
#endif
#define PROC_ALLPROCLIST 1
#define PROC_RETURNED 0
#define TASK_NULL NULL
#define TASK_ABSOLUTETIME_INFO 1
#define TASK_ABSOLUTETIME_INFO_COUNT 2
#define KERN_SUCCESS 0
#define NSEC_PER_SEC 1000000000
typedef int kern_return_t, task_flavor_t;
typedef unsigned int mach_msg_type_number_t;
typedef void *task_info_t, *thread_call_t, *thread_call_param_t;
typedef struct {uint64_t total_user, total_system;} task_absolutetime_info_data_t;
typedef const char *proc_t, *task_t;
static unsigned nlog, requested, step = 5;
static char lines[400][192];
static int show_ui = 1, show_product, cpu_rows;
static const char *proc_best_name(proc_t p) { return p; }
static task_t proc_task(proc_t p) { return !strcmp(p,"AppStore") ? NULL : p; }
static int proc_pid(proc_t p) { return (int)strlen(p); }
static kern_return_t task_info(task_t t, int f, void *out, unsigned *n) {
    memset(out,0,sizeof(task_absolutetime_info_data_t)); return KERN_SUCCESS;
}
static void proc_iterate(int type, int (*visit)(proc_t,void*), void *arg, void *flt, void *a) {
    if (show_ui) visit("AppStore",arg);
    if (show_product) visit("ProductPageExtension",arg);
    visit("AppStoreFake",arg); visit("appstored",arg);
    visit("installcoordinationd",arg); visit("NotAnApp-PRIVATE",arg);
}
static void s21_host_copy(char *dst, const char *s, size_t n) { snprintf(dst,n,"%s",s); }
#define strlcpy s21_host_copy
static void PE_parse_boot_argn(const char *s, uint32_t *v, size_t z) {
    assert(z == 4); *v = !strcmp(s,"sweetcputop") ? step : requested;
}
static uint64_t mach_absolute_time(void) { static uint64_t t; return ++t; }
static void absolutetime_to_nanoseconds(uint64_t n,uint64_t *v) { *v = n; }
static void clock_interval_to_deadline(uint32_t i, int u, uint64_t *p) { *p = i; }
static void *thread_call_allocate(void (*fn)(void*,void*),void *arg) { return &requested; }
static void thread_call_enter_delayed(void *c,uint64_t d) { assert(d == step); }
void sweet_mali_log_str(const char *s) { cpu_rows++; }
void s21_plog(const char *s) {
    assert(nlog < 400 && strlen(s) < sizeof(lines[0]));
    assert(!strstr(s,"PRIVATE") && !strstr(s,"AppStore"));
    strcpy(lines[nlog++],s);
}
struct pcb { char inp_last_proc_name[17]; };
struct sock { int so_error; };
'''

CHECKS = r'''
static void *work(void *unused) {
    struct pcb app = {"AppStore"};
    for (unsigned i=0; i<5000; i++) {
        start(&app,0); connected(&app);
    }
    return NULL;
}
int main(int argc, char **argv) {
    requested = atoi(argv[1]); step = atoi(argv[2]);
    struct pcb app = {"AppStore"}, service = {"itunesstored"}, shared = {"nsurlsessiond"};
    struct pcb other = {"AppStoreFake"}, media = {"amsengagementd"};
    struct pcb product = {"ProductPageExten"}, storekit = {"StoreKitUIServic"}, component = {"appstorecomponen"};
    struct sock reset = {54}, clean = {0};
    start(&app,0);
    assert(sweet_cputop_start() == (step ? 0 : -1));
    if (requested != 1 || !step) {
        start(&app,1); connected(&app); closed(&app,&reset);
        s21_store_signal("runningboardd","ProductPageExtension",SIGKILL);
        if (step) ct_run(NULL,NULL);
        s21_store_dump();
        assert(nlog == 0 && store_counts[ST_UI].tries == 0 && store_signal_counts[SK_RUNNINGBOARD].kill == 0);
        return 0;
    }
    assert(nlog == 1 && !strcmp(lines[0],"S21STORE2 enabled interval=5"));
    start(&other,54); connected(&other);
    start(&app,EINPROGRESS); start(&app,EALREADY); connected(&app);
    closed(&app,&reset); closed(&app,&clean); assert(reset.so_error == 54);
    start(&service,61); start(&shared,0); connected(&shared);
    start(&media,0);
    start(&product,0); connected(&product); start(&storekit,61); start(&component,0);
    assert(store_role_for("amsaccountsd") == ST_SERVICE);
    assert(store_role_for("jetpackassetd") == ST_SERVICE);
    assert(store_role_for("ProductPageExtensionFake") == ST_COUNT);
    assert(nlog == 1);
    ct_run(NULL,NULL);
    assert(nlog == 7 && cpu_rows == 0);
    assert(!strcmp(lines[1],"S21STORE2 sample n=1 ui live=1 seen=1 try=2 up=1 reject=0 closeerr=1 errno=54"));
    assert(strstr(lines[2],"service live=1 seen=1 try=1 up=0 reject=1 closeerr=0 errno=61"));
    assert(strstr(lines[3],"media live=0 seen=0 try=1 up=0"));
    assert(strstr(lines[4],"shared live=0 seen=0 try=1 up=1"));
    assert(strstr(lines[5],"install live=1 seen=1 try=0 up=0"));
    assert(strstr(lines[6],"product live=0 seen=0 try=3 up=1 reject=1"));
    show_ui = 0; show_product = 1; ct_run(NULL,NULL);
    assert(nlog == 13 && strstr(lines[7],"ui live=0 seen=1"));
    assert(strstr(lines[12],"product live=1 seen=1"));
    ct_run(NULL,NULL); assert(nlog == 19);
    show_product = 0; ct_run(NULL,NULL); assert(nlog == 25);
    ct_run(NULL,NULL); assert(nlog == 25);
    show_ui = 1;
    for (int i=0;i<70;i++) ct_run(NULL,NULL);
    assert(nlog == 25 + 55*6);
    pthread_t threads[4];
    for (int i=0;i<4;i++) assert(!pthread_create(&threads[i],NULL,work,NULL));
    for (int i=0;i<4;i++) assert(!pthread_join(threads[i],NULL));
    s21_store_signal("runningboardd","ProductPageExtension",SIGKILL);
    s21_store_signal("launchd","ProductPageExten",SIGTERM);
    s21_store_signal("OTHER-PRIVATE","ProductPageExten",SIGKILL);
    s21_store_signal("runningboardd","AppStore",SIGKILL);
    s21_store_signal("runningboardd","ProductPageExtensionFake",SIGKILL);
    s21_store_signal("runningboardd","ProductPageExtension",SIGINT);
    s21_store_dump();
    assert(strstr(lines[nlog-5],"from=runningboard kill=1 term=0"));
    assert(strstr(lines[nlog-4],"from=launchd kill=0 term=1"));
    assert(strstr(lines[nlog-1],"from=other kill=1 term=0"));
    assert(strstr(lines[nlog-11],"final n=75 ui live=1 seen=1 try=20002 up=20001 reject=0 closeerr=1 errno=54"));
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / 'bsd/dev').mkdir(parents=True)
        (d / 'bsd/conf').mkdir()
        (d / 'bsd/conf/files').touch()
        for script in ('0111-s21-mali-core.sh', '0141-s21-cputop.sh'):
            subprocess.run(['bash', PATCHES / script], cwd=d, check=True,
                           env=dict(os.environ, MACHINE_CONFIG='SWEET'))
        subprocess.run(['git', 'apply', '--include=bsd/dev/*', PATCH], cwd=d, check=True)
        assert 's21_store_dump();' in (d / 'bsd/dev/sweet_mali.c').read_text()
        code = re.sub(r'^#include .*$', '', (d / 'bsd/dev/sweet_cputop.c').read_text(), flags=re.M)
        patch = PATCH.read_text()
        for file, func in (('tcp_usrreq', 'start(struct pcb *inp,int error)'),
                           ('tcp_input', 'connected(struct pcb *inp)'),
                           ('tcp_subr', 'closed(struct pcb *inp,struct sock *so)')):
            section = patch.split('+++ b/bsd/netinet/' + file + '.c\n')[1].split('diff --git')[0]
            hook = ''.join(l[1:] for l in section.splitlines(True) if l.startswith('+\t'))
            assert 's21_store_tcp(' in hook
            code += '\nstatic void ' + func + ' {\n' + hook + '}\n'
        # Validate placement of the actual hook in the positive-PID kill path,
        # before psignal but after the permission rejection and only two signals.
        sigpatch = patch.split('+++ b/bsd/kern/kern_sig.c\n')[1]
        assert 'uap->signum == SIGKILL || uap->signum == SIGTERM' in sigpatch
        assert 's21_store_signal(proc_best_name(cp), proc_best_name(p), uap->signum);' in sigpatch
        assert sigpatch.index('s21_store_signal(') < sigpatch.index('psignal(p, uap->signum)')
        src = d / 'check.c'
        src.write_text(HOST + code + CHECKS)
        # Host uint64_t may be unsigned long instead of XNU's unsigned long long.
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Werror',
                        '-Wno-format', '-O2', '-pthread', '-Ibsd', src, '-o', d / 'check'],
                       cwd=d, check=True)
        for flag, step in [('0','5'), ('2','5'), ('1','0'), ('1','5')]:
            subprocess.run([d / 'check', flag, step], cwd=d, check=True)
        print('S21STORE2 OK: opt-in, inactive sampler, idle UI, owner separation, TCP errors, concurrent counts, directed signal counters, recovery')


if __name__ == '__main__':
    main()
