#!/usr/bin/env python3
"""Make the zip that the S21 Kits app installs: a new kernel on the owner's kit 123 BOOT, with the way back to the last kits.

  make_kit.py N KERNEL LAST_KIT.zip OUT_DIR --run RUN_ID [--sha KERNEL_SHA256] [--note TEXT]
              [--args ARGS] [--second WORD ARGS NAME NOTE]

N is the kit's number; LAST_KIT.zip is kitN-1.zip of the private s21-kits repository, which holds the kit 123 image and its own.
ARGS are boot arguments added to kit 123's, which stay as they are. The second image is the light sensor's unless --second says
otherwise. docs/kitN.md becomes the package's LEIA-ME. The result is read back the way the app and preparar.sh do it. Nothing is sent or
installed. See docs/kit-app.md (branch claude/kit-app) for the format.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import swap_kernel as sk  # noqa: E402

BOOT = 64 << 20
K123 = '70ad7f2316d83faa49a3fe4c1cf2ddb6c74fc213da4319019163aeb9b432dc41'
LIGHT = ('O mesmo kit com o sensor de luz ligado. Ligue o Brilho Automático em Ajustes > Acessibilidade > Tela e Tamanho do Texto. '
         'O sensor fica atrás: cubra a traseira por 10 s e depois aponte para a luz.')

PREPARAR = '''#!/data/data/com.termux/files/usr/bin/bash
# bash preparar.sh        kit {n}
# bash preparar.sh {w}    {wname}
# bash preparar.sh {p}    kit {p}, para voltar
# bash preparar.sh volta  kit 123, para voltar
# Só copia a imagem para /cache/s21xnu; a BOOT só é gravada depois, por "s21-troca.sh teste".
set -eu
cd "$(dirname "$0")"
case "${{1:-}}" in
  "") nome=kit{n} quer={new} ;;
  {w}) nome=kit{n}-{w} quer={luz} ;;
  {p}) nome=kit{p} quer={last} ;;
  volta) nome=kit123 quer={k123} ;;
  *) echo "uso: bash preparar.sh [{w}|{p}|volta]" >&2; exit 1 ;;
esac
sha256sum -c SHA256SUMS
atual="$(su -c 'sha256sum /cache/s21xnu/xnu-boot.img')" || atual=
atual="${{atual%% *}}"
echo "Imagem preparada antes: ${{atual:-nenhuma}}"
gzip -dc "$nome-boot.img.gz" > "$nome-boot.img"
printf '%s  %s\\n' "$quer" "$nome-boot.img" | sha256sum -c -
su -c "sh /cache/s21xnu/s21-troca.sh prepara '$PWD/$nome-boot.img'"
agora="$(su -c 'sha256sum /cache/s21xnu/xnu-boot.img')"
[ "${{agora%% *}}" = "$quer" ] || {{ echo "ERRO: a cópia em /cache não confere; não use 'teste'." >&2; exit 1; }}
rm -f "$nome-boot.img"
su -c 'sh /cache/s21xnu/s21-troca.sh estado'
echo "Pronto: $nome preparado. Para gravar e reiniciar: su -c 'sh /cache/s21xnu/s21-troca.sh teste'"
'''


def sha(b):
    return hashlib.sha256(b).hexdigest()


def image(z, name):
    found, = [e for e in z.namelist() if e.endswith('/' + name) or e == name]
    img = gzip.decompress(z.read(found))
    sk.need(len(img) == BOOT, name + ' is not 64 MiB')
    return img


def plain(md):
    """the guide without its Markdown marks"""
    md = re.sub(r'^#+ ', '', md, flags=re.M)
    return re.sub(r'\*\*|`', '', md)


def read_back(path, n):
    """what the app (Kit.java) and preparar.sh check: names, sizes, hashes"""
    with zipfile.ZipFile(path) as z:
        sk.need(z.testzip() is None, 'the zip is damaged')
        kits = json.loads(z.read('kit%d/kit.json' % n))['kits']
        for k in kits:
            sk.need(sha(image(z, k['imagem'])) == k['sha256'], k['imagem'] + ' does not match kit.json')
        for line in z.read('kit%d/SHA256SUMS' % n).decode().splitlines():
            h, name = line.split('  ')
            sk.need(sha(z.read('kit%d/%s' % (n, name))) == h, name + ' does not match SHA256SUMS')
    return kits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('n', type=int)
    ap.add_argument('kernel')
    ap.add_argument('last')
    ap.add_argument('out')
    ap.add_argument('--run', required=True)
    ap.add_argument('--sha')
    ap.add_argument('--note', default='Deixe o aparelho esfriar e tire o cabo USB antes. Este kit ainda não rodou no aparelho.')
    ap.add_argument('--args')
    ap.add_argument('--second', nargs=4, default=['luz', 's21als=1', 'Kit %d com brilho automático', LIGHT])
    a = ap.parse_args()
    n, p = a.n, a.n - 1
    w, wargs, wname, wnote = a.second
    wname = wname.replace('%d', str(n))
    sk.need(re.fullmatch('[a-z]+', w) and w != 'volta', 'the second image needs a plain word')
    kernel = sha(open(a.kernel, 'rb').read())
    sk.need(a.sha in (None, kernel), 'the kernel is %s, not %s' % (kernel, a.sha))
    d = os.path.join(a.out, 'kit%d' % n)
    os.makedirs(d)
    with zipfile.ZipFile(a.last) as z:
        base, last = image(z, 'kit123-boot.img.gz'), image(z, 'kit%d-boot.img.gz' % p)
        said, = [k['sha256'] for k in json.loads(z.read('kit%d/kit.json' % p))['kits'] if k['imagem'] == 'kit%d-boot.img.gz' % p]
    sk.need(sha(base) == K123, 'the kit 123 image is another one')
    sk.need(sha(last) == said and sk.avb_ok(last), 'the last kit does not match its own kit.json')

    with tempfile.TemporaryDirectory() as t:
        pem = os.path.join(t, 'key.pem')
        subprocess.run(['openssl', 'genrsa', '-out', pem, '4096'], check=True, capture_output=True)
        new, info = sk.swap(base, a.kernel, a.args, pem)
        luz, more = sk.swap(base, a.kernel, wargs, pem)
    old = sk.read_payload(sk.split(last)[3])
    sk.need(sk.split(last)[1] == sk.split(new)[1] and old['cmdline'] == info['cmdline'], 'shim or command line differ from the last kit')
    sk.need(info['extra'] == a.args and more['extra'] == wargs, 'the arguments asked for are not in the images')

    images = [('kit%d' % n, new), ('kit%d-%s' % (n, w), luz), ('kit%d' % p, last), ('kit123', base)]
    for name, img in images:
        with open(os.path.join(d, name + '-boot.img.gz'), 'wb') as f:
            f.write(gzip.compress(img, 9, mtime=0))
    words = [('Kit %d' % n, a.note), (wname, wnote), ('Kit %d (voltar)' % p, 'Volta ao kit anterior.'),
             ('Kit 123 (voltar)', 'Volta à BOOT de antes do kit 125.')]
    kits = [dict(nome=w, imagem=name + '-boot.img.gz', sha256=sha(img), aviso=note) for (name, img), (w, note) in zip(images, words)]

    def text(name, s):
        with open(os.path.join(d, name), 'w', encoding='utf-8', newline='\n') as f:
            f.write(s)

    text('kit.json', json.dumps({'kits': kits}, ensure_ascii=False, indent=1))
    text('preparar.sh', PREPARAR.format(n=n, p=p, w=w, wname=wname, new=sha(new), luz=sha(luz), last=said, k123=K123))
    guide = open(os.path.join(HERE, '../docs/kit%d.md' % n), encoding='utf-8').read()
    text('LEIA-ME.txt', plain(guide) + '''
Pelo Termux, dentro desta pasta:
  bash preparar.sh
  su -c 'sh /cache/s21xnu/s21-troca.sh teste'     (grava a BOOT e reinicia)
Voltar ao Android, na Fox:  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
%s: bash preparar.sh %s
Kit %d: bash preparar.sh %d      Kit 123: bash preparar.sh volta

Kernel: run %s, SHA-256 %s
''' % (wname, w, p, p, a.run, kernel))
    names = sorted(os.listdir(d))
    text('SHA256SUMS', ''.join('%s  %s\n' % (sha(open(os.path.join(d, x), 'rb').read()), x) for x in names))
    path = os.path.join(a.out, 'kit%d.zip' % n)
    with zipfile.ZipFile(path, 'x', zipfile.ZIP_DEFLATED) as z:
        for x in names + ['SHA256SUMS']:
            z.write(os.path.join(d, x), 'kit%d/%s' % (n, x))
    for k in read_back(path, n):
        print('%s  %s' % (k['sha256'], k['nome']))
    print('%s  kernel' % kernel)
    print('%s  %s' % (sha(open(path, 'rb').read()), os.path.basename(path)))


if __name__ == '__main__':
    main()
