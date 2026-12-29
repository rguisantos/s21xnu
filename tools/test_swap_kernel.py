#!/usr/bin/env python3
"""tools/swap_kernel.py on a made-up kit image: what must stay stays, the new kernel is in, bad input is refused.

  test_swap_kernel.py [KERNEL]      KERNEL = a real kernel.development.sweet to put in as well
"""
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import adt
import mkadt
import mkpayload
import swap_kernel as sk

BASE = 0xfffffe0007004000
PHYS, MEM = 0x8c0000000, 0x80000000


def macho(fill, sizes, note=b''):
    """an arm64 Mach-O with __TEXT and more segments, no fixups"""
    n = len(sizes)
    cmds = 72 * n + 16 + 272
    body, segs, va = b'', b'', BASE
    for i, size in enumerate(sizes):
        off = len(body)
        segs += struct.pack('<II16s4Q4I', 0x19, 72, b'__TEXT' if i == 0 else b'__SEG%d' % i, va, size, off, size, 5, 5, 0, 0)
        body += bytes([fill + i]) * size
        va += size
    state = [0] * 34
    state[32] = BASE + 0x1000
    thread = struct.pack('<4I', 5, 16 + 272, 6, 68) + struct.pack('<34Q', *state)
    head = struct.pack('<8I', 0xfeedfacf, 0x100000c, 0, 2, n + 1, cmds, 0, 0) + segs + thread + note
    return head + body[len(head):]


def footer(body, pem, total=4 << 20):
    """an AVB footer with a vbmeta shaped like the stock BOOT image's, signed by sk.sign()"""
    salt, digest = b'S' * 32, bytes(32)
    desc = struct.pack('>QQQ32s4I60x', 2, 180, len(body), b'sha256', 4, 32, 32, 0) + b'boot' + salt + digest
    desc += bytes(-len(desc) % 8)
    desc = desc[:8] + struct.pack('>Q', len(desc) - 16) + desc[16:]
    aux = desc + bytes(1032)
    aux += bytes(-len(aux) % 64)
    meta = struct.pack('>4s2I2QI', b'AVB0', 1, 0, 576, len(aux), 2)
    meta += struct.pack('>6Q', 0, 32, 32, 512, len(desc), 1032) + bytes(16) + struct.pack('>2Q', 0, len(desc))
    meta = meta.ljust(256, b'\0') + bytes(576) + aux
    img = bytearray(body.ljust(total, b'\0'))
    img[len(body):len(body) + len(meta)] = meta
    img[-64:] = struct.pack('>4s2I3Q', b'AVBf', 1, 0, len(body), len(body), len(meta)).ljust(64, b'\0')
    return sk.sign(body, bytes(img), pem)


def refused(why, *a, **k):
    try:
        sk.swap(*a, **k)
    except SystemExit as e:
        assert why in str(e), (why, str(e))
        return
    raise AssertionError('not refused: ' + why)


