#!/usr/bin/env python3
"""Host tests of the kit app: s21kit.sh with the real switch scripts and files for partitions, Kit.java and GitHub.java on the JVM.

  test_kitapp.py DUALBOOT_DIR JSON_JAR
DUALBOOT_DIR is lab/s21xnu-p3s/dualboot of S21-baremetal; JSON_JAR is org.json from Maven Central.
"""
import base64
import gzip
import hashlib
import http.server
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = HERE / 'assets/s21kit.sh'


def sha(b):
    return hashlib.sha256(b).hexdigest()


def image(tag, size=1 << 20):
    return (b'ANDROID!' + tag).ljust(size, b'\0')


def shell(sh, dual, t):
    boot, vendor, d, ors, marker = t / 'BOOT', t / 'VENDOR', t / 'cache/s21xnu', t / 'cache/recovery/openrecoveryscript', t / 'rebooted'
    android, old, new = image(b'android'), image(b'kit123'), image(b'kit125')
    boot.write_bytes(android)
    vendor.write_bytes(image(b'v'))
    (t / 'old.img').write_bytes(old)
    (t / 'new.img').write_bytes(new)
    env = dict(os.environ, S21XNU_BOOT_DEV=str(boot), S21XNU_VENDOR_DEV=str(vendor), S21XNU_DIR=str(d), S21XNU_ORS=str(ors),
               S21XNU_REBOOT='touch %s' % marker, S21XNU_RECOVERY='0', S21XNU_DOWNLOAD=str(t / 'none'))

    def run(*a, ok=True, script=SCRIPT, **more):
        r = subprocess.run([sh, str(script)] + list(a), env=dict(env, **more), capture_output=True, text=True)
        assert (r.returncode == 0) == ok, (a, r.returncode, r.stdout, r.stderr)
        return r.stdout

    # nothing on the phone yet
    assert 'troca=1' not in run('estado')
    assert 'ERRO' in run('prepara', str(t / 'new.img'), sha(new), '-', ok=False)
    # the phone as it is: kit 123 prepared by the old scripts, Android in BOOT
    run('prepara', str(t / 'old.img'), script=dual / 's21-troca.sh')
    shutil.copy(dual / 's21-log.sh', d)
    assert 'preparado=' + sha(old) in run('estado')
    # refusals change nothing
    assert 'não confere' in run('prepara', str(t / 'new.img'), sha(old), '-', ok=False)
    assert 'nada foi trocado' in run('prepara', str(t / 'new.img'), sha(new), '0' * 64, ok=False)
    assert 'nada foi gravado' in run('grava', sha(new), '1', ok=False)
    assert (d / 'xnu-boot.img').read_bytes() == old and boot.read_bytes() == android and not ors.exists() and not marker.exists()
    # install, restart, then what Fox does with the script
    assert run('prepara', str(t / 'new.img'), sha(new), '0' * 64 + ',' + sha(old)).endswith('OK\n')
    assert boot.read_bytes() == android
    run('grava', sha(new), '1')
    assert boot.read_bytes() == new and marker.exists()
    run('estado')                                  # the phone may still be shutting down: the request to Fox stays
    line = ors.read_text()
    assert line == 'cmd sh %s/s21-log.sh volta\n' % d
    marker.unlink()
    ors.unlink()                                   # TWRP deletes it before running it
    (t / 'pmsg').write_bytes(b'sweet: hello\nwifi: up\n\0\0')
    subprocess.run([sh, '-c', line[4:]], env=dict(env, S21XNU_PMSG=str(t / 'pmsg'), S21XNU_RECOVERY='1'), check=True, capture_output=True)
    assert boot.read_bytes() == android and marker.exists()
    assert 'log=1 ' in run('estado') and run('log', '1') == 'sweet: hello\nwifi: up\n'
    assert 'ERRO' in run('log', '../x', ok=False)
    # preparing the same kit again is fine; without the automatic return nothing is left for Fox
    run('prepara', str(t / 'new.img'), sha(new), sha(old))
    run('grava', sha(new), '0')
    assert not ors.exists()
    run('android', script=d / 's21-troca.sh')
    # someone else's script is kept, ours is dropped once Android is back
    ors.write_text('wipe cache\n')
    assert 'AVISO' in run('grava', sha(new), '1') and ors.read_text() == 'wipe cache\n'
    run('estado')
    assert ors.exists()
    ors.write_text(line)
    run('estado')
    assert ors.exists()
    run('android', script=d / 's21-troca.sh')
    run('estado')
    assert not ors.exists()
    # a write that fails leaves nothing for Fox
    boot.write_bytes(image(b'something else'))
    run('grava', sha(new), '1', ok=False)
    assert not ors.exists()


