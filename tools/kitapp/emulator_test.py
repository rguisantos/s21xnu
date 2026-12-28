#!/usr/bin/env python3
"""Runs the app on an Android emulator with a made-up su and files for the partitions: pick a kit, install it, bring the log back, share it.

  emulator_test.py APK DUALBOOT_DIR SHOTS_DIR
The emulator is Google's rootable image. su is replaced by a script that runs the command as the app itself, with S21XNU_* pointing
into /data/local/tmp/sim, so this shows the app's own steps on a real Android, not that KernelSU grants root on the phone.
"""
import gzip
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

apk, dual, shots = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
SIM = '/data/local/tmp/sim'
APP = 'org.s21xnu.kitapp'


def adb(*a, ok=True):
    r = subprocess.run(['adb'] + [str(x) for x in a], capture_output=True)
    out = r.stdout.decode('utf-8', 'replace')
    assert r.returncode == 0 or not ok, (a, out, r.stderr.decode())
    return out


def sh(cmd, ok=True):
    return adb('shell', cmd, ok=ok)


def nodes():
    sh('uiautomator dump /sdcard/ui.xml >/dev/null 2>&1', ok=False)
    try:
        return list(ET.fromstring(adb('exec-out', 'cat', '/sdcard/ui.xml')).iter('node'))
    except ET.ParseError:
        return []


def wait(pattern, enabled=False, seconds=60):
    end, seen = time.time() + seconds, []
    while time.time() < end:
        seen = nodes()
        for n in seen:
            if re.search(pattern, n.get('text') or n.get('content-desc') or '') and (not enabled or n.get('enabled') == 'true'):
                return n
        time.sleep(1)
    shot('erro')
    raise SystemExit('not on screen: %s\nseen: %s' % (pattern, [n.get('text') for n in seen if n.get('text')]))


def tap(pattern, **more):
    x0, y0, x1, y1 = map(int, re.findall(r'\d+', wait(pattern, enabled=True, **more).get('bounds')))
    x, y = (x0 + x1) // 2, (y0 + y1) // 2
    sh('input swipe %d %d %d %d 80' % (x, y, x, y))   # a tap of 0 ms is sometimes lost
    time.sleep(1)


def shot(name):
    shots.mkdir(parents=True, exist_ok=True)
    (shots / (name + '.png')).write_bytes(subprocess.run(['adb', 'exec-out', 'screencap', '-p'], capture_output=True, check=True).stdout)


def image(tag):
    return (b'ANDROID!' + tag).ljust(64 << 20, b'\0')


def digest(path):
    return sh('sha256sum ' + path).split()[0]


