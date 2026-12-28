#!/usr/bin/env python3
"""Make test 3 of the video codec (video-teste3.zip): iOS decodes with the chip. One command in Termux, bash teste3.sh.

  pack_video2.py KIT127.zip FILES.zip BAREMETAL OUT.zip

KIT127.zip   the published kit 127 (private s21-kits, kits/kit127.zip): its BOOT gets the new kernel.
FILES.zip    the mfc2-files artifact of .github/workflows/mfc2-files.yml: kernel.development.sweet, libs21mfc.dylib and their SHA256SUMS.
BAREMETAL    a checkout of S21-baremetal at claude/video-mfc-2, for the tool that puts files in the iOS drop package.

teste3.sh is tools/video/teste2.sh, which the phone has run, with the library, this image and its hash put in. There is no kit.json on
purpose: the app would install the BOOT without the firmware and the library. Only the kernel and the ADT arguments differ from kit
127's BOOT. Everything is read back from OUT.zip before it is called done.
"""
import gzip
import hashlib
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import adt  # noqa: E402
import swap_kernel as sk  # noqa: E402

BOOT_SIZE = 64 << 20
KIT127 = '155cb3a1351ac052831fe3ea9ba588273e5db1d488ddb25dd0fc8dfba3836835'
# finished builds whose step 5 panics at the first video (a memset() past its member, docs/video-mfc.md)
PANICS = ('64f5323df951ba13254f7a7de172e8108330f91c58fe75e0504fbc31ca8ea18b', 'be42d0a6d6539d1df1583585da37d59f695cbb3d1c94f5b74c258c8391804f4c')
KERNEL, LIB = 'kernel.development.sweet', 'libs21mfc.dylib'
MARKS = (b'S21MFC 5 session %u ends', b'S21BT127', b'S21HOT126', b'DYLD_INSERT_LIBRARIES=/usr/bin/libs21mfc.dylib', b'user: mfc:')
BACK = 'kit127-boot.img.gz'
IMAGE, ARGS = 'video5-boot.img.gz', 's21mfc=5'
TOOLS = ('gpu/gpu_drop_write.py', 'storage/f2fs_resize_probe.py', 'storage/f2fs_shrink_userdata.py', 'storage/ios_root_write.py',
         'video/mfc_drop_add.py')

README = '''Vídeo pelo chip, teste 3: o iOS usando o decodificador (MFC) do Exynos 2100

É a BOOT do kit 127 com outro kernel. Nada deste pacote rodou no aparelho ainda.

1. No Termux, dentro desta pasta:  bash teste3.sh
   Ele põe o firmware do seu Android e a biblioteca no pacote do iOS, confere, prepara a BOOT e pergunta antes de gravar e
   reiniciar. Se algo falhar, ele para sem tocar na BOOT, e o motivo fica em Download/teste3.txt.
2. Na tela de bloqueio do iOS, conte 1 minuto. Abra um vídeo do YouTube no Safari e deixe 30 segundos.
3. Segure volume + e volume - por 3 segundos para voltar, e envie o log.

Se o chip falhar, o iOS deve voltar ao decodificador por software. O aparelho pode travar e reiniciar, ou ficar sem vídeo.
Voltar ao Android, na Fox:
  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
A biblioteca fica no iOS, mas só é usada com este kernel.

Origem: github.com/rguisantos/s21xnu, ramo claude/video-mfc-2. Decodificação e biblioteca com código do Scion Project (MIT-0).
Kernel SHA-256: KERNEL_HASH
'''

SCRIPT = (      # what changes from teste2.sh to teste3.sh, and how many times it is there
    ('teste2', 'teste3', None),
    ('teste 2', 'teste 3', None),
    ('video4-boot.img.gz', IMAGE, 1),
    ('põe o firmware no pacote', 'põe o firmware e a biblioteca no pacote', 1),
    ('ferramentas/video/mfc_drop_add.py\'"', 'ferramentas/video/mfc_drop_add.py\' --biblioteca \'$PWD/' + LIB + '\'"', 1),
    ('ele já tem este firmware', 'ele já tem estes arquivos', 2),
    ('== 1. Firmware no pacote', '== 1. Firmware e biblioteca no pacote', 1),
    ('o firmware não foi gravado', 'o firmware e a biblioteca não foram gravados', 1),
    ('o firmware não está no pacote', 'o firmware ou a biblioteca não está no pacote', 1),
)