with tempfile.TemporaryDirectory() as d:
    def w(name, data):
        p = os.path.join(d, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    pem = os.path.join(d, 'key.pem')
    subprocess.run(['openssl', 'genrsa', '-out', pem, '4096'], check=True, capture_output=True)
    tree = adt.serialize(mkadt.node('device-tree', [], [mkadt.node('chosen', [
        ('dram-base', struct.pack('<Q', PHYS)), ('dram-size', struct.pack('<Q', MEM))])]))
    line = 'rd=ufsroot0 s21drop=1234 ' + 'x' * 580
    old_k = w('old', macho(0x10, [0x8000, 0x4000, 0x4000]))
    new_k = w('new', macho(0x40, [0xc000, 0x4000, 0x8000], b'sweet-boot-args'))
    shim = (b'\0' * 56 + b'ARM\x64').ljust(5000, b'S')

    def boot(payload, pad=b'\0' * 5, total=4 << 20):
        rd = pad + payload
        head = b'ANDROID!' + struct.pack('<4I', len(shim), len(rd), 0x12345, 1580) + bytes(16) + struct.pack('<I', 3)
        body = (head + b'stock line').ljust(4096, b'\0') + shim.ljust(8192, b'\0')
        return footer(body + rd + bytes(-len(rd) % 4096), pem, total)

    old_payload = mkpayload.build(old_k, w('adt', tree), line)[0]
    img = boot(old_payload)
    assert sk.avb_ok(img)

    out, info = sk.swap(img, new_k)
    assert len(out) == len(img) and sk.avb_ok(out) and info['cmdline'] == line
    # the same bytes as a kit built from nothing with the new kernel
    assert sk.split(out)[3] == mkpayload.build(new_k, os.path.join(d, 'adt'), line)[0]
    assert sk.swap(img, new_k, pem=pem)[0] == boot(sk.split(out)[3])
    # and back again: the old image, byte for byte
    assert sk.swap(out, old_k, pem=pem)[0] == img

    out, info = sk.swap(img, new_k, 's21als=1')
    assert sk.read_payload(sk.split(out)[3])['cmdline'] == line and info['extra'] == 's21als=1'
    chosen, = adt.parse(sk.read_payload(sk.split(out)[3])['adt'])[0].children
    assert chosen.prop('sweet-boot-args') == b's21als=1\0'
    assert sk.swap(out, new_k, 's21als=2 s21off=0')[1]['extra'] == 's21als=2 s21off=0'
    assert sk.swap(sk.swap(out, new_k, 's21als=', pem)[0], new_k, pem=pem)[0] == sk.swap(img, new_k, pem=pem)[0]

    # the speaker's firmware (0260), and a second time over the first
    snd_k = w('snd', macho(0x40, [0xc000, 0x4000, 0x8000], b'sweet-boot-args s21-calliope'))
    fw = bytes(range(256)) * 0x148
    out = sk.swap(img, snd_k, 's21snd=2', pem, fw)[0]
    assert sk.swap(out, snd_k, 's21snd=2', pem, fw)[0] == out
    chosen, = adt.parse(sk.read_payload(sk.split(out)[3])['adt'])[0].children
    assert chosen.prop('s21-calliope') == fw and chosen.prop('sweet-boot-args') == b's21snd=2\0'
    refused('0260', img, new_k, calliope=fw)
    refused('calliope_sram.bin', img, snd_k, calliope=fw[:-2])

    refused('command line', img, new_k, 's21drop=9')
    refused('0247', img, old_k, 's21als=1')
    refused('damaged', img[:9000] + b'!' + img[9001:], new_k)
    refused('no AVB footer', img[:-64] + bytes(64), new_k)
    refused('Android boot image', boot(b'\x02\x21\x4c\x18' * 4000), new_k)
    disk_tree = adt.serialize(mkadt.node('device-tree', [], [mkadt.node('chosen', [
        ('dram-base', struct.pack('<Q', PHYS)), ('dram-size', struct.pack('<Q', MEM))], [mkadt.node('memory-map', [])])]))
    refused('RAM disk', boot(mkpayload.build(old_k, w('adt3', disk_tree), line, w('rd', b'r' * 99))[0]), new_k)
    refused('Mach-O', img, w('zip', b'PK\3\4' * 100))
    refused('fit the partition', img, w('big', macho(1, [0x400000, 0x4000, 0x4000])))

    if len(sys.argv) > 1:
        real = sys.argv[1]
        # a 64 MiB kit made with it, then swapped for itself, with and without more arguments
        old = mkpayload.build(real, os.path.join(d, 'adt'), line)[0]
        kit = boot(old, total=64 << 20)
        assert sk.swap(kit, real, pem=pem)[0] == kit
        out, info = sk.swap(kit, real, 's21als=1')
        got = sk.read_payload(sk.split(out)[3])
        kernel = mkpayload.parse_macho(open(real, 'rb').read())
        assert got['entry'] == kernel['entry'] and got['cmdline'] == line and info['extra'] == 's21als=1'
        print('with %s: %d segments, payload %d bytes' % (os.path.basename(real), info['segments'], len(old)))
print('swap_kernel: ok')
