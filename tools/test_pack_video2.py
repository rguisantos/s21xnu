#!/usr/bin/env python3
"""pack_video2.py with a made-up kernel that has kit 127's segments: python3 tools/test_pack_video2.py KIT127.zip BAREMETAL

Checks the package the owner would get, and that a wrong kernel, a wrong BOOT or a changed library is refused."""
import gzip
import json
import os
import struct
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack_video2 as p  # noqa: E402
import swap_kernel as sk  # noqa: E402


def refused(what, *a):
    try:
        p.pack(*a)
    except (SystemExit, ValueError, KeyError) as e:
        print('ok  refused: %s (%s)' % (what, e))
        return
    raise AssertionError(what + ' was accepted')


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


def main():
    kit127, baremetal = sys.argv[1:]
    with zipfile.ZipFile(kit127) as z:
        img = gzip.decompress(z.read([n for n in z.namelist() if n.endswith(p.BACK)][0]))
    old = sk.read_payload(sk.split(img)[3])
    with tempfile.TemporaryDirectory() as d:
        def files(name, k, lib=b'library', sums=None):
            path = os.path.join(d, name)
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr(p.KERNEL, k)
                z.writestr(p.LIB, lib)
                z.writestr('SHA256SUMS', sums or '%s  %s\n%s  %s\n' % (sk.sha(k), p.KERNEL, sk.sha(lib), p.LIB))
            return path
        new, before = (macho(old, b'\0'.join((b'sweet-boot-args',) + m)) for m in (p.MARKS, p.MARKS[1:]))
        out = os.path.join(d, 'out.zip')
        p.pack(kit127, files('good.zip', new), baremetal, out)
        with zipfile.ZipFile(out) as z:
            names = {n.split('/', 1)[1] for n in z.namelist()}
            assert names == {'kit.json', 'LEIA-ME.txt', 'SHA256SUMS', 'firmware.sh', p.LIB, p.BACK, 'video5-boot.img.gz', 'video4w-boot.img.gz'} \
                | {'ferramentas/' + t for t in p.TOOLS}, names
            assert not any('mfc_fw' in n for n in names)        # Samsung's file is taken from the phone, never packed
            for line in z.read('video-chip-2/SHA256SUMS').decode().splitlines():
                h, n = line.split('  ')
                assert sk.sha(z.read('video-chip-2/' + n)) == h, n
            for e, (image, args, _, _) in zip(json.loads(z.read('video-chip-2/kit.json'))['kits'], p.TESTS):
                b = gzip.decompress(z.read('video-chip-2/' + image))
                assert e['imagem'] == image and e['sha256'] == sk.sha(b) and p.extra(b) == args
                assert all(m in sk.split(b)[3] for m in p.MARKS)
            z.extractall(os.path.join(d, 'x'))
        print('ok  the package holds what its papers say')
        assert os.system('cd %s/x/video-chip-2 && sha256sum -c SHA256SUMS >/dev/null && bash -n firmware.sh' % d) == 0
        print('ok  its sums and script check in a shell')
        no = os.path.join(d, 'no.zip')
        refused('a kernel without step 5', kit127, files('old.zip', before), baremetal, no)
        refused('a library that changed', kit127, files('lib.zip', new, b'other', '%s  %s\n%s  %s\n' % (sk.sha(new), p.KERNEL, sk.sha(b'library'), p.LIB)),
                baremetal, no)
        assert not os.path.exists(no)
        keep, p.KIT127 = p.KIT127, '0' * 64
        refused('another BOOT', kit127, files('b.zip', new), baremetal, no)
        p.KIT127 = keep


if __name__ == '__main__':
    main()
