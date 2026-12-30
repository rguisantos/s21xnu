#!/usr/bin/env python3
"""Host test of the network test's way into iOS (0296, 0297, userland/netrun). Needs a C compiler; runs on Linux and on a Mac.

1. The kernel's own C on a made-up root in a directory: installed whole or not at all, a second boot changes nothing, s21net=0 deletes the
   three files and nothing else, no argument touches nothing; which daemon gets the starter and when it stops being given; which
   writes to /dev/null are taken, and that they are said again at the end.
2. The real starter library and runner with a made-up probe: waits for an address, one round when the control site answers, two when not,
   a probe that hangs is ended, lines that are not the probe's are dropped, and PR 12's reader understands what comes out.
3. tools/net_blob.py refuses files that are not what it expects."""
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import s21_net_report  # noqa: E402
import test_silent_audio as audio  # noqa: E402

MAC = sys.platform == 'darwin'
CC = os.environ.get('CC', 'cc')
WARN = ['-Wall', '-Wextra', '-Werror', '-g', '-fsanitize=undefined']


def code(name):
    with open(os.path.join(ROOT, 'xnu/patches', name)) as f:
        s = re.search(r"<<'EOF_SWEET_SRC'\n(.*)\nEOF_SWEET_SRC", f.read(), re.S)[1]
    return re.sub(r'^#include <.*>\n', '', s, flags=re.M)


def once(s, a, b):
    assert s.count(a) == 1, (s.count(a), a)
    return s.replace(a, b)


SHIM = audio.SHIM
SHIM = once(SHIM, 'assert(!strcmp(n, "s21audio") && s == 4); if (arg < 0)', 'assert(s == 4); if (strcmp(n, "s21net") || arg < 0)')
SHIM = once(SHIM, 'assert(!strncmp(s, "sweetaudio: S21AUD1 ", 20) && strlen(s) < 150); puts(s);', 'assert(strlen(s) < 192); puts(s);')
SHIM += r'''
#include <sys/time.h>
#undef MIN
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#undef __printflike
#define __printflike(a, b) __attribute__((format(printf, a, b)))
#define SInt32 int
#define UInt32 unsigned
static int OSAddAtomic(int n, volatile int *p) { int o = *p; *p += n; return o; }
static int OSCompareAndSwap(unsigned a, unsigned b, volatile unsigned *p) { if (*p != a) return 0; *p = b; return 1; }
static long clock_s; static const char *self = "x";
#define microuptime(t) ((t)->tv_sec = clock_s, (t)->tv_usec = 0)
#define proc_selfname(b, n) snprintf(b, n, "%s", self)
struct uio { const char *p; int n; };
#define uio_curriovlen(u) ((size_t)(u)->n)
static int uiomove(char *b, int n, struct uio *u) { memcpy(b, u->p, n); u->p += n; u->n -= n; return 0; }
void s21_plog(const char *s) { printf("AGAIN %s\n", s); }
int s21_unlink(const char *p) { return fail_rename ? EIO : unlink(at(p)) ? errno : 0; }
'''
MAIN = r'''
static int put(const char *who, const char *s) { struct uio u = { s, (int)strlen(s) }; int took = 0, all = 0; self = who;
	do { assert(s21_net_write(&u, &took) == 0); all |= took; } while (took && u.n > 0); assert(took || u.n == (int)strlen(s)); return all; }
int main(int c, char **v) {
	assert(c >= 5); root = v[1]; arg = atoi(v[2]); fail_write = atoi(v[3]); fail_rename = atoi(v[4]); umask(0); clock_s = 7;
	s21_net_install(); assert(open_vnodes == 0);
	(void)s21_silent_audio;
	for (int i = 5; i < c; i++) {           /* "12 /path": exec at 12 s; "=who text": a write to /dev/null; "end" */
		const char *extra[2] = { "none", "none" };
		if (v[i][0] == '=') { char *s = strchr(v[i], ' '); *s++ = 0; printf("took %d\n", put(v[i] + 1, s)); continue; }
		if (!strcmp(v[i], "end")) { s21_net_keep_dump(); continue; }
		clock_s = 7 + atoi(v[i]);
		if (s21_net_env(strchr(v[i], ' ') + 1, 100 + i, extra)) printf("env %s\n", extra[0]);
	}
	return 0; }
'''
FAKE = {        # what a made-up probe does
    'good': 'echo "S21NET1 start"; for t in control store search; do echo "S21NET1 target=$t dns=0 v4=1 v6=0 reach=2"; '
            'echo "secret 10.0.0.1"; c=-1; [ $t = search ] && c=1; echo "S21NET1 target=$t http=200 net=0 bytes=9 catalog=$c"; done; echo "S21NET1 end"',
    'dead': 'echo "S21NET1 start"; for t in control store search; do echo "S21NET1 target=$t dns=8 v4=0 v6=0 reach=0"; '
            'echo "S21NET1 target=$t http=0 net=-1009 bytes=0 catalog=-1"; done; echo "S21NET1 end"',
    'hang': 'echo "S21NET1 start"; exec sleep 60',
    'crash': 'kill -SEGV $$',
}


