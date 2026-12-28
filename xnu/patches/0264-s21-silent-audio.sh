#!/bin/bash
# S21 Ultra: the silent audio device (audio/SweetAudio.c) put into the iOS root by the kernel, boot-arg s21audio.
# dxb runs patches/*.sh from the XNU source root before applying *.patch. The driver's bytes come from
# 0263-s21-sweetaudio-blob.sh, which tools/audio_blob.py makes in CI from the driver built in the same run.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/s21_silent_audio.c <<'EOF_SWEET_SRC'
/*
 * An audio output for iOS on the S21 Ultra, one that drops what it is given: without any, a film's clock never starts and
 * Safari shows the first picture for ever (audio/SweetAudio.c says why; seen on this phone in log 139).
 *
 * The root image was made without it: tools/s21-root-fixes.py puts Apple's VirtualAudio.plugin aside, which crashes
 * mediaserverd when there is no device under it. Making and writing a new root is gigabytes. This does the same two things to the
 * root that is there, before launchd starts:
 *
 *   s21audio=1  writes SweetAudio.driver (in this kernel) to /System/Library/Audio/Plug-Ins/HAL, reads it back, and only
 *               then moves VirtualAudio.plugin back to its place
 *   s21audio=0  moves both aside again, VirtualAudio.plugin first
 *   none        touches nothing
 *
 * What it does stays in the root for later kits. Nothing is deleted, and a second boot with the same argument changes nothing.
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/namei.h>
#include <sys/vnode.h>
#include <sys/vnode_internal.h>
#include <sys/mount.h>
#include <sys/fcntl.h>
#include <sys/kauth.h>
#include <sys/proc.h>
#include <sys/uio.h>
#include <kern/kalloc.h>
#include <pexpert/pexpert.h>
#include <libkern/libkern.h>
#include <stdarg.h>
#include "s21_sweetaudio_blob.h"        /* sa_driver[], sa_plist[] */

extern void sweet_mali_log_str(const char *s);
extern int s21_rename(const char *from, const char *to);        /* vfs_syscalls.c, 0265 */
void s21_silent_audio(void);

#define SA_HAL          "/System/Library/Audio/Plug-Ins/HAL"
#define SA_DRIVER       SA_HAL "/SweetAudio.driver"
#define SA_VA_DIR       "/Library/Audio/Plug-Ins/HAL"
#define SA_VA           SA_VA_DIR "/VirtualAudio.plugin"
#define SA_ASIDE        ".disabled"
#define SA_DRIVER_ASIDE SA_HAL SA_ASIDE "/SweetAudio.driver"
#define SA_VA_ASIDE     SA_VA_DIR SA_ASIDE "/VirtualAudio.plugin"

static void
sa_log(const char *fmt, ...)
{
	char b[180];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	sweet_mali_log_str(b);
}

static bool
sa_there(const char *path, vfs_context_t ctx)
{
	vnode_t vp = NULLVP;

	if (vnode_lookup(path, VNODE_LOOKUP_NOFOLLOW, &vp, ctx) != 0) {
		return false;
	}
	vnode_put(vp);
	return true;
}

/* a directory, 0755, if it is not there (0210's bundle_mkdir) */
static int
sa_mkdir(const char *path, vfs_context_t ctx)
{
	struct nameidata nd;
	struct vnode_attr va;
	vnode_t dvp, vp;
	int e;

	NDINIT(&nd, CREATE, OP_MKDIR, LOCKPARENT, UIO_SYSSPACE, CAST_USER_ADDR_T(path), ctx);
	nd.ni_cnd.cn_flags |= WILLBEDIR;
	e = namei(&nd);
	if (e) {
		return e;
	}
	dvp = nd.ni_dvp;
	vp = nd.ni_vp;
	if (vp == NULLVP) {
		VATTR_INIT(&va);
		VATTR_SET(&va, va_type, VDIR);
		VATTR_SET(&va, va_mode, 0755);
		e = vn_create(dvp, &vp, &nd, &va, 0, 0, NULL, ctx);
	} else if (vnode_vtype(vp) != VDIR) {
		e = ENOTDIR;
	}
	nameidone(&nd);
	if (vp != NULLVP) {
		vnode_put(vp);
	}
	vnode_put(dvp);
	return e;
}

/* 0 when the file holds exactly these bytes */
static int
sa_check(const char *path, const uint8_t *data, uint32_t bytes, vfs_context_t ctx)
{
	uint8_t *buf = kalloc_data(bytes + 1, Z_WAITOK);
	vnode_t vp = NULLVP;
	int resid = 0, e;

	if (buf == NULL) {
		return ENOMEM;
	}
	e = vnode_open(path, FREAD | O_NOFOLLOW, 0, 0, &vp, ctx);
	if (e == 0) {
		e = vn_rdwr(UIO_READ, vp, (caddr_t)buf, (int)bytes + 1, 0, UIO_SYSSPACE, IO_NOAUTH, vfs_context_ucred(ctx), &resid,
		    vfs_context_proc(ctx));
		if (e == 0 && (resid != 1 || memcmp(buf, data, bytes) != 0)) {
			e = EILSEQ;
		}
		vnode_close(vp, FREAD, ctx);
	}
	kfree_data(buf, bytes + 1);
	return e;
}

