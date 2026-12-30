/*
 * s21netrun: runs /usr/bin/storeprobe (tools/store-netprobe/storeprobe.m, from PR 12) once Wi-Fi has an address, and says its lines.
 *
 * Started by libs21net.dylib. Standard output is /dev/null, where the kernel (0296) picks up what this program writes, takes only
 * lines that begin with "S21NET", and keeps them for the log that goes to the recovery. So: one line per write().
 *
 * What it says of its own ("S21NETRUN1 ..."): when it started, whether en0 got an address (never the address), the clock (a wrong
 * date breaks TLS), how the probe ended. The probe runs a second time, a minute later, only if the control site gave no HTTP answer.
 * It changes nothing in the system and asks for no privilege: as root it becomes "mobile", the user of the App Store, first.
 */
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#ifndef S21NET_PROBE
#define S21NET_PROBE "/usr/bin/storeprobe"
#endif
#ifndef S21NET_IF
#define S21NET_IF "en0"
#endif
#ifndef S21NET_SECOND           /* a second, in ms; the host test makes it short */
#define S21NET_SECOND 1000
#endif
#define WAIT_ADDRESS 240        /* s for Wi-Fi to join and get an address */
#define SETTLE       15         /* s more, for DNS and the route */
#define PROBE_LIMIT  120        /* s; the probe's own limits add up to about 80 */
#define AGAIN        60         /* s before the second and last round */
#define MOBILE       501

static void say(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void
say(const char *fmt, ...)
{
	char b[160];
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(b, sizeof(b) - 1, fmt, ap);
	va_end(ap);
	if (n < 0) {
		return;
	}
	if (n > (int)sizeof(b) - 2) {
		n = (int)sizeof(b) - 2;
	}
	b[n++] = '\n';
	(void)!write(1, b, (size_t)n);
}

static int64_t
now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void
rest(int seconds)
{
	int64_t end = now_ms() + (int64_t)seconds * S21NET_SECOND;

	/* log 162: this slept milliseconds for seconds, so the probe ran 15 ms after the address, not 15 s */
	for (int64_t left; (left = end - now_ms()) > 0;) {
		usleep((useconds_t)(left > 500 ? 500 : left) * 1000);
	}
}

/* usable addresses of the Wi-Fi interface, counted: no 169.254/16, no fe80::/10 */
static void
addresses(int *v4, int *v6)
{
	struct ifaddrs *all, *i;

	*v4 = *v6 = 0;
	if (getifaddrs(&all) != 0) {
		return;
	}
	for (i = all; i != NULL; i = i->ifa_next) {
		if (i->ifa_addr == NULL || strcmp(i->ifa_name, S21NET_IF) != 0 || !(i->ifa_flags & IFF_UP)) {
			continue;
		}
		if (i->ifa_addr->sa_family == AF_INET) {
			uint32_t a = ntohl(((struct sockaddr_in *)(void *)i->ifa_addr)->sin_addr.s_addr);
			*v4 += a != 0 && (a >> 16) != 0xa9fe;
		} else if (i->ifa_addr->sa_family == AF_INET6) {
			*v6 += !IN6_IS_ADDR_LINKLOCAL(&((struct sockaddr_in6 *)(void *)i->ifa_addr)->sin6_addr);
		}
	}
	freeifaddrs(all);
}

/* one line of the probe: said again if it is the probe's; true if it is an HTTP answer of the control site */
static int
take(const char *line)
{
	static const char control[] = "S21NET1 target=control http=";

	if (strncmp(line, "S21NET1 ", 8) != 0) {
		return 0;
	}
	say("%s", line);
	return strncmp(line, control, sizeof(control) - 1) == 0 && atoi(line + sizeof(control) - 1) > 0;
}

/* runs the probe and says its lines; true if the control site answered */
static int
round_of(int number)
{
	int p[2], status = 0, answered = 0, late = 0;
	int64_t t0 = now_ms(), end = t0 + PROBE_LIMIT * S21NET_SECOND;
	char line[256];
	size_t have = 0;
	pid_t pid;

	if (pipe(p) != 0) {
		say("S21NETRUN1 round=%d no pipe errno=%d", number, errno);
		return 1;
	}
	pid = fork();
	if (pid == 0) {
		char *const argv[] = { (char *)S21NET_PROBE, NULL };
		char *const env[] = { (char *)"HOME=/var/mobile", (char *)"PATH=/usr/bin:/bin", NULL };

		dup2(p[1], 1);
		close(p[0]);
		close(p[1]);
		execve(S21NET_PROBE, argv, env);
		_exit(127);
	}
	close(p[1]);
	if (pid < 0) {
		close(p[0]);
		say("S21NETRUN1 round=%d no process errno=%d", number, errno);
		return 1;
	}
	for (;;) {
		struct pollfd w = { .fd = p[0], .events = POLLIN };
		int64_t left = end - now_ms();
		char c[256];
		ssize_t n;

		if (left <= 0) {
			late = 1;
			kill(pid, SIGKILL);
			break;
		}
		if (poll(&w, 1, (int)left) <= 0) {
			continue;
		}
		n = read(p[0], c, sizeof(c));
		if (n < 0 && errno == EINTR) {
			continue;
		}
		if (n <= 0) {
			break;
		}
		for (ssize_t i = 0; i < n; i++) {
			if (c[i] != '\n') {
				if (have < sizeof(line) - 1) {
					line[have++] = c[i];
				}
				continue;
			}
			line[have] = '\0';
			answered |= take(line);
			have = 0;
		}
	}
	close(p[0]);
	/* closed its output but still there: it gets what is left of its time */
	while (!late && waitpid(pid, &status, WNOHANG) == 0) {
		if (now_ms() >= end) {
			late = 1;
			kill(pid, SIGKILL);
		}
		usleep(20000);
	}
	if (late) {
		(void)waitpid(pid, &status, 0);
	}
	say("S21NETRUN1 round=%d exit=%d signal=%d late=%d ms=%lld", number, WIFEXITED(status) ? WEXITSTATUS(status) : -1,
	    WIFSIGNALED(status) ? WTERMSIG(status) : 0, late, (long long)(now_ms() - t0));
	return answered;
}

int
main(void)
{
	int v4 = 0, v6 = 0, was = (int)getuid();
	int64_t t0 = now_ms();

	signal(SIGHUP, SIG_IGN);
	signal(SIGPIPE, SIG_IGN);
	if (was == 0 && (setgid(MOBILE) != 0 || setuid(MOBILE) != 0)) {
		say("S21NETRUN1 cannot become mobile errno=%d: not run", errno);
		return 1;
	}
	say("S21NETRUN1 start uid=%d was=%d", (int)getuid(), was);
	while (now_ms() - t0 < WAIT_ADDRESS * S21NET_SECOND) {
		addresses(&v4, &v6);
		if (v4 + v6 > 0) {
			break;
		}
		rest(2);
	}
	/* with no address the probe still runs: its errors are the finding */
	say("S21NETRUN1 wifi v4=%d v6=%d waited_ms=%lld", v4, v6, (long long)(now_ms() - t0));
	rest(SETTLE);
	addresses(&v4, &v6);
	say("S21NETRUN1 clock=%lld v4=%d v6=%d", (long long)time(NULL), v4, v6);
	if (!round_of(1)) {
		rest(AGAIN);
		addresses(&v4, &v6);
		say("S21NETRUN1 again v4=%d v6=%d", v4, v6);
		(void)round_of(2);
	}
	say("S21NETRUN1 done");
	return 0;
}
