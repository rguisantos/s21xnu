#!/usr/bin/env python3
"""Make conversor-1.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/conversor-422 (patch 0290).

  pack_conversor.py KIT128.zip KERNEL OUT.zip [--sha KERNEL_SHA256]

KIT128.zip   the published kit 128 (private s21-kits, kits/kit128.zip)
KERNEL       kernel.development.sweet of claude/conversor-422, or the zip of the run's small artifact (kernel-RUN) that holds it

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
import swap_kernel as sk  # noqa: E402
from pack_audio import BACK, BOOT_SIZE, KIT128, extra  # noqa: E402

DIR = 'conversor-1/'
IMAGE = 'conversor1-boot.img.gz'
ARGS = 's21sc422=3'
MARKS = (b'crash:conv S21CONV1 #%u', b's21sc422', b'CALLER NOT TOLD', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
WARNING = ('Corrige a conversão de imagem que o Safari pede a cada página. No iOS, abra uma página colorida no Safari, toque em dois links e '
           'arraste devagar da borda esquerda para voltar: a página anterior deve aparecer por baixo, com as cores certas. Aparelho frio e sem '
           'cabo. Volte pela Fox e envie o log. Este kit ainda não rodou no aparelho.')
README = '''Conversor de imagem do Safari no S21 Ultra (422f), kit 1

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

POR QUE
  Ao sair de uma página, o Safari guarda uma foto dela, para mostrar quando você arrasta o
  dedo da borda para voltar. Ele pede ao conversor de imagem do iPhone que passe a foto de
  BGRA para 422f. O nosso conversor não conhecia o 422f e recusou as dez vezes do log 157.
  E, mesmo quando convertia algo, nunca avisava que tinha terminado, e o Safari só guarda a
  foto depois desse aviso.

O QUE MUDA
  1. O conversor lê e escreve 422f e 422v.
  2. O driver avisa quem pediu quando a imagem fica pronta.
  3. Um pedido recusado aparece no log com o tamanho certo.
  Nada muda na temperatura, no som, no Bluetooth, na câmera nem na App Store.

ANTES
  Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie os logs pendentes: cada boot
  do iOS escreve por cima. Este kit não tem as correções de calor: use só o tempo do teste.

TESTE (uns 3 minutos)
  1. No app S21 Kits, escolha o zip e "Conversor do Safari (422f)". Não precisa do Termux.
  2. No iOS, espere 1 minuto e abra no Safari uma página com fotos.
  3. Toque num link, espere abrir, e toque em outro.
  4. Arraste DEVAGAR da borda esquerda para a direita e pare no meio. Veja o que aparece por
     baixo: deve ser a página anterior, com as cores certas. Solte. Faça umas cinco vezes.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

O QUE OBSERVAR
  Página anterior certa, em branco, verde, com cores trocadas ou com listras.

RISCO
  É a primeira vez que o desenho da tela recebe uma imagem em 422f. A página pode aparecer com
  cores erradas, o Safari pode fechar, ou a tela pode piscar e voltar ao bloqueio. Se travar,
  segure Volume para baixo e o botão de ligar até reiniciar, e não repita.
  O Android, a recovery, o modem e os arquivos do iOS não são tocados.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Nada deste kit fica no iOS.

NO LOG, procure "S21CONV1"
  #1 MobileSafari BGRA 1125x... -> 422f ..., N us, caller told    converteu e avisou
  CALLER NOT TOLD                                                 converteu, mas o aviso não saiu
  fb scaler xfer ... FAILED                                       ainda recusou alguma coisa

Origem: github.com/rguisantos/s21xnu, ramo claude/conversor-422. Explicação em docs/conversor-422.md.
Kernel SHA-256: KERNEL_HASH
'''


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
    sk.need(extra(img) == '' and 's21sc422' not in str(line), 'the BOOT has arguments of its own')
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, 'kernel')
        with open(kp, 'wb') as f:
            f.write(k)
        new, info = sk.swap(img, kp, ARGS, None)
    sk.need(len(new) == BOOT_SIZE and sk.split(new)[1] == old[1] and info['cmdline'] == line, 'more than the kernel changed')
    sk.need(extra(new) == ARGS, 'the arguments are not in the image')
    kits = [{'nome': 'Conversor do Safari (422f)', 'imagem': IMAGE, 'sha256': sk.sha(new), 'aviso': WARNING},
            {'nome': 'Kit 128 (voltar)', 'imagem': BACK, 'sha256': KIT128, 'aviso': 'Volta à BOOT do kit 128. Nada do teste do conversor fica no iOS.'}]
    body = {BACK: back, IMAGE: gzip.compress(new, 9, mtime=0)}
    body['kit.json'] = (json.dumps({'kits': kits}, ensure_ascii=False, indent=1) + '\n').encode()
    body['LEIA-ME.txt'] = README.replace('KERNEL_HASH', sk.sha(k)).encode()
    body['SHA256SUMS'] = ''.join('%s  %s\n' % (sk.sha(b), n) for n, b in sorted(body.items())).encode()
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(body):
            z.writestr(zipfile.ZipInfo(DIR + n, (2026, 12, 29, 0, 0, 0)), body[n],
                       zipfile.ZIP_STORED if n.endswith('.gz') else zipfile.ZIP_DEFLATED)

    # what the app will do: kit.json, then each image's hash and size
    with zipfile.ZipFile(out) as z:
        sk.need(z.testzip() is None, 'the package does not read back')
        for e in json.loads(z.read(DIR + 'kit.json'))['kits']:
            b = gzip.decompress(z.read(DIR + e['imagem']))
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
