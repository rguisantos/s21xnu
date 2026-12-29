#!/usr/bin/env python3
"""Make rede-loja-1.zip for the S21 Kits app: kit 128's BOOT with the kernel of claude/rede-loja-1 (patches 0295 to 0297).

  pack_net.py KIT128.zip KERNEL OUT.zip [--sha KERNEL_SHA256]

KIT128.zip   the published kit 128 (private s21-kits, kits/kit128.zip)
KERNEL       kernel.development.sweet of claude/rede-loja-1, or the zip of the run's small artifact (kernel-RUN) that holds it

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

DIR = 'rede-loja-1/'
MARKS = (b'S21NETK installed', b'S21NETK removed', b'S21NETRUN1 start', b'S21NET1 start', b'/usr/bin/libs21net.dylib', b'coreduetd capped',
         b'S21COOL3 clocks', b'S21COOL3 power save on', b'S21AUD1 installed', b'S21BT128', b'S21HOT126')
KIT4 = 's21cool=1 s21coolab=1 s21pd=7 s21mif=676000 s21wifips=1 s21cap=20'    # "Calor 4" as it ran in log 157
TESTS = (       # image, arguments, name, warning
    ('rede1-boot.img.gz', KIT4 + ' s21net=1', 'Teste de rede da App Store',
     'O Calor 4 mais um teste de rede que roda sozinho, uma vez. No iOS, desbloqueie, espere 4 minutos com o Wi-Fi ligado e a tela acesa, '
     'abra a App Store por 1 minuto, volte pela Fox e envie o log. Este kit ainda não rodou no aparelho.'),
    ('rede0-boot.img.gz', KIT4 + ' s21net=0', 'Tirar o teste de rede',
     'Apaga do iOS os três arquivos que o outro item pôs. Espere a tela inicial do iOS e volte pela Fox. Depois instale o kit que quiser.'),
)
README = '''Teste de rede da App Store no iOS do S21 Ultra

ESTE PACOTE AINDA NÃO RODOU NO APARELHO. É a BOOT do kit 128 com outro kernel.

PARA QUE SERVE
  A App Store abre vazia. Este kit mostra se um programa comum, dentro do iOS, consegue
  achar os endereços e abrir conexões seguras com três lugares públicos: um site de
  controle (example.com), a página pública da loja e a busca pública de apps da Apple.
  Se os três respondem, a rede está boa e a falha é da loja. Não usa conta, não baixa
  apps e não muda nada na App Store.

TESTE
  1. Aparelho frio, bateria acima de 50% e SEM cabo USB. Envie antes os logs pendentes.
  2. No app S21 Kits, escolha o zip e "Teste de rede da App Store". Não precisa do Termux.
  3. No iOS, desbloqueie, confira que o Wi-Fi conectou e espere 4 minutos.
  4. Abra a App Store por 1 minuto e veja o que aparece.
  5. Volte pela Fox, sem desligar o iOS antes, e envie o log.

O QUE ELE MUDA
  Antes de o iOS subir, o kernel grava três arquivos pequenos em /usr/bin: storeprobe,
  s21netrun e libs21net.dylib. Um serviço do próprio iOS os inicia uma vez. A lista de
  serviços do iOS não é tocada e nenhum arquivo dele é trocado. Seus dados também não.
  O resto é igual ao "Calor 4".

RISCO
  Baixo. O serviço que inicia o teste pode cair uma vez e voltar sozinho. O kit traz também
  o que o Calor 4 já fazia, que rodou sem travar.
  O Android, a recovery e o modem não são tocados.

DESFAZER
  Instale "Tirar o teste de rede", espere a tela inicial do iOS e volte pela Fox. Sem isso,
  os três arquivos ficam no iOS, mas parados: só este kit os inicia.

VOLTAR
  Android, pela Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
  Kit 128: "Kit 128 (voltar)".

NO LOG, procure "S21NET"
  S21NETK installed        os arquivos estão no lugar
  S21NETK ... starts it    o serviço que iniciou o teste
  S21NETRUN1 wifi          se o Wi-Fi tinha endereço (o endereço não é gravado)
  S21NET1 target=...       cada medição: nome, rota e resposta
  S21NETRUN1 done          terminou

Origem: github.com/rguisantos/s21xnu, ramo claude/rede-loja-1. O teste é o storeprobe da PR 12.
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
    sk.need(extra(img) == '' and not any(a in str(line) for a in ('s21cool', 's21mif', 's21net')), 'the BOOT has arguments of its own')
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
    kits.append({'nome': 'Kit 128 (voltar)', 'imagem': BACK, 'sha256': KIT128, 'aviso': 'Volta à BOOT do kit 128. Para apagar também os arquivos do teste, use antes "Tirar o teste de rede".'})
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
