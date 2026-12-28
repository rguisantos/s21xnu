#!/usr/bin/env python3
"""Make the package of modem stage 2 (modem-2.zip) for the S21 Kits app.

  pack_modem2.py KIT127.zip KERNEL OUT.zip

KIT127.zip   the published kit 127 (private s21-kits, kits/kit127.zip). It holds the two BOOT images used here: kit 126's, which
             gets the new kernel, as in modem-1.zip, and kit 127's, which goes in unchanged to go back.
KERNEL       kernel.development.sweet of xnu run 52219616469, or a zip that holds it (the run's xnu-kernel artifact, or a
             smaller one made from it). With the run's SHA256SUMS in the zip, the kernel has to match it.

Only the kernel and the ADT argument s21cp=2 differ from kit 126. Everything is read back from OUT.zip before it is called done.
"""
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402
import swap_kernel as sk  # noqa: E402

BOOT_SIZE = 64 << 20
KIT126 = '2e90c942d8df5993531b3f1d307aa43661e480cbd438119e4e6993b50cf550f2'
KIT127 = '155cb3a1351ac052831fe3ea9ba588273e5db1d488ddb25dd0fc8dfba3836835'
ARTIFACT = 'ee4035a984defe4c67c652f86db2c430f845bdb37683e67ee21da6833dbc9d5a'     # xnu-kernel of run 52219616469
KERNEL = 'kernel.development.sweet'
MARKS = (b'S21CP1', b'S21CP2', b'S21HOT126', b'S21BT126')
ARGS = 's21cp=2'
IMAGE, BACK = 'modem2-boot.img.gz', 'kit127-boot.img.gz'

README = '''Modem do S21 Ultra: teste 2 (liga a energia por um instante e desliga)

ESTE KIT AINDA NÃO RODOU NO APARELHO. É o kit 126 (calor e Bluetooth) com a
segunda etapa do modem e o argumento s21cp=2. O chip continua sem funcionar.

ANTES
  Tenha fora do aparelho o backup de efs, sec_efs, cpefs e radio.

O QUE ELE FAZ
  Uns 30 segundos depois de o iOS achar o disco, uma vez a cada início:
  1. confere se o chip é EVT1, se o modem está desligado e se o firmware de
     energia responde; se não, para sem gravar nada;
  2. liga a energia do modem na ordem da Samsung, lê o estado e espera 50 ms;
  3. desliga e confere se o firmware de energia ainda responde.
  Cada espera acaba em 200 ms. Não carrega firmware: o modem não executa nada
  e o rádio não liga. Não grava em partição e não lê a EFS nem o IMEI.

RISCO
  Se algo na sequência não servir para este aparelho, o iOS pode travar ou
  reiniciar, e o botão de ligar pode parar de responder até um reinício
  forçado. O teste se repete a cada início do iOS: troque de kit depois dele.

TESTE
  1. Aparelho frio, bateria acima de 30% e sem cabo USB.
  2. No app S21 Kits: Escolher kit (.zip), este arquivo, "Modem, teste 2".
  3. No iOS, espere 2 minutos. Veja se os botões de volume e de ligar respondem.
  4. Volte pela Fox (Volume + e Volume - por 3 segundos), sem desligar antes, e
     mande o log.
  5. Instale o "Kit 127 (voltar)", que está neste mesmo arquivo.

SE TRAVAR
  Segure Volume para baixo e o botão de ligar até reiniciar, e entre na Fox.
  Mande o log mesmo assim e não repita o teste.

VOLTAR (na Fox)
  mount /cache
  sh /cache/s21xnu/s21-log.sh volta
Depois instale o "Kit 127 (voltar)".

O QUE PROCURAR NO LOG (linhas "cp: S21CP2")
  before: power firmware answers              as travas passaram
  wait VGPIO, CP_STATUS, CP_IN ... ok         o modem ligou
  on: power firmware answers                  o firmware de energia aguentou
  done: power on ok, power off ok, power firmware ok    a etapa passou

Origem: github.com/rguisantos/s21xnu, ramo claude/kit-modem, commit 33c1cd4,
run 52219616469. Kernel SHA-256:
KERNEL_SHA
'''


def kernel_bytes(path):
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] != b'PK\3\4':
        return data, 'a bare kernel, not compared with the run'
    whole = sk.sha(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if n.split('/')[-1] == KERNEL]
        sk.need(len(names) == 1, '%d %s in the zip, one expected' % (len(names), KERNEL))
        k = z.read(names[0])
        sums = [n for n in z.namelist() if n.split('/')[-1] == 'SHA256SUMS']
        listed = [ln.split()[0] for n in sums for ln in z.read(n).decode('ascii', 'replace').splitlines()
                  if ln.split()[1:] and ln.split()[1].lstrip('*').split('/')[-1] == KERNEL]
    sk.need(all(h == sk.sha(k) for h in listed), 'the kernel does not match the SHA256SUMS next to it')
    if whole == ARTIFACT:
        return k, "the run's artifact, digest ok"
    return k, 'matches the SHA256SUMS in the zip' if listed else 'no SHA256SUMS in the zip'


