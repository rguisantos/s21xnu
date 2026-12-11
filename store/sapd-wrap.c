/*
 * sapd-wrap.c: s21xnu wrapper for sapd-ios.real.
 *
 * Raises active+inactive jetsam to 256 MB before execing sapd-ios.real
 * (Unicorn CoreFP emulation dies under InactiveHard 6 MB).
 */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
extern char **environ;
extern int memorystatus_control(uint32_t command, int32_t pid,
                                uint32_t flags, void *buffer, size_t buffersize);
#define MEMORYSTATUS_CMD_SET_MEMLIMIT_PROPERTIES 7
#define MEMORYSTATUS_MEMLIMIT_ATTR_FATAL         0x1
typedef struct {
    int32_t  memlimit_active;
    uint32_t memlimit_active_attr;
    int32_t  memlimit_inactive;
    uint32_t memlimit_inactive_attr;
} sweet_memlimit_props_t;
#define SAPD_MEMLIMIT_MB 256
#define SAPD_REAL_BIN    "/var/local/sapd/sapd-ios.real"
#define SAPD_HOME_DEF    "/var/local/sapd/sapd-home"
int main(int argc, char **argv) {
    (void)argc;
    sweet_memlimit_props_t p = {
        SAPD_MEMLIMIT_MB, MEMORYSTATUS_MEMLIMIT_ATTR_FATAL,
        SAPD_MEMLIMIT_MB, MEMORYSTATUS_MEMLIMIT_ATTR_FATAL
    };
    int rc = memorystatus_control(MEMORYSTATUS_CMD_SET_MEMLIMIT_PROPERTIES,
                                  getpid(), 0, &p, sizeof(p));
    if (rc != 0) fprintf(stderr, "[sapd-wrap] memorystatus_control rc=%d errno=%d (%s)\n",
                         rc, errno, strerror(errno));
    if (!getenv("SAPD_HOME")) setenv("SAPD_HOME", SAPD_HOME_DEF, 1);
    execve(SAPD_REAL_BIN, argv, environ);
    fprintf(stderr, "[sapd-wrap] execve(%s) errno=%d (%s)\n",
            SAPD_REAL_BIN, errno, strerror(errno));
    _exit(127);
}
