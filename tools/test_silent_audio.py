#!/usr/bin/env python3
"""Host test of 0264 (the silent audio device put into the iOS root): the kernel's own C on a made-up root in a directory.

Checks: installed whole and only then VirtualAudio.plugin in place; a second boot changes nothing; both aside again with s21audio=0 and
back again with 1; no argument touches nothing; a write that fails leaves VirtualAudio.plugin aside; a root without the plug-in is
left alone. Also tools/audio_blob.py. Needs a C compiler."""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, 'xnu/patches/0264-s21-silent-audio.sh')).read()
CODE = re.search(r"<<'EOF_SWEET_SRC'\n(.*)\nEOF_SWEET_SRC", SH, re.S)[1]
CODE = re.sub(r'^#include <.*>\n', '', CODE, flags=re.M)

SHIM = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define ARM64_BOARD_CONFIG_SWEET 1
typedef struct vn { int fd; int dir; } *vnode_t; typedef void *vfs_context_t; typedef char *caddr_t;
static const char *root; static int arg = -1, fail_write, fail_rename;
static char *at(const char *p) { static char b[4][512]; static int i; i = (i + 1) & 3; assert(p[0] == '/'); snprintf(b[i], 512, "%s%s", root, p); return b[i]; }
#define NULLVP NULL
#define VNODE_LOOKUP_NOFOLLOW 1
#define FREAD 0x10000000
#define FWRITE 0x20000000
#define CREATE 1
#define OP_MKDIR 1
#define LOCKPARENT 1
#define WILLBEDIR 1
#define UIO_SYSSPACE 0
#define UIO_READ 0
#define UIO_WRITE 1
#define IO_NOAUTH 0
#define IO_UNIT 0
#define MNT_WAIT 0
#define Z_WAITOK 0
#define EILSEQ_ 1
#define VDIR 2
#define CAST_USER_ADDR_T(x) (x)
#define __DECONST(t, v) ((t)(uintptr_t)(v))
struct nameidata { const char *path; vnode_t ni_dvp, ni_vp; struct { int cn_flags; } ni_cnd; }; struct vnode_attr { int va_type, va_mode; };
#define NDINIT(n, a, b, c, d, p, x) do { memset(n, 0, sizeof(*(n))); (n)->path = p; (void)(x); } while (0)
#define VATTR_INIT(v) memset(v, 0, sizeof(*(v)))
#define VATTR_SET(v, f, x) ((v)->f = (x))
static int open_vnodes;
static vnode_t mk(int fd, int dir) { vnode_t v = malloc(sizeof(*v)); v->fd = fd; v->dir = dir; open_vnodes++; return v; }
static void vnode_put(vnode_t v) { if (v->fd >= 0) close(v->fd); free(v); open_vnodes--; }
static int vnode_vtype(vnode_t v) { return v->dir ? VDIR : 1; }
static int vnode_lookup(const char *p, int f, vnode_t *v, vfs_context_t c) { struct stat s; (void)f; (void)c;
	if (lstat(at(p), &s)) return errno; *v = mk(-1, S_ISDIR(s.st_mode)); return 0; }
static int namei(struct nameidata *n) { char up[512]; struct stat s; strcpy(up, at(n->path)); *strrchr(up, '/') = 0;
	if (stat(up, &s)) return errno; n->ni_dvp = mk(-1, 1); if (vnode_lookup(n->path, 0, &n->ni_vp, NULL)) n->ni_vp = NULL; return 0; }
static void nameidone(struct nameidata *n) { (void)n; }
static int vn_create(vnode_t d, vnode_t *v, struct nameidata *n, struct vnode_attr *a, int x, int y, void *z, vfs_context_t c) { (void)d; (void)x; (void)y; (void)z; (void)c;
	assert(a->va_type == VDIR); if (mkdir(at(n->path), a->va_mode)) return errno; *v = mk(-1, 1); return 0; }
static int vnode_open(const char *p, int f, int mode, int x, vnode_t *v, vfs_context_t c) { (void)x; (void)c;
	int fd = open(at(p), (f & FWRITE ? O_WRONLY : O_RDONLY) | (f & O_CREAT) | O_NOFOLLOW, mode); if (fd < 0) return errno; *v = mk(fd, 0); return 0; }
static void vnode_close(vnode_t v, int f, vfs_context_t c) { (void)f; (void)c; vnode_put(v); }
static int vnode_setsize(vnode_t v, off_t n, int f, vfs_context_t c) { (void)f; (void)c; return ftruncate(v->fd, n) ? errno : 0; }
static int VNOP_FSYNC(vnode_t v, int w, vfs_context_t c) { (void)v; (void)w; (void)c; return 0; }
#define vfs_context_ucred(c) NULL
#define vfs_context_proc(c) NULL
static vfs_context_t vfs_context_kernel(void) { return NULL; }
static int vn_rdwr(int rw, vnode_t v, caddr_t b, int n, off_t o, int s, int io, void *cr, int *resid, void *p) { (void)s; (void)io; (void)cr; (void)p;
	if (rw == UIO_WRITE && fail_write && --fail_write == 0) { n /= 2; if (pwrite(v->fd, b, n, o) < 0) return errno; return ENOSPC; }
	ssize_t g = rw == UIO_READ ? pread(v->fd, b, n, o) : pwrite(v->fd, b, n, o); if (g < 0) return errno; *resid = n - (int)g; return 0; }
