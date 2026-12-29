#!/usr/bin/env python3
"""tools/camera/make_kit.py with a made-up kernel in the real kit 126 image: test_camera_kit.py CAMERA-N.zip"""
import gzip
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'camera')]
import make_kit as mk  # noqa: E402
import swap_kernel as sk  # noqa: E402

src = open(os.path.join(HERE, 'test_swap_kernel.py')).read()
ns = {'struct': __import__('struct'), 'BASE': 0xfffffe0007004000}
exec(src[src.index('def macho('):src.index('def footer(')], ns)

prev = sys.argv[1]
with zipfile.ZipFile(prev) as z:
    back = gzip.decompress(z.read('camera/kit126-boot.img.gz'))
count = len(sk.read_payload(sk.split(back)[3])['segs'])
good = ns['macho'](0x10, [0xc000] + [0x4000] * (count - 1), b' '.join(mk.MARKS))


def refused(why, *a):
    try:
        mk.build(prev, *a, 's21cam=3 s21camrun=3', 3, 1)
    except SystemExit as e:
        assert why in str(e), str(e)
        return
    raise AssertionError('not refused: ' + why)


for k in (good, gzip.compress(good)):
    files, info = mk.build(prev, k, mk.sha(good), 's21cam=3 s21camrun=3', 3, 1)
with tempfile.TemporaryDirectory() as d:
    out = os.path.join(d, 'k.zip')
    with zipfile.ZipFile(out, 'w') as z:
        for n, b in files.items():
            z.writestr('camera/' + n, b)
    mk.check(out)
assert '@' not in files['LEIA-ME.txt'].decode()
refused('not the one asked for', good, '0' * 64)
bad = good.replace(b'S21CAM3', b'S21CAMx')
refused('lacks S21CAM3', bad, mk.sha(bad))
print('camera kit: ok')
