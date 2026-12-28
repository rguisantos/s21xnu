#!/usr/bin/env python3
"""Make audio-mudo-1.zip for the S21 Kits app: kit 128's BOOT with the kernel that puts the silent audio device into the iOS root.

  pack_audio.py KIT128.zip KERNEL OUT.zip [--sha KERNEL_SHA256]

KIT128.zip   the published kit 128 (private s21-kits, kits/kit128.zip)
KERNEL       kernel.development.sweet of claude/audio-mudo, or the zip of the run's small artifact (kernel-RUN) that holds it

Only the kernel and the ADT arguments differ from kit 128's BOOT. Everything is read back from OUT.zip before it is called done.
"""
import argparse
import gzip
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402
import swap_kernel as sk  # noqa: E402

BOOT_SIZE = 64 << 20
KIT128 = 'e5c642605c85832b7f69a1d790d41ceaba4896c8e1c8d4d1bbf3d175c6879d28'
BACK = 'kit128-boot.img.gz'
MARKS = (b'S21AUD1 installed', b'S21AUD1 %s', b'sweetaudio: initialized', b'com.sweet.audio', b'S21BT128', b'S21HOT126')
TESTS = (       # image, arguments, name, warning
    ('audio1-boot.img.gz', 's21audio=1', 'Saída de áudio muda (YouTube)',
     'Põe no iOS uma saída de áudio sem som, para os vídeos andarem. Muda dois itens do sistema do iOS, e eles ficam lá. No iOS, espere 2 '
     'minutos, abra um vídeo no YouTube pelo Safari por 1 minuto, volte pela Fox e envie o log. Este kit ainda não rodou no aparelho.'),
    ('audio0-boot.img.gz', 's21audio=0', 'Desfazer a saída de áudio',
     'Tira do iOS o que o outro item pôs. Espere a tela inicial do iOS e volte pela Fox. Depois instale o kit que quiser.'),
)
README = '''Saída de áudio muda para o iOS no S21 Ultra

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

PARA QUE SERVE
  Sem uma saída de áudio, o relógio dos vídeos com som não anda, e o YouTube fica no
  primeiro quadro. Este kit põe no iOS uma saída que recebe o som e o joga fora. O vídeo
  deve andar, SEM SOM. O alto-falante continua em outra frente.

TESTE
  1. No app S21 Kits, escolha o zip e "Saída de áudio muda (YouTube)". Não precisa do Termux.
  2. No iOS, espere 2 minutos.
  3. Abra um vídeo no YouTube, pelo Safari, por 1 minuto. Veja se a imagem anda.
  4. Volte pela Fox, sem desligar o iOS antes, e envie o log.

O QUE ELE MUDA
  Antes de o iOS subir, o kernel grava SweetAudio.driver em
  /System/Library/Audio/Plug-Ins/HAL, confere, e devolve ao lugar o VirtualAudio.plugin
  da Apple, que tinha sido afastado. Nada é apagado. A mudança fica no iOS e vale também
  com os outros kits.

RISCO
  O serviço de som e vídeo do iOS pode cair e reiniciar sem parar, e o iOS ficar lento.
  O Android, a recovery e o modem não são tocados.

DESFAZER
  Instale "Desfazer a saída de áudio", espere a tela inicial e volte pela Fox. Se o iOS não chegar
  à tela inicial, isso também serve: o kernel desfaz antes de o iOS subir.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Ele não desfaz a saída de áudio.

NO LOG, procure "sweetaudio:"
  S21AUD1 installed                        os arquivos estão no lugar
  initialized: Speaker, Hawking ...        o iOS carregou a saída
  Speaker output starts                    um app começou a tocar
  the speaker is given sound               o som chegou, e foi jogado fora

Origem: github.com/rguisantos/s21xnu, ramo claude/audio-mudo. A saída de áudio vem do projeto z3sios (MIT).
Kernel SHA-256: KERNEL_HASH
'''


def extra(img):
    root, _ = adt.parse(sk.read_payload(sk.split(img)[3])['adt'])
    chosen = [c for c in root.children if c.name == 'chosen'][0]
    return ' '.join(p[2].rstrip(b'\0').decode() for p in chosen.props if p[0] == 'sweet-boot-args')


def pack(kit128, kernel, out, want=None):
    if zipfile.is_zipfile(kernel):
        with zipfile.ZipFile(kernel) as z:
            k = z.read([n for n in z.namelist() if n.split('/')[-1] == 'kernel.development.sweet'][0])
    else:
        with open(kernel, 'rb') as f:
            k = f.read()
    sk.need(want in (None, sk.sha(k)), 'the kernel is not the one that was asked for')
    for m in MARKS:
        sk.need(m in k, 'the kernel has no "%s"' % m.decode())
    with zipfile.ZipFile(kit128) as z:
        back = z.read([n for n in z.namelist() if n.split('/')[-1] == BACK][0])
    img = gzip.decompress(back)
    sk.need(sk.sha(img) == KIT128, 'the BOOT is not kit 128\'s')
    old = sk.split(img)
    line = sk.read_payload(old[3])['cmdline']
    sk.need(extra(img) == '', 'the BOOT has arguments of its own')
    body, kits = {BACK: back}, []
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, 'kernel')
        with open(kp, 'wb') as f:
            f.write(k)
        for image, args, name, warning in TESTS:
            new, info = sk.swap(img, kp, args, None)
            sk.need(len(new) == BOOT_SIZE and sk.split(new)[1] == old[1] and info['cmdline'] == line, 'more than the kernel changed')
            sk.need(extra(new) == args, 'the arguments are not in the image')
            body[image] = gzip.compress(new, 9, mtime=0)
            kits.append({'nome': name, 'imagem': image, 'sha256': sk.sha(new), 'aviso': warning})
    kits.append({'nome': 'Kit 128 (voltar)', 'imagem': BACK, 'sha256': KIT128, 'aviso': 'Volta à BOOT do kit 128. A saída de áudio continua no iOS.'})
    body['kit.json'] = (json.dumps({'kits': kits}, ensure_ascii=False, indent=1) + '\n').encode()
    body['LEIA-ME.txt'] = README.replace('KERNEL_HASH', sk.sha(k)).encode()
    body['SHA256SUMS'] = ''.join('%s  %s\n' % (sk.sha(b), n) for n, b in sorted(body.items())).encode()
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(body):
            z.writestr(zipfile.ZipInfo('audio-mudo-1/' + n, (2026, 12, 28, 0, 0, 0)), body[n],
                       zipfile.ZIP_STORED if n.endswith('.gz') else zipfile.ZIP_DEFLATED)

    # what the app will do: kit.json, then each image's hash and size
    with zipfile.ZipFile(out) as z:
        sk.need(z.testzip() is None, 'the package does not read back')
        for e in json.loads(z.read('audio-mudo-1/kit.json'))['kits']:
            b = gzip.decompress(z.read('audio-mudo-1/' + e['imagem']))
            sk.need(sk.sha(b) == e['sha256'] and len(b) == BOOT_SIZE and sk.avb_ok(b), e['imagem'] + ' does not read back')
    return sk.sha(k), kits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('kit128')
    ap.add_argument('kernel')
    ap.add_argument('out')
    ap.add_argument('--sha')
    a = ap.parse_args()
    kernel, kits = pack(a.kit128, a.kernel, a.out, a.sha)
    print('kernel   ' + kernel)
    for k in kits:
        print('image    %s  %s' % (k['sha256'], k['imagem']))
    with open(a.out, 'rb') as f:
        print('package  %s  %s' % (sk.sha(f.read()), a.out))


if __name__ == '__main__':
    main()
