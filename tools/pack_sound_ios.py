#!/usr/bin/env python3
"""Make the kit for iOS's sound on the loudspeaker:  pack_sound_ios.py KIT128.zip KERNEL OUT.zip --run ID --sha256 HASH

KIT128.zip is the kit as delivered; KERNEL is kernel.development.sweet of claude/alto-falante-som or the zip GitHub gives for the
kernel-ID artifact. HASH is the kernel's, from the run's notes. The image is made on the phone by preparar.sh, with the phone's own
firmware file; here it is made with a made-up one, to see that nothing but the kernel and the ADT differs from kit 128."""
import argparse
import gzip
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swap_kernel  # noqa: E402
from pack_sound import member  # noqa: E402

BASE = 'e5c642605c85832b7f69a1d790d41ceaba4896c8e1c8d4d1bbf3d175c6879d28'
DOCS = os.path.join(HERE, '..', 'docs', 'kit-alto-falante-ios')
MARKS = (b'5: ready for iOS: speakers %d of %d', b'S21SPK1 the speaker is the kernel', b's21-sound', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
need, sha = swap_kernel.need, swap_kernel.sha


def main():
    ap = argparse.ArgumentParser()
    for a in ('kit128', 'kernel', 'out'):
        ap.add_argument(a)
    ap.add_argument('--run', required=True)
    ap.add_argument('--sha256', required=True)
    a = ap.parse_args()
    boot = gzip.decompress(member(zipfile.ZipFile(a.kit128), 'kit128-boot.img.gz'))
    need(sha(boot) == BASE, 'this is not kit 128')
    if zipfile.is_zipfile(a.kernel):
        kernel = member(zipfile.ZipFile(a.kernel), 'kernel.development.sweet')
    else:
        kernel = open(a.kernel, 'rb').read()
    need(sha(kernel) == a.sha256, 'the kernel is not the one of the run')
    for m in MARKS:
        need(m in kernel, 'the kernel has no "%s"' % m.decode())
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'kernel')
        open(p, 'wb').write(kernel)
        new, _ = swap_kernel.swap(boot, p, 's21snd=5 s21audio=1 s21sndamp=3 s21sndtop=6 s21sndgain=4', None, os.urandom(83968))
    need(swap_kernel.avb_ok(new), 'the image does not verify')
    x, y = swap_kernel.split(boot), swap_kernel.split(new)
    need(x[1] == y[1] and swap_kernel.read_payload(x[3])['cmdline'] == swap_kernel.read_payload(y[3])['cmdline'], 'more than the kernel changed')
    kit = {'kits': [{'nome': 'Kit 128 (voltar)', 'imagem': 'kit128-boot.img.gz', 'sha256': BASE,
                     'aviso': 'Volta à BOOT do kit 128, sem alto-falante. O teste do som é só pelo Termux (LEIA-ME).'}]}

    def gz(b):
        return gzip.compress(b, 9, mtime=0)
    files = {'LEIA-ME.txt': open(os.path.join(DOCS, 'LEIA-ME.txt')).read().replace('@RUN@', a.run).encode(),
             'kit.json': json.dumps(kit, ensure_ascii=False, indent=1).encode(),
             'preparar.sh': open(os.path.join(DOCS, 'preparar.sh'), 'rb').read(),
             'kit128-boot.img.gz': gz(boot), 'kernel.sweet.gz': gz(kernel)}
    for n in ('swap_kernel.py', 'adt.py', 'adt_bootargs.py', 'mkpayload.py'):
        files[n] = open(os.path.join(HERE, n), 'rb').read()
    files['SHA256SUMS'] = ''.join('%s  %s\n' % (sha(files[n]), n) for n in sorted(files)).encode()
    top = os.path.splitext(os.path.basename(a.out))[0]
    with zipfile.ZipFile(a.out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            i = zipfile.ZipInfo('%s/%s' % (top, n), (2026, 12, 29, 0, 0, 0))
            i.external_attr, i.compress_type = (0o755 if n == 'preparar.sh' else 0o644) << 16, zipfile.ZIP_DEFLATED
            z.writestr(i, files[n])
    print(a.out, sha(open(a.out, 'rb').read()))


if __name__ == '__main__':
    main()
