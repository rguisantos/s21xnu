#!/usr/bin/env python3
"""Camera test package for the S21 Kits app, from the previous package and a new kernel.

  make_kit.py PREVIOUS.zip KERNEL[.gz] KERNEL_SHA256 OUT.zip --test 3 --run 52221354103 [--args "s21cam=3 s21camrun=3"]

PREVIOUS.zip is the last camera-N.zip: its kit 126 BOOT image is what the new kernel goes into (tools/swap_kernel.py) and stays in
the new package as the way back. The guide comes from make_kit_LEIA-ME.txt next to this file. Nothing is installed or published.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import adt  # noqa: E402
import adt_bootargs  # noqa: E402
import swap_kernel as sk  # noqa: E402

KIT126 = '2e90c942d8df5993531b3f1d307aa43661e480cbd438119e4e6993b50cf550f2'
MARKS = (b'S21CAM1', b'S21CAM2', b'S21CAM3', b'S21CAM4 already done once', b'now with the other receiver', b'S21TURN', b'S21BT126', b'S21HOT126', b'sweet-boot-args')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def more_args(img):
    root, _ = adt.parse(sk.read_payload(sk.split(img)[3])['adt'])
    chosen, = [c for c in root.children if c.name == 'chosen']
    return (chosen.prop(adt_bootargs.NAME) or b'').rstrip(b'\0').decode('ascii')


def build(previous, kernel, want, args, test, run, marks=MARKS):
    with zipfile.ZipFile(previous) as z:
        back_gz = z.read('camera/kit126-boot.img.gz')
        old = {k['imagem']: k for k in json.loads(z.read('camera/kit.json'))['kits']}
    back = gzip.decompress(back_gz)
    sk.need(sha(back) == KIT126 == old['kit126-boot.img.gz']['sha256'], 'the previous package does not hold the kit 126 BOOT')
    if kernel[:2] == b'\x1f\x8b':
        kernel = gzip.decompress(kernel)
    sk.need(sha(kernel) == want, 'the kernel is not the one asked for: %s' % sha(kernel))
    for m in marks:
        sk.need(m in kernel, 'the kernel lacks ' + m.decode())
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'kernel')
        with open(path, 'wb') as f:
            f.write(kernel)
        boot, info = sk.swap(back, path, args)
    sk.need(len(boot) == len(back) and more_args(boot) == args and more_args(back) == '', 'the arguments did not go in')
    name = 'camera%d-boot.img.gz' % test
    kit = {'kits': [
        {'nome': 'Câmera, teste %d (sem imagem)' % test, 'imagem': name, 'sha256': sha(boot),
         'aviso': 'Aparelho frio e sem cabo USB. O teste roda uma vez só, uns 20 segundos depois de o iOS ligar. Ainda não há foto. '
                  'Espere 1 minuto no iOS e volte pela Fox. Se o aparelho for sozinho para a Fox, é a proteção do teste: o log '
                  'já está lá. Este kit ainda não rodou no aparelho.'},
        {'nome': 'Kit 126 (voltar)', 'imagem': 'kit126-boot.img.gz', 'sha256': KIT126,
         'aviso': 'O kit 126 sem o teste da câmera.'}]}
    with open(os.path.join(HERE, 'make_kit_LEIA-ME.txt'), encoding='utf-8') as f:
        guide = f.read().replace('@TESTE@', str(test)).replace('@RUN@', str(run))
    files = {'LEIA-ME.txt': guide.encode(), name: gzip.compress(boot, 9, mtime=0), 'kit126-boot.img.gz': back_gz,
             'kit.json': json.dumps(kit, ensure_ascii=False, indent=1).encode()}
    files['SHA256SUMS'] = ''.join('%s  %s\n' % (sha(files[n]), n) for n in sorted(files)).encode()
    return files, dict(info, boot=sha(boot))


def check(path):
    """reads the finished package back the way the app does: every image listed, unpacked and hashed"""
    with zipfile.ZipFile(path) as z:
        sk.need(z.testzip() is None, 'the zip is damaged')
        for line in z.read('camera/SHA256SUMS').decode().splitlines():
            h, n = line.split('  ')
            sk.need(sha(z.read('camera/' + n)) == h, n + ' does not match SHA256SUMS')
        for k in json.loads(z.read('camera/kit.json'))['kits']:
            img = gzip.decompress(z.read('camera/' + k['imagem']))
            sk.need(sha(img) == k['sha256'] and sk.avb_ok(img) and len(img) == 64 << 20, k['nome'] + ' does not read back')
            print('ok       %s: %s, more args "%s"' % (k['nome'], k['sha256'], more_args(img)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('previous')
    ap.add_argument('kernel')
    ap.add_argument('sha256')
    ap.add_argument('out')
    ap.add_argument('--test', type=int, required=True)
    ap.add_argument('--run', required=True)
    ap.add_argument('--args', help='default: s21cam=3 s21camrun=TEST, so each test runs once on the phone')
    a = ap.parse_args()
    sk.need(not os.path.exists(a.out), a.out + ' exists already')
    with open(a.kernel, 'rb') as f:
        kernel = f.read()
    files, info = build(a.previous, kernel, a.sha256, a.args or 's21cam=3 s21camrun=%d' % a.test, a.test, a.run)
    with zipfile.ZipFile(a.out, 'w', zipfile.ZIP_STORED) as z:
        for n in sorted(files):
            z.writestr('camera/' + n, files[n])
    check(a.out)
    print('kernel   %s\nboot.img %s' % (info['kernel'], info['boot']))


if __name__ == '__main__':
    main()
