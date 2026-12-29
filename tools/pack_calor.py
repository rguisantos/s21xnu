#!/usr/bin/env python3
"""Make calor-4.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/calor-1 (patch 0280).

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

DIR = 'calor-4/'
MARKS = (b'S21COOL3 clocks', b'crash:cool phase %s', b'crash:cool blocks %s', b'fb   cool: busy %s', b'crash:cool S21COOL2 group',
         b'S21COOL3 power save on', b'gave up resting', b'crash:cool S21C2 cores that may rest deep', b'crash:cool counted MHz',
         b'coreduetd capped', b'fb   cool: stream %s', b'fb   cool: disk %us', b'fb   cool: calls %us', b'pictures%s%s', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
KIT3 = 's21cool=1 s21coolab=1 s21pd=7 s21mif=676000 s21wifips=1'
TESTS = (       # image, arguments, name, warning
    ('calor4-boot.img.gz', KIT3 + ' s21cap=20', 'Calor 4',
     'O Calor 3 mais um limite para o serviço coreduetd, que nunca para, e a memória mais baixa. Aparelho frio e sem cabo. No iOS, '
     '5 minutos parado, depois 5 minutos de uso normal. Volte pela Fox e envie o log. Pode travar. Este kit ainda não rodou no aparelho.'),
    ('calor4-repouso-boot.img.gz', KIT3 + ' s21cap=20 s21c2=254', 'Calor 4, repouso profundo',
     'Só depois de lido o log do "Calor 4". Desliga cada núcleo parado, como o Android faz. É o teste mais arriscado desta série: '
     'pode travar ou reiniciar na recovery.'),
)
README = '''Menos calor no iOS do S21 Ultra, kit 4

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

POR QUE
  O Calor 3 ficou em 3,7 W e 69 C parado, e entre 80 e 84 C em uso. O log mostrou o serviço
  coreduetd ocupando quase um núcleo o tempo todo, o que segurou a memória no meio do caminho.

O QUE MUDA
  1. O coreduetd recebe no máximo 20% de um núcleo.
  2. Só os núcleos grandes pedem memória mais rápida. Um núcleo pequeno cheio não pede mais.
  3. O log diz que arquivos o coreduetd relê, só pelo nome, e o que ele pede ao kernel, para
     achar por que ele não para. Diz também quantas imagens a tela recebe parada.
  4. Só no "repouso profundo": um núcleo parado perde a energia, e não só o relógio.
  Nenhuma tensão muda e nenhuma velocidade passa da que já era usada. As proteções de
  temperatura continuam as mesmas: passos de 78 a 95 C e reinício na recovery com 105 C.

ANTES
  Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie os logs pendentes: cada boot
  do iOS escreve por cima.

TESTE 1, "Calor 4"
  1. No app S21 Kits, escolha o zip e "Calor 4". Não precisa do Termux.
  2. No iOS, desbloqueie logo e confira o Bloqueio Automático em Nunca.
  3. Deixe parado na tela inicial por 5 minutos, sem tocar.
  4. Use normalmente por 5 minutos: Safari, um vídeo, os Ajustes.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

TESTE 2, "Calor 4, repouso profundo"
  Só depois de lido o log do teste 1. Os passos são os mesmos.

RISCO
  O aparelho pode travar, reiniciar ou piscar a tela. A tela pode engasgar um pouco, por causa
  do limite do coreduetd. No teste 2 o risco é maior: se um
  núcleo não acorda, o kernel tenta voltar sozinho para a Fox em até 30 segundos. Se em 2
  minutos nada mudar, segure Volume para baixo e o botão de ligar até reiniciar.
  Câmera e vídeo pelo chip não funcionam com este kit.
  O Android, a recovery, o modem e os arquivos do iOS não são tocados.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Nada deste kit fica no iOS.

NO LOG, procure "cool"
  phase as kit 3           o ponto a que o kit 3 chegou
  phase coreduetd capped   mais o limite do coreduetd
  phase X1 rests deep      mais o núcleo X1 sem energia quando parado
  phase A78s too           mais os três A78
  phase A55s too           mais três dos A55
  counted MHz              a velocidade que cada tipo de núcleo tem de verdade
  c2                       quantas vezes cada núcleo dormiu e voltou
  stream                   os arquivos que o coreduetd e o biomed têm abertos
  disk                     quanto os dois leem e gravam no armazenamento
  calls                    o que o coreduetd mais pede ao kernel, por número, erro e vezes
  pictures                 imagens enviadas à tela em cada fase
  no answer                pedido de velocidade que ficou sem resposta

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