def base(z, name, want):
    at = [n for n in z.namelist() if n.split('/')[-1] == name]
    sk.need(len(at) == 1, 'no %s in the kit 127 package' % name)
    packed = z.read(at[0])
    img = gzip.decompress(packed)
    sk.need(sk.sha(img) == want, name + ' is not the published image')
    return packed, img


def extra(img):
    root, _ = adt.parse(sk.read_payload(sk.split(img)[3])['adt'])
    chosen = [c for c in root.children if c.name == 'chosen'][0]
    return [p[2].rstrip(b'\0').decode() for p in chosen.props if p[0] == 'sweet-boot-args']


def pack(kit127, kernel, out, kit126_sha=KIT126, kit127_sha=KIT127, size=BOOT_SIZE):
    k, where = kernel_bytes(kernel)
    for m in MARKS:
        sk.need(m in k, 'the kernel has no %s: not the build of modem stage 2' % m.decode())
    with zipfile.ZipFile(kit127) as z:
        _, img126 = base(z, 'kit126-boot.img.gz', kit126_sha)
        back, img127 = base(z, BACK, kit127_sha)
    with tempfile.TemporaryDirectory() as d:
        kp = os.path.join(d, 'kernel')
        with open(kp, 'wb') as f:
            f.write(k)
        new, info = sk.swap(img126, kp, ARGS, None)
    old = sk.split(img126)
    sk.need(len(new) == size and len(img127) == size, 'a BOOT image is not %d bytes' % size)
    sk.need(sk.split(new)[1] == old[1] and info['cmdline'] == sk.read_payload(old[3])['cmdline'], 'more than the kernel changed')
    sk.need(extra(new) == [ARGS], 'the argument is not in the image')

    kits = {'kits': [
        {'nome': 'Modem, teste 2 (liga e desliga a energia)', 'imagem': IMAGE, 'sha256': sk.sha(new),
         'aviso': 'Só instale com o backup de efs, sec_efs, cpefs e radio fora do aparelho. Aparelho frio e sem cabo USB. O kernel liga a '
                  'energia do modem por um instante, lê o estado e desliga; não grava em partição. Risco: o iOS pode travar ou reiniciar; '
                  'se travar, segure Volume para baixo e o botão de ligar. Espere 2 minutos no iOS, volte pela Fox sem desligar, mande o '
                  'log e instale o Kit 127. Este kit ainda não rodou no aparelho.'},
        {'nome': 'Kit 127 (voltar)', 'imagem': BACK, 'sha256': sk.sha(img127),
         'aviso': 'Volta ao kit atual, sem o teste do modem.'}]}
    files = {IMAGE: gzip.compress(new, 9, mtime=0), BACK: back,
             'kit.json': (json.dumps(kits, ensure_ascii=False, indent=1) + '\n').encode(),
             'LEIA-ME.txt': README.replace('KERNEL_SHA', sk.sha(k)).encode()}
    files['SHA256SUMS'] = ''.join('%s  %s\n' % (sk.sha(b), n) for n, b in sorted(files.items())).encode()
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_STORED) as z:
        for n in sorted(files):
            z.writestr(zipfile.ZipInfo('modem/' + n, (2026, 12, 28, 0, 0, 0)), files[n])

    # what the app will do: kit.json, then each image's hash and size
    with zipfile.ZipFile(out) as z:
        sk.need(z.testzip() is None, 'the package does not read back')
        for e in json.loads(z.read('modem/kit.json'))['kits']:
            b = gzip.decompress(z.read('modem/' + e['imagem']))
            sk.need(sk.sha(b) == e['sha256'] and len(b) == size and sk.avb_ok(b), e['imagem'] + ' does not read back')
    return dict(kernel=sk.sha(k), where=where, image=sk.sha(new), kits=kits)


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    r = pack(*sys.argv[1:])
    with open(sys.argv[3], 'rb') as f:
        whole = hashlib.sha256(f.read()).hexdigest()
    print('kernel   %s (%s)' % (r['kernel'], r['where']))
    print('image    %s  %s' % (r['image'], IMAGE))
    print('package  %s  %s' % (whole, sys.argv[3]))


if __name__ == '__main__':
    main()
