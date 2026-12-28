#!/usr/bin/env python3
"""Put another kernel into a boot image that already works on the phone; everything else in it stays.

  swap_kernel.py BOOT.img KERNEL OUT.img [--args "s21als=1"] [--calliope FILE] [--lab-key PEM]

BOOT.img is the BOOT image of the last p3s kit (S21-baremetal's prepare_xnu_boot.py): boot v3, the shim as its kernel, the
SWEETXNU payload in its ramdisk, an AVB footer. Kept: header, shim, ADT, command line. New: the kernel's segments, and the
footer's size, digest and signature. --args go to the ADT's sweet-boot-args (patch 0247; a kernel without it ignores them),
because the command line is full; "name=" takes one out again. --lab-key signs with that RSA4096 key; without it a new key is
made and thrown away, as prepare_xnu_boot.py does (the phone is unlocked, no key of ours is trusted either way).

--calliope puts the phone's own /vendor/firmware/calliope_sram.bin into the ADT for the speaker (patch 0260). The result then
holds Samsung's firmware: keep it on the phone, do not share it.

Only files are written. An image with a RAM disk or Wi-Fi files inside its payload is refused.
"""
import argparse
import hashlib
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402
import adt_bootargs  # noqa: E402
import mkpayload  # noqa: E402

PAGE, HEADER = 4096, 1580
FDT, INITRD = 0x8b080000, 0x84080000            # where the LK puts its tree and the first ramdisk
VENDOR_MOST = 32 << 20                          # the vendor ramdisk in front of ours is about 12 MB


def need(ok, why):
    if not ok:
        raise SystemExit('refused: ' + why)


def up(n, a=PAGE):
    return (n + a - 1) & ~(a - 1)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read_payload(p):
    need(p[:8] == b'SWEETXNU' and struct.unpack_from('<I', p, 8)[0] == 1, 'no SWEETXNU payload, version 1')
    nsegs, = struct.unpack_from('<I', p, 12)
    virt, entry, aoff, asize, end, phys, mem = struct.unpack_from('<7Q', p, 0x10)
    segs = [struct.unpack_from('<4Q', p, mkpayload.SEG_TABLE + 32 * i) for i in range(nsegs)]
    need(aoff + asize <= len(p) and all(o + n <= len(p) for _, _, o, n in segs), 'payload cut short')
    line = p[mkpayload.CMDLINE:mkpayload.CMDLINE + mkpayload.BOOT_LINE_LENGTH].split(b'\0')[0].decode('ascii')
    return dict(virt=virt, entry=entry, adt=p[aoff:aoff + asize], end=end, phys=phys, mem=mem, segs=segs, cmdline=line)


def split(img):
    """header page, shim, ramdisk padding, payload, length of the signed part"""
    need(img[:8] == b'ANDROID!' and len(img) > PAGE, 'not a boot image')
    ksize, rsize = struct.unpack_from('<2I', img, 8)
    need(struct.unpack_from('<I', img, 40)[0] == 3 and struct.unpack_from('<I', img, 20)[0] == HEADER, 'not boot v3')
    rd = PAGE + up(ksize)
    body = rd + up(rsize)
    need(body <= len(img), 'image cut short')
    shim, ramdisk = img[PAGE:PAGE + ksize], img[rd:rd + rsize]
    need(shim[56:60] == b'ARM\x64', 'the kernel slot holds no arm64 Image (the shim)')
    at = ramdisk.find(b'SWEETXNU')
    need(0 <= at < 8 and not any(ramdisk[:at]), 'the ramdisk is not a kit payload (an Android boot image?)')
    return img[:PAGE], shim, ramdisk[:at], ramdisk[at:], body