static int
sa_write(const char *path, const uint8_t *data, uint32_t bytes, int mode, vfs_context_t ctx)
{
	vnode_t vp = NULLVP;
	int resid = 0, e;

	if (sa_check(path, data, bytes, ctx) == 0) {
		return 0;
	}
	e = vnode_open(path, O_CREAT | FWRITE | O_NOFOLLOW, mode, 0, &vp, ctx);
	if (e) {
		return e;
	}
	e = vn_rdwr(UIO_WRITE, vp, __DECONST(caddr_t, data), (int)bytes, 0, UIO_SYSSPACE, IO_NOAUTH | IO_UNIT, vfs_context_ucred(ctx),
	    &resid, vfs_context_proc(ctx));
	if (e == 0 && resid != 0) {
		e = EIO;
	}
	if (e == 0) {
		e = vnode_setsize(vp, (off_t)bytes, 0, ctx);    /* O_TRUNC does nothing here (0193) */
	}
	if (e == 0) {
		e = VNOP_FSYNC(vp, MNT_WAIT, ctx);
	}
	vnode_close(vp, FWRITE, ctx);
	return e ? e : sa_check(path, data, bytes, ctx);
}

static void
sa_install(vfs_context_t ctx)
{
	int e;

	if (!sa_there(SA_VA, ctx) && !sa_there(SA_VA_ASIDE, ctx)) {
		sa_log("sweetaudio: S21AUD1 no VirtualAudio.plugin in this root: nothing changed");
		return;
	}
	if (!sa_there(SA_DRIVER, ctx) && sa_there(SA_DRIVER_ASIDE, ctx)) {
		(void)s21_rename(SA_DRIVER_ASIDE, SA_DRIVER);
	}
	e = sa_mkdir(SA_DRIVER, ctx);
	if (e == 0) {
		e = sa_write(SA_DRIVER "/Info.plist", sa_plist, sizeof(sa_plist), 0644, ctx);
	}
	if (e == 0) {
		e = sa_write(SA_DRIVER "/SweetAudio", sa_driver, sizeof(sa_driver), 0755, ctx);
	}
	if (e) {
		/* VirtualAudio.plugin must not run without a device under it */
		sa_log("sweetaudio: S21AUD1 FAIL: the driver was not written (%d)", e);
		if (sa_there(SA_VA, ctx) && !sa_there(SA_VA_ASIDE, ctx)) {
			(void)sa_mkdir(SA_VA_DIR SA_ASIDE, ctx);
			e = s21_rename(SA_VA, SA_VA_ASIDE);
			sa_log("sweetaudio: S21AUD1 VirtualAudio.plugin aside (%d)", e);
		}
		return;
	}
	if (!sa_there(SA_VA, ctx)) {
		e = sa_mkdir(SA_VA_DIR, ctx);
		if (e == 0) {
			e = s21_rename(SA_VA_ASIDE, SA_VA);
		}
	}
	if (e) {
		sa_log("sweetaudio: S21AUD1 FAIL: VirtualAudio.plugin stays aside (%d)", e);
		return;
	}
	sa_log("sweetaudio: S21AUD1 installed: SweetAudio.driver %u bytes, VirtualAudio.plugin in place", (unsigned)sizeof(sa_driver));
}

static void
sa_remove(vfs_context_t ctx)
{
	int e = 0, d = 0;

	if (sa_there(SA_VA, ctx)) {
		e = sa_mkdir(SA_VA_DIR SA_ASIDE, ctx);
		if (e == 0) {
			e = sa_there(SA_VA_ASIDE, ctx) ? EEXIST : s21_rename(SA_VA, SA_VA_ASIDE);
		}
	}
	/* the device goes only once nothing needs it */
	if (e == 0 && sa_there(SA_DRIVER, ctx)) {
		d = sa_mkdir(SA_HAL SA_ASIDE, ctx);
		if (d == 0) {
			d = sa_there(SA_DRIVER_ASIDE, ctx) ? EEXIST : s21_rename(SA_DRIVER, SA_DRIVER_ASIDE);
		}
	}
	sa_log("sweetaudio: S21AUD1 %s (VirtualAudio.plugin %d, SweetAudio.driver %d)", e || d ? "FAIL: not all aside" : "both aside", e, d);
}

void
s21_silent_audio(void)
{
	vfs_context_t ctx = vfs_context_kernel();
	int on = -1;

	if (!PE_parse_boot_argn("s21audio", &on, sizeof(on)) || (on != 0 && on != 1)) {
		return;
	}
	if (on) {
		sa_install(ctx);
	} else {
		sa_remove(ctx);
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/s21_silent_audio.c' bsd/conf/files || printf 'bsd/dev/s21_silent_audio.c\t\tstandard\n' >> bsd/conf/files