#define kalloc_data(n, f) malloc(n)
#define kfree_data(p, n) free(p)
static int PE_parse_boot_argn(const char *n, void *v, int s) { assert(!strcmp(n, "s21audio") && s == 4); if (arg < 0) return 0; memcpy(v, &arg, 4); return 1; }
void sweet_mali_log_str(const char *s) { assert(!strncmp(s, "sweetaudio: S21AUD1 ", 20) && strlen(s) < 150); puts(s); }
int s21_rename(const char *a, const char *b) { char x[512]; strcpy(x, at(a)); if (fail_rename) return EIO; return rename(x, at(b)) ? errno : 0; }
'''
# a Mac's headers have some of these names already
SHIM = re.sub(r'^#define (\w+)', lambda m: ('' if m[1] == '_GNU_SOURCE' else '#undef %s\n' % m[1]) + m[0], SHIM, flags=re.M)
MAIN = r'''
int main(int c, char **v) { assert(c == 5); root = v[1]; arg = atoi(v[2]); fail_write = atoi(v[3]); fail_rename = atoi(v[4]); umask(0);
	s21_silent_audio(); assert(open_vnodes == 0); return 0; }
'''
HAL, VA = 'System/Library/Audio/Plug-Ins/HAL', 'Library/Audio/Plug-Ins/HAL'
DRV, PLUG = HAL + '/SweetAudio.driver', VA + '/VirtualAudio.plugin'
DRV_OFF, PLUG_OFF = HAL + '.disabled/SweetAudio.driver', VA + '.disabled/VirtualAudio.plugin'


def main():
    with tempfile.TemporaryDirectory() as d:
        p = lambda *a: os.path.join(d, *a)
        driver = bytes.fromhex('cffaedfe0c000001') + bytes(4) + b'\x08\0\0\0' + b'SweetAudio_Create' + bytes(range(256)) * 300
        open(p('SweetAudio'), 'wb').write(driver)
        plist = os.path.join(ROOT, 'audio/Info.plist')
        subprocess.run([sys.executable, os.path.join(ROOT, 'tools/audio_blob.py'), p('SweetAudio'), plist, p('blob.sh')], check=True)
        os.makedirs(p('bsd/dev'))
        subprocess.run(['bash', p('blob.sh')], cwd=d, check=True, env=dict(os.environ, MACHINE_CONFIG='SWEET'))
        open(p('bsd/dev/t.c'), 'w').write(SHIM + CODE + MAIN)
        subprocess.run([os.environ.get('CC', 'cc'), '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-misleading-indentation', '-fsanitize=undefined', '-g',
                        '-o', p('t'), p('bsd/dev/t.c')], check=True)
        bad = subprocess.run([sys.executable, os.path.join(ROOT, 'tools/audio_blob.py'), plist, plist, p('x.sh')], capture_output=True)
        assert bad.returncode != 0 and not os.path.exists(p('x.sh'))

        def fresh(name, plug=PLUG_OFF):
            r = p(name)
            for x in (HAL, HAL + '.disabled', VA, VA + '.disabled') + ((plug,) if plug else ()):
                os.makedirs(os.path.join(r, x))
            if plug:
                open(os.path.join(r, plug, 'VirtualAudio'), 'w').write('apple')
            return r

        def tree(r):
            out = {}
            for at, dirs, names in os.walk(r):
                for n in names:
                    f = os.path.join(at, n)
                    out[os.path.relpath(f, r)] = (open(f, 'rb').read(), os.stat(f).st_mode & 0o777)
                for n in dirs:
                    f = os.path.join(at, n)
                    out[os.path.relpath(f, r)] = os.stat(f).st_mode & 0o777
            return out

        def boot(r, arg, write=0, rename=0):
            said = subprocess.run([p('t'), r, str(arg), str(write), str(rename)], check=True, capture_output=True, text=True).stdout
            return said, tree(r)

        def whole(t):
            return t[DRV + '/SweetAudio'] == (driver, 0o755) and t[DRV + '/Info.plist'] == (open(plist, 'rb').read(), 0o644) and \
                t[DRV] == 0o755 and PLUG + '/VirtualAudio' in t and PLUG_OFF not in t

        r = fresh('a')
        before = tree(r)
        assert boot(r, -1) == ('', before) and boot(r, 7) == ('', before)
        said, t = boot(r, 1)
        assert 'installed' in said and whole(t)
        assert boot(r, 1) == (said, t) and boot(r, -1)[1] == t
        said, t0 = boot(r, 0)
        assert 'both aside' in said and DRV not in t0 and PLUG not in t0 and DRV_OFF + '/SweetAudio' in t0 and PLUG_OFF + '/VirtualAudio' in t0
        assert boot(r, 0)[1] == t0
        assert whole(boot(r, 1)[1])
        print('ok  installed, kept, undone and installed again')

        r = fresh('b', PLUG)                    # a root with the plug-in in place and no device
        assert whole(boot(r, 1)[1])
        r = fresh('c', None)
        assert 'nothing changed' in boot(r, 1)[0] and DRV not in tree(r)
        for n in (1, 2):                        # the plist's write, the driver's
            for plug in (PLUG_OFF, PLUG):
                r = fresh('d%d%s' % (n, plug == PLUG), plug)
                said, t = boot(r, 1, write=n)
                assert 'FAIL' in said and PLUG not in t and PLUG_OFF in t, said
                assert whole(boot(r, 1)[1])     # the next boot mends it
        r = fresh('e')
        said, t = boot(r, 1, rename=1)
        assert 'stays aside' in said and PLUG not in t
        r = fresh('f')
        boot(r, 1)
        said, t = boot(r, 0, rename=1)
        assert 'FAIL' in said and whole(t)      # the device stays while the plug-in does
        r = fresh('g')
        boot(r, 1)
        open(os.path.join(r, DRV, 'SweetAudio'), 'ab').write(b'tail')
        assert whole(boot(r, 1)[1])
        print('ok  VirtualAudio.plugin is never left without its device, and a damaged driver is written again')


if __name__ == '__main__':
    main()