def macho(kind, text):
    return bytes.fromhex('cffaedfe0c00000100000000') + bytes((kind, 0, 0, 0)) + text + bytes(range(256)) * 90


def kernel(d):
    p = lambda *a: os.path.join(d, *a)
    files = {'libs21net.dylib': macho(6, b'/usr/bin/s21netrun'), 's21netrun': macho(2, b'S21NETRUN1 start'), 'storeprobe': macho(2, b'S21NET1 start')}
    for n, b in files.items():
        with open(p(n), 'wb') as f:
            f.write(b)
    blob = [sys.executable, os.path.join(HERE, 'net_blob.py')]
    subprocess.run(blob + [p(n) for n in files] + [p('blob.sh')], check=True)
    for wrong in (['s21netrun', 'libs21net.dylib', 'storeprobe'], ['libs21net.dylib', 'storeprobe', 's21netrun'], ['libs21net.dylib', 's21netrun']):
        r = subprocess.run(blob + [p(n) for n in wrong] + [p('no.sh')], capture_output=True)
        assert r.returncode != 0 and not os.path.exists(p('no.sh')), wrong
    print('ok  the blob tool takes the three files and only them')
    os.makedirs(p('bsd/dev'))
    subprocess.run(['bash', p('blob.sh')], cwd=d, check=True, env=dict(os.environ, MACHINE_CONFIG='SWEET'))
    with open(p('bsd/dev/s21_sweetaudio_blob.h'), 'w') as f:
        f.write('static const uint8_t sa_driver[1] = {0}, sa_plist[1] = {0};\n')
    a = once(once(code('0264-s21-silent-audio.sh'), 'static bool\nsa_there(', 'bool\nsa_there('), 'static int\nsa_write(', 'int\nsa_write(')
    with open(p('bsd/dev/t.c'), 'w') as f:
        f.write(SHIM + a + code('0296-s21-net-probe.sh') + MAIN)
    subprocess.run([CC, *WARN, '-Wno-unused-parameter', '-Wno-misleading-indentation', '-o', p('t'), p('bsd/dev/t.c')], check=True)

    def fresh(name):
        os.makedirs(p(name, 'usr/bin'))
        with open(p(name, 'usr/bin/other'), 'w') as f:
            f.write('kept')
        return p(name)

    def tree(r):
        out = {}
        for n in os.listdir(os.path.join(r, 'usr/bin')):
            f = os.path.join(r, 'usr/bin', n)
            with open(f, 'rb') as h:
                out[n] = (h.read(), os.stat(f).st_mode & 0o777)
        return out

    def boot(r, arg, *steps, write=0, rename=0):
        said = subprocess.run([p('t'), r, str(arg), str(write), str(rename), *steps], check=True, capture_output=True, text=True).stdout
        return said, tree(r)

    hosts = '3 /usr/libexec/dasd', '4 /usr/libexec/lockdownd'
    r = fresh('a')
    empty = tree(r)
    assert boot(r, -1, *hosts, '=s21netrun S21NET1 start\n') == ('took 0\n', empty) and boot(r, 5, *hosts) == ('', empty)
    said, t = boot(r, 1)
    assert 'S21NETK installed' in said and {n: v for n, v in t.items() if n != 'other'} == {n: (b, 0o755) for n, b in files.items()}
    assert boot(r, 1) == (said, t)
    assert boot(r, -1, *hosts) == ('', t)       # left in the root, another kit: nothing runs
    said, t = boot(r, 0, *hosts)
    assert 'S21NETK removed' in said and 'env' not in said and t == empty and boot(r, 0)[1] == empty
    boot(r, 1)
    said, t = boot(r, 0, rename=1)
    assert said.count('S21NETK FAIL') == 3 and 'removed' not in said
    print('ok  installed, kept, deleted again, nothing else touched')
    for n in (1, 2, 3):
        said, t = boot(fresh('w%d' % n), 1, *hosts, write=n)
        assert 'S21NETK FAIL' in said and 'env' not in said and t == empty, (said, t.keys())
    print('ok  a write that fails leaves no file and starts nothing')

    r = fresh('b')
    env = 'env DYLD_INSERT_LIBRARIES=/usr/bin/libs21net.dylib\n'
    said = boot(r, 1, '1 /usr/sbin/bluetoothd', '1 /usr/libexec/backboardd', *hosts, '22 /usr/libexec/lockdownd', '30 /usr/libexec/dasd',
                '60 /usr/sbin/bluetoothd', '90 /usr/libexec/dasd')[0]
    assert re.findall(r'S21NETK (\S+) \(pid \d+\) starts it, (\d) of 3, at (\d+) s', said) == [('dasd', '1', '3'), ('dasd', '2', '30'), ('bluetoothd', '3', '60')]
    assert said.count(env) == 3
    said = boot(r, 1, hosts[0], '=s21netrun S21NETRUN1 start uid=501 was=0\n', '40 /usr/libexec/lockdownd', '80 /usr/sbin/bluetoothd')[0]
    assert said.count(env) == 1
    print('ok  one daemon, others only until the runner is heard')
    long = 'S21NET1 ' + 'x' * 400
    said = boot(r, 1, '=storeprobe S21NET1 not from the runner\n', '=s21netrun S21NET1 start\nhello 10.0.0.1\nS21NET1 \x07end\n',
                '=s21netrun plain\n', '=s21netrun ' + long + '\n', 'end')[0].splitlines()
    assert said[1:] == ['took 0', 'S21NET1 start', 'S21NET1 ?end', 'took 1', 'took 1', long[:150], 'took 1',
                        'AGAIN ' + said[0], 'AGAIN S21NET1 start', 'AGAIN S21NET1 ?end', 'AGAIN ' + long[:150]], said
    said = boot(r, 1, *['=s21netrun S21NET1 line %d %s\n' % (i, 'y' * 100) for i in range(60)], 'end')[0].splitlines()
    assert sum(s.startswith('AGAIN') for s in said) < 45 and all(len(s) > 100 for s in said if s.startswith('AGAIN S21NET1'))
    print('ok  only the runner\'s S21NET lines, and once more at the end')


