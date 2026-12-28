#!/usr/bin/env python3
"""Make the second package of the video codec's tests (video-chip-2.zip) for the S21 Kits app.

  pack_video2.py KIT127.zip FILES.zip BAREMETAL OUT.zip

KIT127.zip   the published kit 127 (private s21-kits, kits/kit127.zip): its BOOT gets the new kernel, and goes in unchanged to go back.
FILES.zip    the mfc2-files artifact of .github/workflows/mfc2-files.yml: kernel.development.sweet, libs21mfc.dylib and their SHA256SUMS.
BAREMETAL    a checkout of S21-baremetal at claude/video-mfc-2, for the tool that puts files in the iOS drop package.

Only the kernel and the ADT arguments differ from kit 127's BOOT. Everything is read back from OUT.zip before it is called done.
"""
import gzip
import hashlib
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402
import swap_kernel as sk  # noqa: E402

BOOT_SIZE = 64 << 20
KIT127 = '155cb3a1351ac052831fe3ea9ba588273e5db1d488ddb25dd0fc8dfba3836835'
KERNEL, LIB = 'kernel.development.sweet', 'libs21mfc.dylib'
MARKS = (b'S21MFC 5 session %u ends', b'S21BT127', b'S21HOT126', b'DYLD_INSERT_LIBRARIES=/usr/bin/libs21mfc.dylib')
BACK = 'kit127-boot.img.gz'
TESTS = (       # image, arguments, name, warning
    ('video5-boot.img.gz', 's21mfc=5', 'Vídeo pelo chip, teste 3: no iOS',
     'Só depois de o teste 2 dar certo e de rodar bash firmware.sh gravar desta pasta. Aparelho frio e sem cabo. No iOS, espere 1 minuto, '
     'abra um vídeo no Safari ou no Fotos por 30 segundos, volte pela Fox e envie o log. Pode travar e reiniciar. Este kit ainda não '
     'rodou no aparelho.'),
    ('video4w-boot.img.gz', 's21mfc=4 s21mfcwin=1', 'Vídeo pelo chip, teste 2 com a memória aberta',
     'Só se o teste 2 parar sem resposta do decodificador. Aparelho frio e sem cabo. Espere 2 minutos no iOS, volte e envie o log. Este '
     'kit ainda não rodou no aparelho.'),
)
TOOLS = ('gpu/gpu_drop_write.py', 'storage/f2fs_resize_probe.py', 'storage/f2fs_shrink_userdata.py', 'storage/ios_root_write.py',
         'video/mfc_drop_add.py')

FIRMWARE = '''#!/data/data/com.termux/files/usr/bin/bash
# bash firmware.sh          simula: mostra o que entraria no pacote que o iOS copia no boot
# bash firmware.sh gravar   acrescenta ao pacote o /vendor/firmware/mfc_fw.bin deste aparelho e a libs21mfc.dylib, e confere
set -eu
cd "$(dirname "$0")"
case "${1:-}" in
  "") extra="" ;;
  gravar) extra="--confirmar GRAVAR-VIDEO" ;;
  *) echo "uso: bash firmware.sh [gravar]" >&2; exit 1 ;;
esac
sha256sum -c SHA256SUMS >/dev/null || { echo "ERRO: o zip foi extraído com algum arquivo errado." >&2; exit 1; }
su -c "'$(command -v python3)' '$PWD/ferramentas/video/mfc_drop_add.py' --biblioteca '$PWD/libs21mfc.dylib' $extra"
if [ -n "$extra" ]; then echo "PRONTO: pode instalar o teste."
else echo "NADA FOI GRAVADO AINDA. Agora rode: bash firmware.sh gravar"; fi
'''