def script(image_sha):
    with open(os.path.join(HERE, 'video/teste2.sh')) as f:
        t = f.read()
    for old, new, times in SCRIPT:
        sk.need(t.count(old) == times if times else old in t, 'teste2.sh changed: ' + old)
        t = t.replace(old, new)
    line = [x for x in t.splitlines() if x.startswith('QUER=')]
    sk.need(len(line) == 1, 'teste2.sh changed: QUER')
    return t.replace(line[0], 'QUER=' + image_sha).encode()


def extra(img):
    root, _ = adt.parse(sk.read_payload(sk.split(img)[3])['adt'])
    chosen = [c for c in root.children if c.name == 'chosen'][0]
    return ' '.join(p[2].rstrip(b'\0').decode() for p in chosen.props if p[0] == 'sweet-boot-args')


def built(path):
    """the kernel and the library, by the sums that came with them"""
    with zipfile.ZipFile(path) as z:
        files = {n.split('/')[-1]: z.read(n) for n in z.namelist() if not n.endswith('/')}
    sums = dict(reversed(line.split()) for line in files['SHA256SUMS'].decode().splitlines())
    for n in (KERNEL, LIB):
        sk.need(sk.sha(files[n]) == sums[n], n + ' is not the one that was built')
    sk.need(sums[KERNEL] not in PANICS, 'this kernel panics at the first video; take a later build')
    for m in MARKS:
        sk.need(m in files[KERNEL], 'the kernel has no %s' % m.decode())
    return files[KERNEL], files[LIB]


def pack(kit127, files, baremetal, out):
    kernel, lib = built(files)
    with zipfile.ZipFile(kit127) as z:
        back = z.read([n for n in z.namelist() if n.split('/')[-1] == BACK][0])
    img127 = gzip.decompress(back)
    sk.need(sk.sha(img127) == KIT127, 'the BOOT is not kit 127\'s')
    old = sk.split(img127)
    line = sk.read_payload(old[3])['cmdline']
    sk.need('s21drop=' in line and extra(img127) == '', 'not the BOOT expected')
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, 'kernel')
        with open(kp, 'wb') as f:
            f.write(kernel)
        new, info = sk.swap(img127, kp, ARGS, None)
    sk.need(len(new) == BOOT_SIZE and sk.split(new)[1] == old[1] and info['cmdline'] == line, 'more than the kernel changed')
    sk.need(extra(new) == ARGS, 'the arguments are not in the image')
    body = {IMAGE: gzip.compress(new, 9, mtime=0), LIB: lib, 'teste3.sh': script(sk.sha(new))}
    for t in TOOLS:
        with open(os.path.join(baremetal, 'lab/s21xnu-p3s', t), 'rb') as f:
            body['ferramentas/' + t] = f.read()
    body['LEIA-ME.txt'] = README.replace('KERNEL_HASH', sk.sha(kernel)).encode()
    body['SHA256SUMS'] = ''.join('%s  %s\n' % (sk.sha(b), n) for n, b in sorted(body.items())).encode()
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(body):
            z.writestr(zipfile.ZipInfo('video-teste3/' + n, (2026, 12, 28, 0, 0, 0)), body[n],
                       zipfile.ZIP_STORED if n.endswith('.gz') else zipfile.ZIP_DEFLATED)

    with zipfile.ZipFile(out) as z:
        sk.need(z.testzip() is None, 'the package does not read back')
        b = gzip.decompress(z.read('video-teste3/' + IMAGE))
        sk.need(sk.sha(b) == sk.sha(new) and sk.avb_ok(b), IMAGE + ' does not read back')
    return dict(kernel=sk.sha(kernel), library=sk.sha(lib), image=sk.sha(new))


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    r = pack(*sys.argv[1:])
    with open(sys.argv[4], 'rb') as f:
        whole = hashlib.sha256(f.read()).hexdigest()
    print('kernel   %s\nlibrary  %s' % (r['kernel'], r['library']))
    print('image    %s  %s' % (r['image'], IMAGE))
    print('package  %s  %s' % (whole, sys.argv[4]))


if __name__ == '__main__':
    main()