MAIN = '''package org.s21xnu.kitapp;
import java.io.File;
public class Main {
    public static void main(String[] a) throws Exception {
        try {
            if (a[0].equals("list")) for (Kit k : Kit.list(new File(a[1]))) System.out.println(k.name + "|" + k.bases);
            if (a[0].equals("extract")) Kit.list(new File(a[1])).get(0).extract(new File(a[1]), new File(a[2]));
            if (a[0].equals("quote")) System.out.print(Root.quote(a[1]));
            if (a[0].equals("put")) new GitHub(a[1], a[2], "tok").putLog("x.txt", "ol\\u00e1".getBytes("UTF-8"), "Log 1");
            if (a[0].equals("kits")) System.out.println(new GitHub(a[1], a[2], "tok").kits());
            if (a[0].equals("get")) new GitHub(a[1], a[2], "tok").getKit("b.zip", new File(a[3]));
        } catch (java.io.IOException e) { System.out.println("IO " + e.getMessage()); System.exit(1); }
    }
}'''
BASE64 = '''package android.util;
public class Base64 { public static final int NO_WRAP = 2;
    public static String encodeToString(byte[] b, int f) { return java.util.Base64.getEncoder().encodeToString(b); } }'''


def java(jar, t):
    src = t / 'src'
    src.mkdir()
    (src / 'Main.java').write_text(MAIN)
    (src / 'Base64.java').write_text(BASE64)
    app = HERE / 'src/org/s21xnu/kitapp'
    subprocess.run(['javac', '-encoding', 'UTF-8', '-cp', jar, '-d', str(t / 'cls'), str(src / 'Main.java'), str(src / 'Base64.java')]
                   + [str(app / f) for f in ('Kit.java', 'GitHub.java', 'Root.java')], check=True)

    def run(*a, ok=True):
        r = subprocess.run(['java', '-Dfile.encoding=UTF-8', '-Dstdout.encoding=UTF-8', '-cp', '%s:%s' % (jar, t / 'cls'), 'org.s21xnu.kitapp.Main'] + [str(x) for x in a],
                           capture_output=True, text=True)
        assert (r.returncode == 0) == ok, (a, r.stdout, r.stderr)
        return r.stdout

    img = image(b'kit', 64 << 20)

    def kit(name, data, digest=None, kits=None, folder='kit/'):
        with zipfile.ZipFile(t / name, 'w') as z:
            z.writestr(folder + 'b.img.gz', gzip.compress(data, 1))
            z.writestr(folder + 'kit.json', json.dumps({'kits': kits if kits is not None else [
                {'nome': 'Kit A', 'imagem': 'b.img.gz', 'sha256': digest or sha(data), 'bases': ['1' * 64, '2' * 64]}]}))
        return t / name

    good = kit('good.zip', img)
    assert run('list', good) == 'Kit A|%s,%s\n' % ('1' * 64, '2' * 64)
    run('extract', good, t / 'o')
    assert (t / 'o').read_bytes() == img
    for bad in (kit('hash.zip', img, '3' * 64), kit('short.zip', img[:-1]), kit('long.zip', img + b'x')):
        run('extract', bad, t / 'p', ok=False)
        assert not (t / 'p').exists()
    run('list', kit('none.zip', b'', kits=[]), ok=False)
    run('list', kit('deep.zip', b'', folder='a/b/'), ok=False)
    assert run('quote', "a'b c") == "'a'\\''b c'"

    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers['Authorization'], self.headers['Accept']))
            say = {'/repos/o/priv': b'{"private":true}', '/repos/o/pub': b'{"private":false}', '/repos/o/priv/contents/kits/b.zip': b'zip',
                   '/repos/o/priv/contents/kits': b'[{"name":"a.zip"},{"name":"b.zip"},{"name":"x.txt"}]'}.get(self.path)
            self.send_response(200 if say else 404)
            self.end_headers()
            self.wfile.write(say or b'')

        def do_PUT(self):
            seen.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(201)
            self.end_headers()
            self.wfile.write(b'{}')

    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = 'http://127.0.0.1:%d' % srv.server_port
    run('put', api, 'o/priv')
    path, body = seen[-1]
    assert path == '/repos/o/priv/contents/logs/x.txt' and base64.b64decode(body['content']).decode() == 'olá'
    n = len(seen)
    assert 'é público' in run('put', api, 'o/pub', ok=False) and len(seen) == n + 1
    assert run('kits', api, 'o/priv') == '[b.zip, a.zip]\n'
    run('get', api, 'o/priv', t / 'z')
    assert (t / 'z').read_bytes() == b'zip' and 'raw' in seen[-1][2] and seen[-1][1] == 'Bearer tok'
    assert '404' in run('kits', api, 'o/gone', ok=False)
    run('kits', api, 'o/../x', ok=False)


def main():
    dual, jar = pathlib.Path(sys.argv[1]).resolve(), str(pathlib.Path(sys.argv[2]).resolve())
    for sh in ('dash', 'bash'):
        with tempfile.TemporaryDirectory() as t:
            shell(sh, dual, pathlib.Path(t))
    with tempfile.TemporaryDirectory() as t:
        java(jar, pathlib.Path(t))
    print('kitapp: ok')


main()
