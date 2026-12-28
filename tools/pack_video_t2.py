#!/usr/bin/env python3
"""video-teste2b.zip: test 2 of the video codec again, in one command that cannot leave the firmware out (logs 139 and 143).

  pack_video_t2.py video-chip-1.zip BAREMETAL OUT.zip

The BOOT is video-chip-1.zip's, unchanged. There is no kit.json on purpose: the app would install it without the firmware."""
import gzip
import hashlib
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pack_video2 import TOOLS  # noqa: E402

IMAGE = 'a089ec96b60cc4072798662d722fe87aa3a6400cb42c90cfc648b438803e2852'
README = '''Vídeo pelo chip, teste 2, em um comando só

No Termux, dentro desta pasta:  bash teste2.sh

Ele põe o firmware do seu Android no pacote do iOS, confere, prepara a BOOT e pergunta antes de gravar e
reiniciar. Se algo falhar, ele para sem tocar na BOOT, e o motivo fica em Download/teste2.txt.

Na tela de bloqueio do iOS, conte 1 minuto sem tocar em nada, volte com volume + e volume - por 3 segundos e envie o log.
Com mais tempo que isso, o log perde o trecho do teste (log 145).
Pode travar e reiniciar. Voltar ao Android, na Fox:
  mount /cache ; sh /cache/s21xnu/s21-troca.sh android
'''


def sha(b):
    return hashlib.sha256(b).hexdigest()


def pack(old, baremetal, out):
    with zipfile.ZipFile(old) as z:
        image = z.read([n for n in z.namelist() if n.endswith('/video4-boot.img.gz')][0])
    if sha(gzip.decompress(image)) != IMAGE:
        raise SystemExit('refused: not the BOOT of test 2')
    body = {'video4-boot.img.gz': image, 'LEIA-ME.txt': README.encode()}
    with open(os.path.join(HERE, 'video/teste2.sh'), 'rb') as f:
        body['teste2.sh'] = f.read()
    for t in TOOLS:
        with open(os.path.join(baremetal, 'lab/s21xnu-p3s', t), 'rb') as f:
            body['ferramentas/' + t] = f.read()
    body['SHA256SUMS'] = ''.join('%s  %s\n' % (sha(b), n) for n, b in sorted(body.items())).encode()
    with zipfile.ZipFile(out, 'x') as z:
        for n in sorted(body):
            z.writestr(zipfile.ZipInfo('video-teste2b/' + n, (2026, 12, 28, 0, 0, 0)), body[n],
                       zipfile.ZIP_STORED if n.endswith('.gz') else zipfile.ZIP_DEFLATED)
    with open(out, 'rb') as f:
        return sha(f.read())


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    print(pack(*sys.argv[1:]))