def vbmeta(img):
    foot = img[-64:]
    need(foot[:4] == b'AVBf', 'no AVB footer: give the whole 64 MiB image')
    size, off, n = struct.unpack_from('>3Q', foot, 12)
    meta = img[off:off + n]
    need(meta[:4] == b'AVB0' and len(meta) == n, 'no vbmeta where the footer says')
    auth, aux, alg = struct.unpack_from('>2QI', meta, 12)
    hoff, hsize, soff, ssize, koff, ksize = struct.unpack_from('>6Q', meta, 32)
    doff, dsize = struct.unpack_from('>2Q', meta, 96)
    need(alg == 2 and (hsize, ssize, ksize) == (32, 512, 1032), 'vbmeta is not SHA256_RSA4096')
    need(256 + auth + aux <= n, 'vbmeta cut short')
    d = 256 + auth + doff
    tag, follow = struct.unpack_from('>2Q', meta, d)
    need(tag == 2 and 16 + follow == dsize, 'vbmeta: one hash descriptor expected')
    name, salt, dig = struct.unpack_from('>3I', meta, d + 56)
    need(meta[d + 24:d + 56].rstrip(b'\0') == b'sha256' and dig == 32 and meta[d + 132:d + 132 + name] == b'boot',
         'vbmeta: not the sha256 of boot')
    s = d + 132 + name
    return dict(size=size, off=off, meta=meta, signed=256 + auth + aux, auth=auth, h=256 + hoff, sig=256 + soff,
                key=256 + auth + koff, desc=d, salt=meta[s:s + salt], digest=s + salt)


def signed_part(meta, v):
    return bytes(meta[:256]) + bytes(meta[256 + v['auth']:v['signed']])


def avb_ok(img):
    v = vbmeta(img)
    m = v['meta']
    body = img[:v['size']]
    n = int.from_bytes(m[v['key'] + 8:v['key'] + 520], 'big')
    h = hashlib.sha256(signed_part(m, v)).digest()
    info = bytes.fromhex('3031300d060960864801650304020105000420') + h
    want = b'\0\1' + b'\xff' * (512 - 3 - len(info)) + b'\0' + info
    got = pow(int.from_bytes(m[v['sig']:v['sig'] + 512], 'big'), 65537, n).to_bytes(512, 'big')
    return (struct.unpack_from('>Q', m, v['desc'] + 16)[0] == v['size'] and m[v['h']:v['h'] + 32] == h and got == want
            and hashlib.sha256(v['salt'] + body).digest() == m[v['digest']:v['digest'] + 32])


def sign(body, old, pem):
    v = vbmeta(old)
    meta = bytearray(v['meta'])
    out = subprocess.run(['openssl', 'rsa', '-in', pem, '-modulus', '-noout'], check=True, capture_output=True, text=True)
    n = int(out.stdout.strip().split('=')[1], 16)
    need(n.bit_length() == 4096, 'the key is not RSA4096')
    struct.pack_into('>Q', meta, v['desc'] + 16, len(body))
    meta[v['digest']:v['digest'] + 32] = hashlib.sha256(v['salt'] + body).digest()
    meta[v['key']:v['key'] + 1032] = (struct.pack('>2I', 4096, -pow(n, -1, 1 << 32) % (1 << 32)) + n.to_bytes(512, 'big')
                                      + pow(2, 8192, n).to_bytes(512, 'big'))
    msg = signed_part(meta, v)
    meta[v['h']:v['h'] + 32] = hashlib.sha256(msg).digest()
    meta[v['sig']:v['sig'] + 512] = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', pem], input=msg, check=True,
                                                  capture_output=True).stdout
    need(len(body) + len(meta) <= len(old) - 64, 'the new image does not fit the partition')
    out = bytearray(len(old))
    out[:len(body)] = body
    out[len(body):len(body) + len(meta)] = meta
    out[-64:] = old[-64:]
    struct.pack_into('>3Q', out, len(out) - 52, len(body), len(body), len(meta))
    return bytes(out)


def extra_args(blob, new, cmdline):
    root, _ = adt.parse(blob)
    chosen, = [c for c in root.children if c.name == 'chosen']
    have = (chosen.prop(adt_bootargs.NAME) or b'').rstrip(b'\0').decode('ascii').split()
    on_line = {a.split('=')[0] for a in cmdline.split()}
    for a in new.split():
        name = a.split('=')[0]
        need(name not in on_line, '%s is on the command line, which wins over the ADT' % name)
        have = [x for x in have if x.split('=')[0] != name] + ([a] if not a.endswith('=') else [])
    return adt_bootargs.put(blob, ' '.join(have)), ' '.join(have)


