/*
 * appstored-wrap-mescal.c: s21xnu wrapper for appstored.
 *
 * Stock moved to appstored.real; this wrapper execs the .real after injecting
 * libmescal.dylib. Same prepend semantics as accountsd-wrap-mescal.
 */
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
extern char **environ;
static const char *DYLIB_MESCAL = "/var/local/sapd/libmescal.dylib";
static const char *REAL_BIN = "/System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored.real";
static void prepend_dyld(const char *lib) {
    const char *existing = getenv("DYLD_INSERT_LIBRARIES");
    char buf[PATH_MAX * 2];
    if (existing && existing[0]) snprintf(buf, sizeof(buf), "%s:%s", lib, existing);
    else                        snprintf(buf, sizeof(buf), "%s", lib);
    setenv("DYLD_INSERT_LIBRARIES", buf, 1);
}
int main(int argc, char *argv[]) {
    (void)argc;
    if (access(DYLIB_MESCAL, R_OK) == 0) prepend_dyld(DYLIB_MESCAL);
    argv[0] = (char *)REAL_BIN;
    execve(REAL_BIN, argv, environ);
    fprintf(stderr, "[appstored-wrap] execve(%s) errno=%d\n", REAL_BIN, errno);
    _exit(127);
}