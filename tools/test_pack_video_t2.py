#!/usr/bin/env python3
"""teste2.sh from the real package, with a made-up `su`, phone and firmware tool: python3 tools/test_pack_video_t2.py video-chip-1.zip BAREMETAL

The BOOT must be written only after the firmware was written and read back, the image checked and the owner's yes."""
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pack_video_t2 as p  # noqa: E402

SU = r'''#!/bin/bash
c="$2"
c="${c//\/cache/$PHONE/cache}"; c="${c//\/vendor/$PHONE/vendor}"; c="${c//\/sdcard/$PHONE/sdcard}"; c="${c//\/sys\/class/$PHONE/sys/class}"
[ "$c" = "id -u" ] && { echo "${UID_SAID:-0}"; exit; }
exec sh -c "$c"
'''
TOOL = r'''
import os, sys
m, w = os.environ["MODE"], "--confirmar" in sys.argv
flag = os.environ["PHONE"] + "/written"
if m == "refuse": print("RECUSADO: bateria em 12% sem carregador"); sys.exit(2)
if m == "crash": raise SystemExit("CANNOT LINK EXECUTABLE")
if m == "lost" and not w: print("SIMULAÇÃO: nada foi gravado. Para gravar: --confirmar GRAVAR-VIDEO"); sys.exit(0)
blk = 1234 if m == "elsewhere" else 54743040
if w and not os.path.exists(flag): open(flag, "w"); print("gravado e conferido. Boot-args: s21drop=%d s21mfc=4" % blk)
else: print("ele já tem %s; nada a fazer. Boot-arg: s21drop=%d" % ("estes arquivos" if "--biblioteca" in sys.argv else "este firmware", blk))
'''
TROCA = r'''
D=$(dirname "$0"); echo "$1" >> "$D/calls"
[ "$1" = prepara ] && { [ "$MODE" = fullcache ] && exit 1; cp "$2" "$D/xnu-boot.img"; }
exit 0
'''


def exercise(out, folder, name, d):
    """what the phone does with OUT's NAME.sh, for each thing that can go wrong"""
    def run(mode, says='sim\n', firmware=True, uid='0', damage=False):
        w = tempfile.mkdtemp(dir=d)
        phone = os.path.join(w, 'phone')
        for x in ('cache/s21xnu', 'vendor/firmware', 'sdcard/Download', 'sys/class/power_supply/battery', 'bin'):
            os.makedirs(os.path.join(phone, x))

        def put(path, text):
            with open(os.path.join(phone, path), 'w') as f:
                f.write(text)
        if firmware:
            put('vendor/firmware/mfc_fw.bin', 'fw')
        put('sys/class/power_supply/battery/temp', '391\n')
        put('sys/class/power_supply/battery/capacity', '55\n')
        put('cache/s21xnu/s21-troca.sh', TROCA)
        put('bin/su', SU)
        os.chmod(os.path.join(phone, 'bin/su'), 0o755)
        with zipfile.ZipFile(out) as z:
            z.extractall(w)
        k = os.path.join(w, folder)
        with open(os.path.join(k, 'ferramentas/video/mfc_drop_add.py'), 'w') as f:
            f.write(TOOL)
        if not damage:
            subprocess.run('grep -v SHA256SUMS SHA256SUMS | cut -c67- | while read -r f; do sha256sum "$f"; done > s; mv s SHA256SUMS', shell=True, cwd=k, check=True)
        env = dict(os.environ, PATH=os.path.join(phone, 'bin') + ':' + os.environ['PATH'], PHONE=phone, MODE=mode, UID_SAID=uid, PREFIX='/nowhere')
        r = subprocess.run(['bash', name + '.sh'], cwd=k, env=env, input=says, capture_output=True, text=True)
        calls = os.path.join(phone, 'cache/s21xnu/calls')
        kept = open(os.path.join(phone, 'sdcard/Download/' + name + '.txt')).read()
        assert not os.path.exists(os.path.join(k, 'pronto.img')) and not r.stderr.strip(), r.stderr
        return r.stdout, open(calls).read().split() if os.path.exists(calls) else [], kept

    said, calls, kept = run('ok')
    assert calls == ['prepara', 'teste'] and 'PRONTO. Bateria: 55%, 39 °C' in kept, said
    said, calls, kept = run('ok', says='\n')
    assert calls == ['prepara'] and 'Nada foi gravado na BOOT' in said
    for what, a in {'refused by the tool': dict(mode='refuse'), 'Python that does not start': dict(mode='crash'), 'write that did not stay': dict(mode='lost'),
                    'pack elsewhere': dict(mode='elsewhere'), 'no firmware in Android': dict(mode='ok', firmware=False),
                    'no root': dict(mode='ok', uid='10234'), 'damaged zip': dict(mode='ok', damage=True)}.items():
        said, calls, kept = run(**a)
        assert calls == [] and 'PAREI' in kept and 'PRONTO' not in said, (what, said)
        print('ok  stops before the BOOT:', what)
    said, calls, kept = run('fullcache')
    assert calls == ['prepara'] and 'PAREI' in kept
    print('ok  writes the BOOT only with the firmware in place and the owner\'s yes')



def main():
    old, baremetal = sys.argv[1:]
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, 'k.zip')
        p.pack(old, baremetal, out)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
        assert 'video-teste2b/kit.json' not in names and not any('mfc_fw' in n for n in names)
        exercise(out, 'video-teste2b', 'teste2', d)


if __name__ == '__main__':
    main()
