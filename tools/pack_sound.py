#!/usr/bin/env python3
"""Make the loudspeaker test kit:  pack_sound.py KIT126.zip KERNEL OUT.zip --run ID --sha256 HASH

KIT126.zip is the kit as delivered; KERNEL is kernel.development.sweet or the zip GitHub gives for the kernel-ID artifact.
HASH is the kernel's, from the run's notes. The step 1 image is kit 126's BOOT with this kernel and s21snd=1; steps 2-4 are made on
the phone by preparar.sh, with the phone's own firmware file. Nothing but the kernel and the ADT may differ from kit 126."""
import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swap_kernel  # noqa: E402

BASE = '2e90c942d8df5993531b3f1d307aa43661e480cbd438119e4e6993b50cf550f2'
DOCS = os.path.join(HERE, '..', 'docs', 'kit-alto-falante')
need, sha = swap_kernel.need, swap_kernel.sha


def member(z, end):
    names = [n for n in z.namelist() if n.endswith(end)]
    need(len(names) == 1, 'one %s expected in %s' % (end, z.filename))
    return z.read(names[0])


def main():
    ap = argparse.ArgumentParser()
    for a in ('kit126', 'kernel', 'out'):
        ap.add_argument(a)
    ap.add_argument('--run', required=True)
    ap.add_argument('--sha256', required=True)
    a = ap.parse_args()
    boot = gzip.decompress(member(zipfile.ZipFile(a.kit126), 'kit126-boot.img.gz'))
    need(sha(boot) == BASE, 'this is not kit 126')
    if zipfile.is_zipfile(a.kernel):
        kernel = member(zipfile.ZipFile(a.kernel), 'kernel.development.sweet')
    else:
        kernel = open(a.kernel, 'rb').read()
    need(sha(kernel) == a.sha256, 'the kernel is not the one of the run')
    need(b'start, try %d' in kernel, 'the kernel lacks the driver of kit 4')
    with tempfile.TemporaryDirectory() as d:
        p = [os.path.join(d, n) for n in ('base', 'kernel', 'som1')]
        open(p[0], 'wb').write(boot)
        open(p[1], 'wb').write(kernel)
        subprocess.run([sys.executable, os.path.join(HERE, 'swap_kernel.py'), *p, '--args', 's21snd=1'], check=True, stdout=subprocess.DEVNULL)
        som1 = open(p[2], 'rb').read()
    need(swap_kernel.avb_ok(som1), 'the new image does not verify')
    x, y = swap_kernel.split(boot), swap_kernel.split(som1)
    need(x[1] == y[1] and swap_kernel.read_payload(x[3])['cmdline'] == swap_kernel.read_payload(y[3])['cmdline'], 'more than the kernel changed')
    kit = json.load(open(os.path.join(DOCS, 'kit.json')))
    kit['kits'][0]['sha256'], kit['kits'][1]['sha256'] = sha(som1), BASE
    gz = lambda b: gzip.compress(b, 9, mtime=0)
    files = {'LEIA-ME.txt': open(os.path.join(DOCS, 'LEIA-ME.txt')).read().replace('@RUN@', a.run).encode(),
             'kit.json': json.dumps(kit, ensure_ascii=False, indent=1).encode(),
             'preparar.sh': open(os.path.join(DOCS, 'preparar.sh'), 'rb').read(),
             'som1-boot.img.gz': gz(som1), 'kit126-boot.img.gz': gz(boot), 'kernel.sweet.gz': gz(kernel)}
    for n in ('swap_kernel.py', 'adt.py', 'adt_bootargs.py', 'mkpayload.py'):
        files[n] = open(os.path.join(HERE, n), 'rb').read()
    files['SHA256SUMS'] = ''.join('%s  %s\n' % (hashlib.sha256(files[n]).hexdigest(), n) for n in sorted(files)).encode()
    top = os.path.splitext(os.path.basename(a.out))[0]
    with zipfile.ZipFile(a.out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            i = zipfile.ZipInfo('%s/%s' % (top, n), (2026, 12, 28, 0, 0, 0))
            i.external_attr, i.compress_type = (0o755 if n == 'preparar.sh' else 0o644) << 16, zipfile.ZIP_DEFLATED
            z.writestr(i, files[n])
    print(a.out, sha(open(a.out, 'rb').read()))
    print('som1', sha(som1), 'kernel', a.sha256)


if __name__ == '__main__':
    main()
