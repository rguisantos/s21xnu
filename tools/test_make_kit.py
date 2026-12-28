#!/usr/bin/env python3
"""A finished kit zip on a made-up phone: preparar.sh and the real switch scripts, with files in place of the partitions.

  test_make_kit.py KIT.zip N DUALBOOT_DIR      DUALBOOT_DIR = lab/s21xnu-p3s/dualboot of S21-baremetal
"""
import gzip
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

ZIP, N, DUAL = sys.argv[1], int(sys.argv[2]), pathlib.Path(sys.argv[3])


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


with tempfile.TemporaryDirectory() as t:
    t = pathlib.Path(t)
    zipfile.ZipFile(ZIP).extractall(t)
    kit, cache, bin_ = t / ('kit%d' % N), t / 'cache/s21xnu', t / 'bin'
    kits = {k['imagem'].split('-boot')[0]: k['sha256'] for k in json.loads((kit / 'kit.json').read_text())['kits']}
    word, = [k.split('-')[1] for k in kits if '-' in k]
    boot, vendor, mark = t / 'BOOT', t / 'VENDOR', t / 'rebooted'
    boot.write_bytes((b'ANDROID!' + b'android').ljust(64 << 20, b'\0'))
    vendor.write_bytes(b'v' * (1 << 20))
    android = sha(boot)
    bin_.mkdir()
    # su -c CMD: the command as root, with /cache/s21xnu being our folder
    (bin_ / 'su').write_text('#!/bin/bash\n[ "$1" = -c ]\nexec sh -c "${2//\\/cache\\/s21xnu/%s}"\n' % str(cache).replace('/', '\\/'))
    (bin_ / 'su').chmod(0o755)
    env = dict(os.environ, PATH='%s:%s' % (bin_, os.environ['PATH']), S21XNU_BOOT_DEV=str(boot), S21XNU_VENDOR_DEV=str(vendor),
               S21XNU_DIR=str(cache), S21XNU_REBOOT='touch %s' % mark, S21XNU_RECOVERY='0', S21XNU_DOWNLOAD=str(t / 'none'))

    def sh(*a, ok=True):
        r = subprocess.run([str(x) for x in a], env=env, capture_output=True, text=True, cwd=t)
        assert (r.returncode == 0) == ok, (a, r.stdout[-900:], r.stderr[-900:])
        return r.stdout

    # the phone as it is: an unknown test kit prepared, Android in BOOT
    other = t / 'other.img'
    other.write_bytes((b'ANDROID!' + b'camera').ljust(64 << 20, b'\0'))
    sh('sh', DUAL / 's21-troca.sh', 'prepara', other)
    for arg, name in (((), 'kit%d' % N), ((word,), 'kit%d-%s' % (N, word)), ((str(N - 1),), 'kit%d' % (N - 1)), (('volta',), 'kit123'),
                      ((), 'kit%d' % N)):
        assert 'Pronto: %s ' % name in sh('bash', kit / 'preparar.sh', *arg)
        assert sha(cache / 'xnu-boot.img') == kits[name] and sha(boot) == android       # only prepared, BOOT untouched
    sh('bash', kit / 'preparar.sh', '999', ok=False)
    sh('sh', cache / 's21-troca.sh', 'teste')
    assert sha(boot) == kits['kit%d' % N] and mark.exists()
    sh('sh', cache / 's21-troca.sh', 'android')
    assert sha(boot) == android
    # a damaged download changes nothing
    f = kit / ('kit%d-%s-boot.img.gz' % (N, word))
    f.write_bytes(f.read_bytes()[:-9] + b'x' * 9)
    sh('bash', kit / 'preparar.sh', word, ok=False)
    assert sha(cache / 'xnu-boot.img') == kits['kit%d' % N]
print('kit %d package: ok' % N)