def main():
    sha = lambda b: hashlib.sha256(b).hexdigest()
    android, old, new = image(b'android'), image(b'kit123'), image(b'kit125')
    w = shots / 'files'
    w.mkdir(parents=True, exist_ok=True)
    (w / 'BOOT').write_bytes(android)
    (w / 'xnu-boot.img').write_bytes(old)
    (w / 'SHA256SUMS').write_text('%s  stock-boot.img\n%s  xnu-boot.img\n' % (sha(android), sha(old)))
    (w / 'xnu-log-7.txt').write_text('sweet: made-up log\n')
    (w / 'su').write_text('#!/system/bin/sh\n[ "$1" = -c ] || exit 9\nexport S21XNU_DIR=%s/cache/s21xnu S21XNU_ORS=%s/cache/recovery/openrecoveryscript '
                          'S21XNU_BOOT_DEV=%s/BOOT S21XNU_VENDOR_DEV=%s/VENDOR S21XNU_REBOOT="touch %s/rebooted" S21XNU_RECOVERY=0\nexec sh -c "$2"\n'
                          % ((SIM,) * 5))
    with zipfile.ZipFile(w / 'kit-teste.zip', 'w') as z:
        z.writestr('kit-teste/a.img.gz', gzip.compress(new, 1))
        z.writestr('kit-teste/kit.json', json.dumps({'kits': [
            {'nome': 'Kit de teste', 'imagem': 'a.img.gz', 'sha256': sha(new), 'bases': [sha(old)], 'aviso': 'Tire o cabo USB antes de testar o desligamento.'},
            {'nome': 'Kit de teste, variante', 'imagem': 'a.img.gz', 'sha256': sha(new)}]}))
    adb('root')
    adb('wait-for-device')
    sh('setenforce 0; mkdir -p %s/cache/s21xnu %s/cache/recovery' % (SIM, SIM))
    adb('push', w / 'BOOT', SIM + '/BOOT')
    adb('push', w / 'BOOT', SIM + '/VENDOR')
    adb('push', w / 'BOOT', SIM + '/cache/s21xnu/stock-boot.img')
    for f in ('xnu-boot.img', 'SHA256SUMS', 'xnu-log-7.txt'):
        adb('push', w / f, SIM + '/cache/s21xnu/' + f)
    for f in ('s21-troca.sh', 's21xnu-switch.sh', 's21-log.sh'):
        adb('push', dual / f, SIM + '/cache/s21xnu/' + f)
    sh('mkdir -p /data/local/tmp/xbin')
    adb('push', w / 'su', '/data/local/tmp/xbin/su')
    adb('push', w / 'kit-teste.zip', '/sdcard/Download/kit-teste.zip')
    print(sh('content call --uri content://media --method scan_file --arg /sdcard/Download/kit-teste.zip', ok=False))
    sh('chmod -R 777 %s; chmod 755 /data/local/tmp/xbin /data/local/tmp/xbin/su; '
       'mount -o bind /data/local/tmp/xbin /system/xbin' % SIM)
    print(sh('getenforce; ls -lZd /system/xbin /system/xbin/su; readlink /proc/self/ns/mnt /proc/1/ns/mnt /proc/$(pidof zygote64)/ns/mnt; grep xbin /proc/self/mountinfo'))
    adb('install', '-r', apk)
    sh('settings put global window_animation_scale 0; settings put global transition_animation_scale 0; input keyevent 82')
    sh('am start -W -n %s/.MainActivity' % APP)
    time.sleep(3)
    pid = sh('pidof ' + APP).strip()
    print(sh('tr "\\0" "\\n" < /proc/%s/environ | grep ^PATH; grep xbin /proc/%s/mountinfo; ls -lZ /proc/%s/root/system/xbin/ 2>&1' % ((pid,) * 3), ok=False))
    wait('Último log: 7')
    wait('Pronto')
    shot('1-inicio')

    tap('Escolher kit')
    if not any('kit-teste' in (n.get('text') or '') for n in nodes()):
        tap('Show roots|Mostrar')
        tap('^Downloads$')
    for i in range(10):                            # a slow emulator can drop a touch in the file picker
        seen = [n.get('text') for n in nodes()]
        if 'Kit de teste' in seen:
            break
        if 'kit-teste.zip' in seen:
            if i % 3 == 0:
                tap('kit-teste')
            elif i % 3 == 1:                       # the card's icon, above its name
                n = [n for n in nodes() if n.get('text') == 'kit-teste.zip']
                if n:
                    x0, y0, x1, _ = map(int, re.findall(r'\d+', n[0].get('bounds')))
                    sh('input tap %d %d' % ((x0 + x1) // 2, y0 - 250))
            else:
                sh('input keyevent TAB; input keyevent DPAD_DOWN; input keyevent ENTER')
            print('touch', i, sh('logcat -d -t 400 | grep -iE "documentsui|DocumentsProvider|kitapp|ActivityTaskManager" | tail -8', ok=False))
        time.sleep(3)
    tap('^Kit de teste$', seconds=120)
    wait('Kit de teste conferido', seconds=180)
    shot('2-kit')

    def ask(level, temp):
        """Opens the install dialog with this battery; its text."""
        sh('dumpsys battery set level %d; dumpsys battery set temp %d' % (level, temp))
        time.sleep(2)
        tap('Instalar e reiniciar')
        return wait('grava a partição BOOT').get('text')

    heat, low = 'Bateria em 45 °C', 'Bateria em 20%'
    # nothing wrong: no warning, the usual button
    said = ask(80, 419)
    assert said.startswith('Isto grava'), said
    wait('(?i)^gravar e reiniciar$')
    shot('3-confirmar')
    tap('(?i)^cancelar$')
    # one warning at a time; cancelling writes nothing
    for level, temp, there, absent in ((80, 455, heat, low), (20, 300, low, heat)):
        said = ask(level, temp)
        assert there in said and absent not in said, said
        wait('(?i)^pular aviso e gravar$')
        tap('(?i)^cancelar$')
    assert digest(SIM + '/BOOT') == sha(android)
    # both, skipped: it installs
    said = ask(20, 455)
    assert heat in said and low in said, said
    shot('3-pular')
    tap('(?i)^pular aviso e gravar$')
    wait('BOOT com o teste', seconds=180)
    shot('4-gravado')
    assert digest(SIM + '/BOOT') == sha(new) == digest(SIM + '/cache/s21xnu/xnu-boot.img')
    sh('test -e %s/rebooted' % SIM)
    assert sh('cat %s/cache/recovery/openrecoveryscript' % SIM).strip() == 'cmd sh %s/cache/s21xnu/s21-log.sh volta' % SIM

    tap('^Compartilhar$')
    time.sleep(5)
    shot('5-compartilhar')
    sh('input keyevent BACK')
    wait('Copiado para Downloads: xnu-log-7')
    assert sh('cat /sdcard/Download/xnu-log-7-*.txt').strip() == 'sweet: made-up log'
    print('emulator: ok')


try:
    main()
finally:
    print(sh('logcat -d -b crash | grep -A25 "Process: %s"' % APP, ok=False))