def userland(d):
    p = lambda *a: os.path.join(d, *a)
    src = os.path.join(ROOT, 'userland/netrun')
    run, probe, out = p('s21netrun'), p('probe'), p('said')
    lo = 'lo0' if MAC else 'lo'

    def build(iface):
        subprocess.run([CC, *WARN, '-D_GNU_SOURCE', '-DS21NET_PROBE="%s"' % probe, '-DS21NET_IF="%s"' % iface, '-DS21NET_SECOND=20',
                        '-o', run, os.path.join(src, 's21netrun.c')], check=True)

    def go(what):
        with open(probe, 'w') as f:
            f.write('#!/bin/sh\n[ "$DYLD_INSERT_LIBRARIES" = "" ] || echo "S21NET1 leaked"\n' + FAKE[what] + '\n')
        os.chmod(probe, 0o755)
        t0 = time.monotonic()
        said = subprocess.run([run], check=True, capture_output=True, text=True, timeout=60).stdout.splitlines()
        assert all(re.fullmatch(r'S21NET(1|RUN1) [ -~]{3,140}', s) for s in said), said
        assert time.monotonic() - t0 >= 15 * 0.02 + 60 * 0.02 * any('again' in x for x in said)      # the pauses are seconds (20 ms here), not less
        assert said[0].startswith('S21NETRUN1 start uid=') and said[-1] == 'S21NETRUN1 done', said
        return said
    build(lo)
    os.chmod(d, 0o755)
    said = go('good')
    rounds = [s for s in said if ' round=' in s]
    assert len(rounds) == 1 and 'exit=0 signal=0 late=0' in rounds[0] and re.search(r'wifi v4=1 .*waited_ms=\d\b', said[1]), said
    text = s21_net_report.report(said)
    assert 'DNS OK' in text and 'A API pública retornou resultados' in text and 'incompleta' not in text, text
    said = go('dead')
    assert [s.split()[1] for s in said if ' round=' in s] == ['round=1', 'round=2'] and any('again' in s for s in said)
    assert 'Nenhum resultado positivo' in s21_net_report.report(said)
    said = go('hang')
    assert sum('signal=9 late=1' in s for s in said) == 2 and 'incompleta' in s21_net_report.report(said)
    assert sum('signal=11' in s for s in go('crash')) == 2
    print('ok  the runner: one round, two rounds, a probe that hangs, one that crashes')
    build('en99')
    said = go('good')
    assert 'v4=0 v6=0' in said[1] and int(re.search(r'waited_ms=(\d+)', said[1])[1]) >= 4800 and any('http=200' in s for s in said)
    print('ok  no address: it waits, then runs all the same')

    # the starter, loaded the way dyld would: it returns at once and the runner is in another session
    with open(run, 'w') as f:
        f.write('#!/bin/sh\n{ echo "$DYLD_INSERT_LIBRARIES$LD_PRELOAD|$PATH"; ps -o sid=,pid= -p $$ 2>/dev/null || ps -o sess=,pid= -p $$; } > %s.new\nmv %s.new %s\n' % (out, out, out))
    os.chmod(run, 0o755)
    lib, host = p('libs21net.dylib'), p('host')
    subprocess.run([CC, '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-DS21NET_RUNNER="%s"' % run, '-shared', '-fPIC', '-o', lib, os.path.join(src, 'libs21net.c')], check=True)
    with open(p('host.c'), 'w') as f:
        f.write('#include <stdio.h>\n#include <unistd.h>\nint main(void) { puts("host"); sleep(1); return 0; }\n')
    subprocess.run([CC, '-o', host, p('host.c')], check=True)
    r = subprocess.run([host], env={'DYLD_INSERT_LIBRARIES' if MAC else 'LD_PRELOAD': lib, 'PATH': '/x'}, check=True, capture_output=True, text=True)
    assert r.stdout == 'host\n' and r.stderr == ''
    with open(out) as f:
        env, ids = f.read().splitlines()[:2]
    assert env == '|/usr/bin:/bin:/usr/sbin:/sbin', env
    if not MAC:
        assert len(set(ids.split())) == 1, ids          # session leader
    print('ok  the starter: once, its own session, a clean environment')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
        kernel(one)
        userland(two)
