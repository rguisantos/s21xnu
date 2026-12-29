#!/usr/bin/env python3
"""net_blob.py libs21net.dylib s21netrun storeprobe OUT.sh: the network test's three programs as a kernel patch script, for 0296.

OUT.sh (xnu/patches/0295-s21-net-blob.sh) writes bsd/dev/s21_net_blob.h. It is made in CI and never committed."""
import hashlib
import sys

FILES = (       # name in the kernel, Mach-O type, text it must have
    ('net_lib', 6, b'/usr/bin/s21netrun'),
    ('net_run', 2, b'S21NETRUN1 start'),
    ('net_probe', 2, b'S21NET1 start'),
)
MOST = 1 << 20


def array(name, data):
    rows = (','.join(map(str, data[i:i + 32])) for i in range(0, len(data), 32))
    return 'static const uint8_t %s[%d] = {\n%s\n};\n' % (name, len(data), ',\n'.join(rows))


def main():
    *paths, out = sys.argv[1:]
    if len(paths) != len(FILES):
        raise SystemExit(__doc__)
    body = ''
    for path, (name, kind, text) in zip(paths, FILES):
        with open(path, 'rb') as f:
            d = f.read()
        # 64-bit, arm64 for every CPU (not arm64e), a program or a library, and with its text
        if d[:12] != bytes.fromhex('cffaedfe0c00000100000000') or d[12:16] != bytes((kind, 0, 0, 0)) or text not in d or len(d) > MOST:
            raise SystemExit(path + ': not the arm64 file that was expected')
        body += '/* %s */\n' % hashlib.sha256(d).hexdigest() + array(name, d)
    with open(out, 'w') as f:
        f.write('#!/bin/bash\nset -euo pipefail\n[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0\n'
                "cat > bsd/dev/s21_net_blob.h <<'EOF_BLOB'\n"
                '/* made by tools/net_blob.py from userland/netrun and tools/store-netprobe */\n#include <stdint.h>\n' + body + 'EOF_BLOB\n')


if __name__ == '__main__':
    main()
