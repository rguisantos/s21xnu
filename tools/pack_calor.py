#!/usr/bin/env python3
"""Make calor-3.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/calor-1 (patch 0280).

  pack_calor.py KIT128.zip KERNEL OUT.zip [--sha KERNEL_SHA256]

KIT128.zip   the published kit 128 (private s21-kits, kits/kit128.zip)
KERNEL       kernel.development.sweet of claude/calor-1, or the zip of the run's small artifact (kernel-RUN) that holds it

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

DIR = 'calor-3/'
MARKS = (b'S21COOL3 clocks', b'crash:cool phase %s', b'crash:cool blocks %s', b'fb   cool: busy %s', b'crash:cool S21COOL2 group', b'crash:cool real MHz',
         b'S21COOL3 power save on', b'gave up resting', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
TESTS = (       # image, arguments, name, warning
    ('calor3-boot.img.gz', 's21cool=1 s21coolab=1 s21pd=7 s21mif=676000 s21wifips=1', 'Calor 3',
     'Tudo o que funcionou no Calor 2 ligado desde o início, mais a memória e o cache seguindo o uso e o Wi-Fi descansando. Aparelho frio e '
     'sem cabo. No iOS, 6 minutos parado, depois 5 minutos de uso normal. Volte pela Fox e envie o log. Pode travar, piscar a tela ou '
     'perder o Wi-Fi. Este kit ainda não rodou no aparelho.'),
    ('calor3-cuidadoso-boot.img.gz', 's21cool=1 s21pd=7 s21mif=1352000 s21dsu=0', 'Calor 3, mais cuidadoso',
     'Só se o "Calor 3" travar, piscar a tela ou perder o Wi-Fi. Fica perto do que o Calor 2 já provou, sem o cache, sem a memória mais '
     'baixa e sem o descanso do Wi-Fi.'),
)
README = '''Menos calor no iOS do S21 Ultra, kit 3

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

POR QUE
  O Calor 2 baixou o aparelho parado de 5,5 para 4,1 W, e o processador de 90 para 77 C,
  mas só no fim do teste. O primeiro minuto continuou quente.

O QUE MUDA
  1. Câmera, chip de IA e decodificador de vídeo são desligados 20 segundos depois do início.
  2. A memória e o cache seguem o uso: baixam quando nada pede, sobem com o toque, com o
     processador e com a GPU. Antes ficavam sempre no alto.
  3. O chip de Wi-Fi descansa entre os sinais do roteador, como no Android. Se a rede cair
     nesse descanso, o kernel desiste dele até o próximo reinício.
  Nenhuma tensão muda e nenhuma velocidade passa da que já era usada. As proteções de
  temperatura continuam as mesmas: passos de 78 a 95 C e reinício na recovery com 105 C.

ANTES
  Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie os logs pendentes: cada boot
  do iOS escreve por cima.

TESTE
  1. No app S21 Kits, escolha o zip e "Calor 3". Não precisa do Termux.
  2. No iOS, desbloqueie logo, confira o Bloqueio Automático em Nunca e o Wi-Fi conectado.
  3. Deixe parado na tela inicial por 6 minutos, sem tocar.
  4. Use normalmente por 5 minutos: Safari, um vídeo, os Ajustes. Repare se a rolagem está
     lisa, se a tela pisca e se o Wi-Fi segue funcionando.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

RISCO
  O aparelho pode travar, reiniciar, piscar a tela ou perder o Wi-Fi. Se em 2 minutos nada
  mudar, segure Volume para baixo e o botão de ligar até reiniciar.
  Câmera e vídeo pelo chip não funcionam com este kit.
  O Android, a recovery, o modem e os arquivos do iOS não são tocados.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Nada deste kit fica no iOS.

NO LOG, procure "cool"
  phase as kit 2       o ponto a que o kit 2 chegou
  phase cache follows  mais o cache seguindo os núcleos
  phase memory low     mais a memória até 676 MHz
  phase wifi rests     mais o Wi-Fi descansando ("wifi rests" diz se ele aceitou)
  real MHz             as velocidades que o chip diz ter, ao lado das pedidas

Origem: github.com/rguisantos/s21xnu, ramo claude/calor-1. Explicação em docs/calor.md.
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
    sk.need(extra(img) == '' and 's21cool' not in str(line) and 's21mif' not in str(line), 'the BOOT has arguments of its own')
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
    kits.append({'nome': 'Kit 128 (voltar)', 'imagem': BACK, 'sha256': KIT128, 'aviso': 'Volta à BOOT do kit 128. Nada do teste de calor fica no iOS.'})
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