README = '''Vídeo pelo chip, segundo pacote: o iOS usando o decodificador (MFC) do Exynos 2100

NADA DESTE PACOTE RODOU NO APARELHO. É a BOOT do kit 127 com outro kernel.

ANTES: o teste 2 do video-chip-1.zip precisa ter dado certo.

TESTE 3: o vídeo do iOS passa pelo chip
  1. No Android, no Termux, dentro desta pasta:
       bash firmware.sh            (só mostra)
       bash firmware.sh gravar     (põe o firmware e a biblioteca no pacote do iOS)
     Só siga se a última linha for "PRONTO". Sem isso o teste para no começo (foi assim no log 139).
  2. Aparelho frio, sem cabo. No app S21 Kits, escolha o zip e "teste 3".
  3. No iOS, espere 1 minuto. Abra um vídeo no Safari ou no Fotos e deixe 30 segundos.
     Pode ser o YouTube: ele anda desde que a saída de áudio muda foi instalada (audio-mudo-1.zip).
     Se ela foi desfeita, vídeo com som para no primeiro quadro, e isso não é falha do chip.
  4. Volte pela Fox e envie o log.
  Se o vídeo falhar, o iOS deve voltar ao decodificador por software.

TESTE 2 COM A MEMÓRIA ABERTA
  Só se o teste 2 parar sem resposta do decodificador.

NO LOG, procure "S21MFC":
  S21MFC 5 /dev/s21-mfc ready: H.264 HEVC      o chip está pronto para o iOS
  S21MFC mediaserverd: decoders registered     o iOS aceitou o decodificador
  S21MFC 5 session 1, H.264 1280x720 ...       um vídeo passou pelo chip

RISCO
  O aparelho pode travar e reiniciar, ou ficar sem som e vídeo neste kit. O teste
  se repete a cada início do iOS: instale o "Kit 127 (voltar)" depois dele.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 127: "Kit 127 (voltar)", neste mesmo arquivo. A biblioteca fica no iOS, mas só é
  usada com o kernel deste pacote.

Origem: github.com/rguisantos/s21xnu, ramo claude/video-mfc-2. Decodificação e
biblioteca com código do Scion Project (MIT-0).
Kernel SHA-256: KERNEL_HASH
'''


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
    body, kits = {BACK: back, LIB: lib}, []
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, 'kernel')
        with open(kp, 'wb') as f:
            f.write(kernel)
        for image, args, name, warning in TESTS:
            new, info = sk.swap(img127, kp, args, None)
            sk.need(len(new) == BOOT_SIZE and sk.split(new)[1] == old[1] and info['cmdline'] == line, 'more than the kernel changed')
            sk.need(extra(new) == args, 'the arguments are not in the image')
            body[image] = gzip.compress(new, 9, mtime=0)
            kits.append({'nome': name, 'imagem': image, 'sha256': sk.sha(new), 'aviso': warning})
    kits.append({'nome': 'Kit 127 (voltar)', 'imagem': BACK, 'sha256': KIT127, 'aviso': 'Volta ao kit 127, sem o teste de vídeo.'})
    for t in TOOLS:
        with open(os.path.join(baremetal, 'lab/s21xnu-p3s', t), 'rb') as f:
            body['ferramentas/' + t] = f.read()
    body['kit.json'] = (json.dumps({'kits': kits}, ensure_ascii=False, indent=1) + '\n').encode()
    body['firmware.sh'] = FIRMWARE.encode()
    body['LEIA-ME.txt'] = README.replace('KERNEL_HASH', sk.sha(kernel)).encode()
    body['SHA256SUMS'] = ''.join('%s  %s\n' % (sk.sha(b), n) for n, b in sorted(body.items())).encode()
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(body):
            z.writestr(zipfile.ZipInfo('video-chip-2/' + n, (2026, 12, 28, 0, 0, 0)), body[n],
                       zipfile.ZIP_STORED if n.endswith('.gz') else zipfile.ZIP_DEFLATED)

    # what the app will do: kit.json, then each image's hash and size
    with zipfile.ZipFile(out) as z:
        sk.need(z.testzip() is None, 'the package does not read back')
        for e in json.loads(z.read('video-chip-2/kit.json'))['kits']:
            b = gzip.decompress(z.read('video-chip-2/' + e['imagem']))
            sk.need(sk.sha(b) == e['sha256'] and len(b) == BOOT_SIZE and sk.avb_ok(b), e['imagem'] + ' does not read back')
    return dict(kernel=sk.sha(kernel), library=sk.sha(lib), kits=kits)


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    r = pack(*sys.argv[1:])
    with open(sys.argv[4], 'rb') as f:
        whole = hashlib.sha256(f.read()).hexdigest()
    print('kernel   %s\nlibrary  %s' % (r['kernel'], r['library']))
    for k in r['kits']:
        print('image    %s  %s' % (k['sha256'], k['imagem']))
    print('package  %s  %s' % (whole, sys.argv[4]))


if __name__ == '__main__':
    main()