def add_firmware(blob, data):
    """/chosen s21-calliope: the signed audio firmware, which the hypervisor checks. Sizes as the kernel takes them."""
    need(0x10000 <= len(data) <= 0x20000 and len(data) % 4 == 0, 'calliope: %d bytes is no calliope_sram.bin' % len(data))
    root, _ = adt.parse(blob)
    chosen, = [c for c in root.children if c.name == 'chosen']
    chosen.props = [p for p in chosen.props if p[0] != 's21-calliope'] + [('s21-calliope', 0, data)]
    return adt.serialize(root)


def swap(img, kernel_path, args='', pem=None, calliope=None):
    head, shim, pad, old, body = split(img)
    need(avb_ok(img) and vbmeta(img)['size'] == body, 'the image does not match its own AVB footer: damaged?')
    o = read_payload(old)
    kernel = open(kernel_path, 'rb').read()
    need(kernel[:4] == b'\xcf\xfa\xed\xfe', 'the kernel is not a 64-bit Mach-O')
    count = sum(1 for s in mkpayload.parse_macho(kernel)['segs'] if s['vmsize'])
    need(len(o['segs']) == count, 'the old payload has %d segments, a kernel has %d: RAM disk or Wi-Fi files inside?'
         % (len(o['segs']), count))
    tree, extra = extra_args(o['adt'], args, o['cmdline']) if args else (o['adt'], None)
    need(not args or b'sweet-boot-args' in kernel, 'this kernel has no patch 0247 and would ignore --args')
    if calliope is not None:
        need(b's21-calliope' in kernel, 'this kernel has no patch 0260 and would ignore --calliope')
        tree = add_firmware(tree, calliope)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'adt.bin')
        with open(path, 'wb') as f:
            f.write(tree)
        new, _ = mkpayload.build(kernel_path, path, o['cmdline'])
        n = read_payload(new)
        need((n['phys'], n['mem'], n['cmdline'], n['adt']) == (o['phys'], o['mem'], o['cmdline'], tree),
             'the new payload does not say the same as the old one')
        need(n['end'] - n['virt'] + up(len(tree), 0x4000) + 0x8000 < n['mem'], 'the kernel does not fit its RAM')
        ramdisk = pad + new
        need(INITRD + VENDOR_MOST + len(ramdisk) <= FDT, 'the ramdisk would reach the bootloader\'s device tree')
        head = bytearray(head)
        struct.pack_into('<I', head, 12, len(ramdisk))
        out = bytes(head) + shim + bytes(-len(shim) % PAGE) + ramdisk + bytes(-len(ramdisk) % PAGE)
        if pem is None:
            pem = os.path.join(d, 'key.pem')
            subprocess.run(['openssl', 'genrsa', '-out', pem, '4096'], check=True, capture_output=True)
        out = sign(out, img, pem)
    need(avb_ok(out) and split(out)[1:4] == (shim, pad, new), 'the result does not read back')
    return out, dict(cmdline=o['cmdline'], extra=extra, kernel=sha(kernel), segments=count)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('boot')
    ap.add_argument('kernel')
    ap.add_argument('out')
    ap.add_argument('--args', default='')
    ap.add_argument('--calliope', metavar='FILE', help='calliope_sram.bin of this phone')
    ap.add_argument('--lab-key')
    a = ap.parse_args()
    need(not os.path.exists(a.out), a.out + ' exists already')
    with open(a.boot, 'rb') as f:
        img = f.read()
    fw = None
    if a.calliope:
        with open(a.calliope, 'rb') as f:
            fw = f.read()
    new, info = swap(img, a.kernel, a.args, a.lab_key, fw)
    with open(a.out, 'wb') as f:
        f.write(new)
    print('from     %s' % sha(img))
    print('kernel   %s' % info['kernel'])
    print('cmdline  %s' % info['cmdline'])
    if info['extra'] is not None:
        print('more     %s' % info['extra'])
    if fw is not None:
        print('calliope %s  %d bytes' % (sha(fw), len(fw)))
    print('boot.img %s  %s' % (sha(new), a.out))


if __name__ == '__main__':
    main()
