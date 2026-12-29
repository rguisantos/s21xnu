#!/bin/bash
# S21 Ultra: the public network test (tools/store-netprobe/storeprobe.m) run once inside iOS, boot-arg s21net.
# dxb runs patches/*.sh from the XNU source root before applying *.patch. The programs' bytes come from 0295-s21-net-blob.sh, which
# tools/net_blob.py makes in CI from what was built in the same run. The hooks are in 0297.
set -euo pipefail

[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0
[[ -f bsd/conf/files ]] || exit 1

cat > bsd/dev/s21_net_probe.c <<'EOF_SWEET_SRC'
/*
 * The App Store opens empty on this phone. storeprobe says whether an ordinary program in iOS can resolve names and speak HTTPS to
 * a public site, to the App Store's public pages and to Apple's public search. Something has to put it into the root, start it once
 * and bring its lines to the log:
 *
 *   s21net=1  before launchd starts, writes three files of this kernel to /usr/bin (each read back) and arms the rest
 *   s21net=0  deletes those three files, and nothing else
 *   none      touches nothing
 *
 * Start: launchd's job list stays as it is. One daemon that is there anyway gets DYLD_INSERT_LIBRARIES=/usr/bin/libs21net.dylib at
 * exec, as backboardd (0175) and apps (0197) already do. The library starts /usr/bin/s21netrun, which waits for Wi-Fi and runs
 * storeprobe. The first daemon of nd_hosts to start gets it. Until the runner has said a line, another may get it 20 s later, three
 * in all, so a daemon that the library upsets starts clean the next time. bluetoothd is the reserve: logs 156 to 158 show it
 * starting again several times a boot; it is used only from 40 s on.
 *
 * Lines: the runner writes to /dev/null. What s21netrun writes there and begins with "S21NET" goes to the log and to a room of its
 * own, said again before the recovery (the 128 KiB ring holds only the last minutes). Nothing else is taken, and only while armed.
 */
#if defined(ARM64_BOARD_CONFIG_SWEET)
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/proc.h>
#include <sys/uio.h>
#include <sys/vnode.h>
#include <pexpert/pexpert.h>
#include <libkern/libkern.h>
#include <libkern/OSAtomic.h>
#include <stdarg.h>
#include "s21_net_blob.h"       /* net_lib[], net_run[], net_probe[] */

extern void sweet_mali_log_str(const char *s);
extern void s21_plog(const char *line);
/* s21_silent_audio.c (0264), shared by 0297 */
extern bool sa_there(const char *path, vfs_context_t ctx);
extern int sa_write(const char *path, const uint8_t *data, uint32_t bytes, int mode, vfs_context_t ctx);
extern int s21_unlink(const char *path);        /* vfs_syscalls.c, 0297 */

void s21_net_install(void);
int s21_net_env(const char *path, int pid, const char **extra);
int s21_net_write(struct uio *uio, int *took);
void s21_net_keep_dump(void);

#define NET_LIB         "/usr/bin/libs21net.dylib"
#define NET_RUN         "/usr/bin/s21netrun"
#define NET_PROBE       "/usr/bin/storeprobe"
#define NET_GIVEN_MOST  3
#define NET_APART       20      /* s between two daemons */
#define NET_RESERVE     40      /* s before bluetoothd may get it */

static const char *const net_hosts[] = { "/usr/libexec/dasd", "/usr/libexec/lockdownd", "/usr/libexec/locationd" };
static const char net_reserve[] = "/usr/sbin/bluetoothd";

static int net_armed;
static volatile SInt32 net_given;
static volatile int net_heard;
static time_t net_t0, net_last;
static char net_keep[4096];
static volatile SInt32 net_keep_len;

static void
net_say(const char *line)
{
	SInt32 n = (SInt32)strlen(line), at = OSAddAtomic(n + 1, &net_keep_len);

	sweet_mali_log_str(line);
	if (at >= 0 && at + n + 1 <= (SInt32)sizeof(net_keep)) {
		memcpy(net_keep + at, line, (size_t)n);
		net_keep[at + n] = '\n';
	}
}

static void net_log(const char *fmt, ...) __printflike(1, 2);
static void
net_log(const char *fmt, ...)
{
	char b[150];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	net_say(b);
}

static time_t
net_now(void)
{
	struct timeval t;

	microuptime(&t);
	return t.tv_sec;
}

static int
net_remove(vfs_context_t ctx)
{
	static const char *const all[] = { NET_LIB, NET_RUN, NET_PROBE };
	int bad = 0;

	for (unsigned i = 0; i < sizeof(all) / sizeof(all[0]); i++) {
		int e = sa_there(all[i], ctx) ? s21_unlink(all[i]) : 0;

		if (e != 0 || sa_there(all[i], ctx)) {
			net_log("S21NETK FAIL: %s was not deleted (%d)", all[i], e);
			bad++;
		}
	}
	return bad;
}

/* from bsdinit_task(), the root mounted and launchd not started */
void
s21_net_install(void)
{
	vfs_context_t ctx = vfs_context_kernel();
	int on = -1, e;

	if (!PE_parse_boot_argn("s21net", &on, sizeof(on)) || (on != 0 && on != 1)) {
		return;
	}
	if (on == 0) {
		if (net_remove(ctx) == 0) {
			net_log("S21NETK removed: nothing of the network test is in this root");
		}
		return;
	}
	e = sa_write(NET_PROBE, net_probe, sizeof(net_probe), 0755, ctx);
	if (e == 0) {
		e = sa_write(NET_RUN, net_run, sizeof(net_run), 0755, ctx);
	}
	if (e == 0) {
		e = sa_write(NET_LIB, net_lib, sizeof(net_lib), 0755, ctx);
	}
	if (e != 0) {
		net_log("S21NETK FAIL: the files were not written (%d): no test", e);
		(void)net_remove(ctx);
		return;
	}
	net_t0 = net_now();
	net_armed = 1;
	net_log("S21NETK installed: storeprobe %u, runner %u, starter %u bytes", (unsigned)sizeof(net_probe), (unsigned)sizeof(net_run),
	    (unsigned)sizeof(net_lib));
}

/* from s21_eagl_env(): 1 when this process is the one that gets the starter */
int
s21_net_env(const char *path, int pid, const char **extra)
{
	SInt32 n = net_given;
	time_t up;
	bool host = false;

	if (!net_armed || net_heard || n >= NET_GIVEN_MOST) {
		return 0;
	}
	up = net_now() - net_t0;
	for (unsigned i = 0; i < sizeof(net_hosts) / sizeof(net_hosts[0]); i++) {
		host = host || strcmp(path, net_hosts[i]) == 0;
	}
	host = host || (up >= NET_RESERVE && strcmp(path, net_reserve) == 0);
	if (!host || (n > 0 && up - net_last < NET_APART) || !OSCompareAndSwap((UInt32)n, (UInt32)n + 1, (volatile UInt32 *)&net_given)) {
		return 0;
	}
	net_last = up;
	extra[0] = "DYLD_INSERT_LIBRARIES=" NET_LIB;
	net_log("S21NETK %s (pid %d) starts it, %d of %d, at %ld s", strrchr(path, '/') + 1, pid, (int)n + 1, NET_GIVEN_MOST, (long)up);
	return 1;
}

/* from mmrw(), a write to /dev/null: *took says that some of it was ours and has been read */
int
s21_net_write(struct uio *uio, int *took)
{
	char name[32], b[256], *p, *end;
	int c, error;

	*took = 0;
	if (!net_armed) {
		return 0;
	}
	proc_selfname(name, sizeof(name));
	if (strcmp(name, "s21netrun") != 0) {
		return 0;
	}
	c = (int)MIN(uio_curriovlen(uio), sizeof(b) - 1);
	if (c <= 0) {
		return 0;
	}
	error = uiomove(b, c, uio);
	if (error) {
		return error;
	}
	*took = 1;
	b[c] = '\0';
	for (p = b; p < b + c; p = end + 1) {
		for (end = p; end < b + c && *end != '\n'; end++) {
			if (*end < ' ' || *end > '~') {
				*end = '?';
			}
		}
		*end = '\0';
		if (end - p > 150) {
			p[150] = '\0';
		}
		if (strncmp(p, "S21NET", 6) == 0) {
			net_heard = 1;
			net_say(p);
		}
	}
	return 0;
}

/* last in sweet_mali_keep_dump(): the whole test once more at the end of the ring */
void
s21_net_keep_dump(void)
{
	char ln[160];
	uint32_t i = 0, end = MIN((uint32_t)net_keep_len, (uint32_t)sizeof(net_keep));

	while (i < end) {
		uint32_t n = 0;

		while (i < end && net_keep[i] != '\n' && n < sizeof(ln) - 1) {
			ln[n++] = net_keep[i++];
		}
		ln[n] = '\0';
		i++;
		if (n != 0) {
			s21_plog(ln);
		}
	}
}
#endif /* ARM64_BOARD_CONFIG_SWEET */
EOF_SWEET_SRC

grep -q 'bsd/dev/s21_net_probe.c' bsd/conf/files || printf 'bsd/dev/s21_net_probe.c\t\t\tstandard\n' >> bsd/conf/files
