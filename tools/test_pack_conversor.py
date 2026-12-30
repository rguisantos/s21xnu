#!/usr/bin/env python3
"""pack_conversor.py with a made-up kernel that has kit 128's segments: python3 tools/test_pack_conversor.py KIT128.zip"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack_conversor as p  # noqa: E402
import swap_kernel as sk  # noqa: E402
from test_pack_audio import macho  # noqa: E402


def main():
    kit128 = sys.argv[1]
    patch = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../xnu/patches/0290-s21-scaler-422.patch')).read()
    assert all(m.decode() in patch for m in p.MARKS[:3]), 'the packer looks for a text that the patch no longer has'
    with zipfile.ZipFile(kit128) as z:
        old = sk.read_payload(sk.split(gzip.decompress(z.read('kit128/' + p.BACK)))[3])
    with tempfile.TemporaryDirectory() as d:
        def kernel(name, marks):
            k, path = macho(old, b'\0'.join((b'sweet-boot-args',) + marks)), os.path.join(d, name)
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('kernel.development.sweet', k)
            return path, sk.sha(k)
        good, sha = kernel('good.zip', p.MARKS)
        out, no = os.path.join(d, 'out.zip'), os.path.join(d, 'no.zip')
        p.pack(kit128, good, out, sha)
        with zipfile.ZipFile(out) as z:
            z.extractall(os.path.join(d, 'x'))
            assert {n.split('/', 1)[1] for n in z.namelist()} == {'kit.json', 'LEIA-ME.txt', 'SHA256SUMS', p.BACK, p.IMAGE}
            kits = json.loads(z.read(p.DIR + 'kit.json'))['kits']
            assert [k['imagem'] for k in kits] == [p.IMAGE, p.BACK] and kits[1]['sha256'] == p.KIT128
            assert p.extra(gzip.decompress(z.read(p.DIR + p.IMAGE))) == p.ARGS and sha in z.read(p.DIR + 'LEIA-ME.txt').decode()
        subprocess.run(['sha256sum', '--quiet', '-c', 'SHA256SUMS'], cwd=os.path.join(d, 'x', p.DIR), check=True)
        print('ok  the package holds what its papers say')
        for what, a in (('a kernel without 0290', (kernel('old.zip', p.MARKS[3:])[0], no)), ('another kernel than the one asked for', (good, no, '0' * 64))):
            try:
                p.pack(kit128, *a)
            except SystemExit as e:
                print('ok  refused: %s (%s)' % (what, e))
            else:
                raise AssertionError(what + ' was accepted')
        assert not os.path.exists(no)


if __name__ == '__main__':
    main()
