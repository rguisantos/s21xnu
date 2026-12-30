#!/usr/bin/env python3
"""Make calor-6.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/calor-1 (patch 0280).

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

DIR = 'calor-6/'
MARKS = (b'S21COOL3 clocks', b'crash:cool phase %s', b'crash:cool blocks %s', b'fb   cool: busy %s', b'crash:cool S21COOL2 group',
         b'S21COOL3 power save on', b'gave up resting', b'crash:cool S21C2 cores that may rest deep', b'returned called rc ms held', b'crash:cool counted MHz',
         b'as kit 5', b'lighter drawing', b'GPU rests', b'crash:cool gpu save %x', b'crash:cool S21C2 PSCI by smc', b'crash:cool buses MHz', b'crash:cool gating (auto, power)', b'fb   cool: stream %s', b'fb   cool: disk %us', b'fb   cool: calls %us', b'pictures, %u sent%s%s', b'crash:conv S21CONV1 #%u', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
KIT6 = 's21cool=1 s21coolab=1 s21pd=7 s21mif=676000 s21wifips=1 s21cap=20 s21panel=1 s21int=200000 s21gpu=7'
TESTS = (       # image, arguments, name, warning
    ('calor6-boot.img.gz', KIT6, 'Calor 6',
     'O Calor 5 mais o desenho da tela mais leve e a parte gráfica desligada entre um desenho e outro. Aparelho frio e sem cabo. No iOS, '
     '5 minutos parado (a tela escurece sozinha por 30 segundos), depois 5 minutos de uso normal. Volte pela Fox e envie o log. '
     'Pode travar ou mostrar imagem errada. Este kit ainda não rodou no aparelho.'),
    ('calor6-repouso-boot.img.gz', KIT6 + ' s21c2=254', 'Calor 6, repouso profundo',
     'Só depois de lido o log do "Calor 6". Desliga cada núcleo parado, com o mesmo pedido que o Android faz. É o teste mais arriscado '
     'desta série: pode travar ou reiniciar na recovery.'),
)
README = '''Menos calor no iOS do S21 Ultra, kit 6

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

POR QUE
  O Calor 5 ficou em 2,8 W e 52 C parado, e em 3,8 W e 62 C em uso. O log e o código
  mostraram dois gastos a cada imagem nova: a cópia dela para a tela ocupava a parte
  gráfica inteira por 10 milésimos de segundo, e um núcleo do processador ficava em giro
  esperando ela acabar.

O QUE MUDA
  1. A cópia da imagem para a tela é feita de 4 em 4 pontos, e não de 1 em 1.
  2. O processador dorme enquanto a parte gráfica trabalha.
  3. A parte gráfica desliga os núcleos dela 3 milésimos depois do último desenho.
  4. Só no "repouso profundo": um núcleo parado perde a energia. O pedido agora vai pelo
     mesmo caminho que o Android usa; no Calor 5 ele era ignorado.
  5. Entra a correção do Safari que já passou: a página de trás aparece ao arrastar para
     voltar.
  Nenhuma tensão muda e nenhuma velocidade passa da que já era usada. As proteções de
  temperatura continuam as mesmas: passos de 78 a 95 C e reinício na recovery com 105 C.

ANTES
  Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie os logs pendentes: cada boot
  do iOS escreve por cima.

TESTE 1, "Calor 6"
  1. No app S21 Kits, escolha o zip e "Calor 6". Não precisa do Termux.
  2. No iOS, desbloqueie logo e confira o Bloqueio Automático em Nunca.
  3. Deixe parado na tela inicial por 5 minutos, sem tocar. Perto dos 3 minutos e meio a
     tela fica bem escura por 30 segundos e volta. É uma medição: não toque.
  4. Use normalmente por 5 minutos: Safari, um vídeo, os Ajustes.
     Veja se aparece imagem errada, uma faixa na borda direita ou engasgo.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

TESTE 2, "Calor 6, repouso profundo"
  Só depois de lido o log do teste 1. Os passos são os mesmos, com 6 minutos e meio parado.

RISCO
  O aparelho pode travar ou reiniciar, e a tela pode mostrar imagem errada ou engasgar.
  No teste 2 o risco é maior: se um núcleo não acorda, o kernel tenta voltar sozinho para a
  Fox em até 30 segundos. Se em 2 minutos nada mudar, segure Volume para baixo e o botão de
  ligar até reiniciar.
  Câmera e vídeo pelo chip não funcionam com este kit.
  O Android, a recovery, o modem e os arquivos do iOS não são tocados.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Nada deste kit fica no iOS.

NO LOG, procure "cool"
  phase as kit 5           o ponto a que o kit 5 chegou
  phase lighter drawing    mais a cópia de 4 em 4 e o processador dormindo na espera
  phase GPU rests          mais os núcleos da parte gráfica desligados entre desenhos
  phase dark               a tela no mínimo, só nesta fase: quanto a luz da tela gasta
  phase X1 rests deep      mais o núcleo X1 sem energia quando parado
  phase A78s too           mais os três A78
  phase A55s too           mais três dos A55
  gpu save                 esperas dormindo e quanto tempo a parte gráfica ficou desligada
  S21C2 PSCI               o que o chip responde pelos dois caminhos
  c2                       quantas vezes cada núcleo dormiu e voltou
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
            z.writestr(zipfile.ZipInfo(DIR + n, (2026, 12, 30, 0, 0, 0)), body[n],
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
