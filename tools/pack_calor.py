#!/usr/bin/env python3
"""Make calor-1.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/calor-1 (patch 0280).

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

DIR = 'calor-1/'
MARKS = (b'S21COOL1 clocks', b'crash:cool phase %s', b'crash:cool blocks %s', b'fb   cool: busy %s', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
# The first build says "dvfs cool:", and the log's room for "dvfs" lines is full before the phases begin (logs 143, 147), so the test would
# have come back without its figures. The words are changed here, same length, only text: the rest of that kernel is as CI built it.
FIRST = '77e3e3b81853adafe7c08ee548f3043660503f2c36e4d1972f00d6bd45faa167'
FIRST_LINES, FIRST_BUSY = 9, 2
TESTS = (       # image, arguments, name, warning
    ('calor1-boot.img.gz', 's21cool=1 s21coolab=1', 'Calor, teste 1',
     'Mudanças para o iOS esquentar menos, com medição. Aparelho frio e sem cabo. No iOS, deixe parado 6 minutos com a tela acesa: ela '
     'escurece por meio minuto, é a medição. Depois use 2 minutos, volte pela Fox e envie o log. Este kit ainda não rodou no aparelho.'),
    ('calor2-boot.img.gz', 's21cool=1 s21coolab=1 s21mif=1352000', 'Calor, teste 2 (memória mais lenta)',
     'Só depois de o teste 1 passar. Igual ao teste 1, e no fim da medição baixa a velocidade da memória. Pode travar nesse momento: '
     'segure Volume para baixo e o botão de ligar até reiniciar. Este kit ainda não rodou no aparelho.'),
)
README = '''Menos calor no iOS do S21 Ultra, teste 1

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

O QUE MUDA
  1. Serviços de fundo do iOS passam para os quatro núcleos pequenos, que estavam parados.
  2. Os núcleos grandes descem a 533 MHz quando não há trabalho (antes, 1040).
  3. Sem toque na tela por 3 segundos, eles não passam de 1456 MHz.
  4. A partir de 82 C, o núcleo mais quente descansa.
  5. O log ganha a potência da bateria e a medição de cada parte.
  Nenhuma tensão muda e nenhuma velocidade sobe. As proteções de temperatura continuam as
  mesmas: passos de 78 a 95 C e reinício na recovery com 105 C.

ANTES
  Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie os logs pendentes: cada boot
  do iOS escreve por cima.

TESTE 1
  1. No app S21 Kits, escolha o zip e "Calor, teste 1". Não precisa do Termux.
  2. No iOS, ponha o brilho no meio e o bloqueio automático em Nunca
     (Ajustes > Tela e Brilho > Bloqueio Automático).
  3. Deixe parado na tela inicial por 6 minutos, sem tocar. A tela escurece por meio
     minuto e volta: é a medição da tela.
  4. Use como de costume por 2 minutos. Veja se algo ficou mais lento.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

TESTE 2 (outro dia, só se o teste 1 passar)
  Os mesmos passos, com "Calor, teste 2 (memória mais lenta)". No fim da medição a memória
  passa de 3172 para 1352 MHz, uma velocidade que o Android da Samsung também usa.

RISCO
  Teste 1: o iOS pode ficar lento ou reiniciar, porque o escalonador muda.
  Teste 2: o aparelho pode travar quando a memória muda de velocidade.
  Se travar, segure Volume para baixo e o botão de ligar até reiniciar.
  O Android, a recovery, o modem e os arquivos do iOS não são tocados.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)". Nada deste kit fica no iOS.

O QUE ESTE KIT NÃO TEM
  O som no alto-falante e o vídeo decodificado pelo chip. Entram depois, se este passar.

NO LOG, procure "cool"
  phase before / fixed / dark / memory     potência média de cada fase
  NNNs ... mW ... A55 ... A78 ... X1       potência, uso e velocidade dos núcleos, a cada 10 s
  busy coreduetd ...                       onde está um serviço que não para
  blocks on / off                          partes do chip ligadas e desligadas

Origem: github.com/rguisantos/s21xnu, ramo claude/calor-1. Explicação em docs/calor.md.
Kernel SHA-256: KERNEL_HASH
Compilado na run 52456454017 como KERNEL_BUILT;
só o começo de 11 linhas de log foi trocado, para a medição não se perder no log.
'''


def words(k):
    size, was = len(k), k
    sk.need(k.count(b'dvfs cool: busy') == FIRST_BUSY and k.count(b'dvfs cool:') == FIRST_BUSY + FIRST_LINES, 'not the first kernel\'s lines')
    k = k.replace(b'dvfs cool: busy', b'fb   cool: busy').replace(b'\0dvfs cool:', b'\0crash:cool')
    sk.need(len(k) == size and b'dvfs cool:' not in k, 'a line was left')
    sk.need(sum(a != b for a, b in zip(was, k)) <= 10 * (FIRST_BUSY + FIRST_LINES), 'more than the lines changed')
    return k


def pack(kit128, kernel, out, want=None):
    if zipfile.is_zipfile(kernel):
        with zipfile.ZipFile(kernel) as z:
            k = z.read([n for n in z.namelist() if n.split('/')[-1] == 'kernel.development.sweet'][0])
    else:
        with open(kernel, 'rb') as f:
            k = f.read()
    sk.need(want in (None, sk.sha(k)), 'the kernel is not the one that was asked for')
    built = sk.sha(k)
    if built == FIRST:
        k = words(k)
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
    body['LEIA-ME.txt'] = README.replace('KERNEL_HASH', sk.sha(k)).replace('KERNEL_BUILT', built).encode()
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
