#!/usr/bin/env python3
"""audio_blob.py SweetAudio Info.plist OUT.sh: the silent audio driver as a kernel patch script, for 0264.

OUT.sh (xnu/patches/0263-s21-sweetaudio-blob.sh) writes bsd/dev/s21_sweetaudio_blob.h. It is made in CI and never committed."""
import plistlib
import sys


def array(name, data):
    rows = (','.join(map(str, data[i:i + 32])) for i in range(0, len(data), 32))
    return 'static const uint8_t %s[%d] = {\n%s\n};\n' % (name, len(data), ',\n'.join(rows))


def main():
    driver, plist, out = sys.argv[1:]
    d, p = open(driver, 'rb').read(), open(plist, 'rb').read()
    # a 64-bit arm64 Mach-O bundle (MH_BUNDLE), not absurdly large
    if d[:8] != bytes.fromhex('cffaedfe0c000001') or d[12:16] != b'\x08\0\0\0' or len(d) > 1 << 20:
        raise SystemExit(driver + ': not an arm64 bundle')
    if plistlib.loads(p)['CFBundleExecutable'] != 'SweetAudio' or b'SweetAudio_Create' not in d:
        raise SystemExit('the driver and its Info.plist do not go together')
    with open(out, 'w') as f:
        f.write('#!/bin/bash\nset -euo pipefail\n[[ "${MACHINE_CONFIG:-}" == SWEET ]] || exit 0\n'
                "cat > bsd/dev/s21_sweetaudio_blob.h <<'EOF_BLOB'\n/* made by tools/audio_blob.py from audio/SweetAudio.c (MIT: audio/LICENSE.z3sios) */\n"
                '#include <stdint.h>\n' + array('sa_driver', d) + array('sa_plist', p) + 'EOF_BLOB\n')


if __name__ == '__main__':
    main()
