/*
 * libs21net.dylib: starts /usr/bin/s21netrun once and does nothing else.
 *
 * launchd's job list is one compiled file in the iOS root, and this kit does not touch it. The kernel (0296) instead adds
 * this library to one long-lived daemon at its first start of a boot, as it already does for backboardd (0175) and for apps
 * (0197). Its constructor starts the runner in a session of its own, so the runner is not in the daemon's process group and
 * the daemon goes on as always. If the runner cannot be started, nothing else happens.
 */
#include <fcntl.h>
#include <spawn.h>
#include <sys/types.h>

#ifndef S21NET_RUNNER
#define S21NET_RUNNER "/usr/bin/s21netrun"
#endif

__attribute__((constructor)) static void
s21net_start(void)
{
	/* not the daemon's environment: that one has DYLD_INSERT_LIBRARIES */
	char *const argv[] = { (char *)S21NET_RUNNER, 0 }, *const env[] = { (char *)"PATH=/usr/bin:/bin:/usr/sbin:/sbin", 0 };
	posix_spawnattr_t a;
	posix_spawn_file_actions_t f;
	pid_t pid;

	if (posix_spawnattr_init(&a) != 0) {
		return;
	}
	if (posix_spawn_file_actions_init(&f) != 0) {
		posix_spawnattr_destroy(&a);
		return;
	}
	posix_spawn_file_actions_addopen(&f, 0, "/dev/null", O_RDONLY, 0);
	posix_spawn_file_actions_addopen(&f, 1, "/dev/null", O_WRONLY, 0);
	posix_spawn_file_actions_addopen(&f, 2, "/dev/null", O_WRONLY, 0);
#ifdef POSIX_SPAWN_CLOEXEC_DEFAULT
	posix_spawnattr_setflags(&a, POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT);
#else
	posix_spawnattr_setflags(&a, POSIX_SPAWN_SETSID);
#endif
	(void)posix_spawn(&pid, S21NET_RUNNER, &f, &a, argv, env);
	posix_spawn_file_actions_destroy(&f);
	posix_spawnattr_destroy(&a);
}
