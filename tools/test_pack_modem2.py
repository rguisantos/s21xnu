#!/usr/bin/env python3
"""tools/pack_modem2.py with a made-up kernel in the published kit 127: what goes in, what comes back, what is refused.

  test_pack_modem2.py KIT127.zip      (private s21-kits, kits/kit127.zip)
"""
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
KIT, sys.argv = sys.argv[1], sys.argv[:1]
from test_swap_kernel import macho  # noqa: E402  (runs that test as well)
import pack_modem2 as pm  # noqa: E402
import swap_kernel as sk  # noqa: E402


def refused(why, *a):
    try:
        pm.pack(*a)
    except SystemExit as e:
        assert why in str(e), (why, str(e))
        return
    raise AssertionError('not refused: ' + why)


def zipped(**files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in files.items():
            z.writestr(n.replace('__', '.'), data)
    return b.getvalue()


with zipfile.ZipFile(KIT) as z:
    old = gzip.decompress(z.read('kit127/kit126-boot.img.gz'))
    now = gzip.decompress(z.read('kit127/kit127-boot.img.gz'))
segments = len(sk.read_payload(sk.split(old)[3])['segs'])

with tempfile.TemporaryDirectory() as d:
    def w(name, data):
        p = os.path.join(d, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    kernel = macho(0x40, [0xc000] + [0x4000] * (segments - 1), b'sweet-boot-args ' + b' '.join(pm.MARKS))
    good = hashlib.sha256(kernel).hexdigest()
    name = pm.KERNEL.replace('.', '__')
    out = os.path.join(d, 'modem-2.zip')
    r = pm.pack(KIT, w('k.zip', zipped(**{name: kernel, 'SHA256SUMS': '%s  ./%s\n' % (good, pm.KERNEL)})), out)
    assert r['kernel'] == good and 'SHA256SUMS' in r['where']
    with zipfile.ZipFile(out) as z:
        kits = json.loads(z.read('modem/kit.json'))['kits']
        new = gzip.decompress(z.read('modem/' + kits[0]['imagem']))
        assert gzip.decompress(z.read('modem/' + kits[1]['imagem'])) == now and kits[1]['sha256'] == pm.KIT127
        for ln in z.read('modem/SHA256SUMS').decode().splitlines():
            h, n = ln.split()
            assert hashlib.sha256(z.read('modem/' + n)).hexdigest() == h
        assert good in z.read('modem/LEIA-ME.txt').decode()
    a, b = sk.split(old), sk.split(new)
    assert a[1] == b[1] and sk.read_payload(a[3])['cmdline'] == sk.read_payload(b[3])['cmdline']
    assert pm.extra(old) == [] and pm.extra(new) == ['s21cp=2'] and b'S21CP2' in b[3] and b'S21CP2' not in a[3]

    n = os.path.join(d, 'no.zip')
    refused('does not match', KIT, w('bad.zip', zipped(**{name: kernel, 'SHA256SUMS': '%s  ./%s\n' % ('0' * 64, pm.KERNEL)})), n)
    refused('S21CP2', KIT, w('k1', kernel.replace(b'S21CP2', b'S21CPx')), n)
    refused('one expected', KIT, w('empty.zip', zipped(other=b'x')), n)
    refused('not the published', KIT, w('k', kernel), n, '0' * 64)
    assert not os.path.exists(n)
print('pack_modem2: ok')
