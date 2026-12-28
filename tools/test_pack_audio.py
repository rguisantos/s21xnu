#!/usr/bin/env python3
"""pack_audio.py with a made-up kernel that has kit 128's segments: python3 tools/test_pack_audio.py KIT128.zip"""
import gzip
import json
import os
import struct
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack_audio as p  # noqa: E402
import swap_kernel as sk  # noqa: E402


def macho(pay, note):
    """a 64-bit Mach-O with the segments and entry of a kit's payload, zeros inside, `note` at the end of the largest one"""
    segs = [(va, size) for va, size, _, _ in pay['segs']]
    n, first = len(segs), min(segs)[0]
    big = max(range(n), key=lambda i: segs[i][1])
    head = struct.pack('<8I', 0xfeedfacf, 0x100000c, 0, 2, n + 1, 72 * n + 288, 0, 0)
    body, cmds = bytearray(0x4000), b''
    for i, (va, size) in enumerate(segs):
        data = note.rjust(0x4000, b'\0') if i == big else bytes(min(size, 0x4000))
        off = 0 if va == first else len(body)
        if off:
            body += data
        cmds += struct.pack('<II16s4Q4I', 0x19, 72, b'__TEXT' if va == first else b'__SEG%d' % i, va, size, off, len(data), 5, 5, 0, 0)
    state = [0] * 34
    state[32] = pay['entry']
    body[:len(head) + len(cmds) + 288] = head + cmds + struct.pack('<4I', 5, 288, 6, 68) + struct.pack('<34Q', *state)
    return bytes(body)


def refused(what, *a):
    try:
        p.pack(*a)
    except SystemExit as e:
        print('ok  refused: %s (%s)' % (what, e))
        return
    raise AssertionError(what + ' was accepted')


def main():
    kit128 = sys.argv[1]
    with zipfile.ZipFile(kit128) as z:
        old = sk.read_payload(sk.split(gzip.decompress(z.read('kit128/' + p.BACK)))[3])
    with tempfile.TemporaryDirectory() as d:
        def kernel(name, marks, zipped=False):
            k, path = macho(old, b'\0'.join((b'sweet-boot-args',) + marks)), os.path.join(d, name)
            if zipped:
                with zipfile.ZipFile(path, 'w') as z:
                    z.writestr('kernel.development.sweet', k)
            else:
                with open(path, 'wb') as f:
                    f.write(k)
            return path, sk.sha(k)
        good, sha = kernel('good.zip', p.MARKS, True)
        out, no = os.path.join(d, 'out.zip'), os.path.join(d, 'no.zip')
        p.pack(kit128, good, out, sha)
        with zipfile.ZipFile(out) as z:
            z.extractall(os.path.join(d, 'x'))
            assert {n.split('/', 1)[1] for n in z.namelist()} == {'kit.json', 'LEIA-ME.txt', 'SHA256SUMS', p.BACK, 'audio1-boot.img.gz', 'audio0-boot.img.gz'}
            kits = json.loads(z.read('audio-mudo-1/kit.json'))['kits']
            assert len(kits) == 3
            for e, (image, args, _, _) in zip(kits, p.TESTS):
                b = gzip.decompress(z.read('audio-mudo-1/' + image))
                assert e['imagem'] == image and e['sha256'] == sk.sha(b) and p.extra(b) == args
                new = sk.split(b)[3]
                assert all(m in new for m in p.MARKS) and sk.read_payload(new)['cmdline'] == old['cmdline']
            assert sha in z.read('audio-mudo-1/LEIA-ME.txt').decode()
        subprocess.run(['sha256sum', '--quiet', '-c', 'SHA256SUMS'], cwd=os.path.join(d, 'x/audio-mudo-1'), check=True)
        print('ok  the package holds what its papers say')
        refused('a kernel without the device', kit128, kernel('old', p.MARKS[1:])[0], no)
        refused('another kernel than the one asked for', kit128, good, no, '0' * 64)
        keep, p.KIT128 = p.KIT128, '0' * 64
        refused('another BOOT', kit128, good, no)
        p.KIT128 = keep
        assert not os.path.exists(no)


if __name__ == '__main__':
    main()
