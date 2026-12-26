#!/usr/bin/env python3
"""Kit 124 host tests: the /product/haptics node, and the patchram walk of patch 0246 on made-up files."""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.argv = ['mkadt.py', 'x', '--board=p3s']
import adt
import adt_bootargs
import adt_haptics
import mkadt

# a stand-in for Apple's tree: only /product with one property and one placeholder
fake = mkadt.node('device-tree', [], [mkadt.node('product', [('artwork-display-gamut', b'sRGB\0')])])
with tempfile.NamedTemporaryFile(delete=False) as f:
    f.write(adt.serialize(fake))
mkadt.d22ap_product.__defaults__ = (f.name,)
seed = b'\0' * 64


def find(n, name):
    return [c for c in n.children if c.name == name]


try:
    plain = adt.serialize(mkadt.build(seed=seed, highmem=True))
    with_node = adt.serialize(mkadt.build(seed=seed, highmem=True, haptics=True))
finally:
    os.unlink(f.name)
assert not find(find(adt.parse(plain)[0], 'product')[0], 'haptics')
for blob in (with_node, adt_haptics.add(plain)):
    root, end = adt.parse(blob)
    assert end == len(blob)
    h, = find(find(root, 'product')[0], 'haptics')
    assert h.prop('closed-loop') == struct.pack('<I', 1) == h.prop('supports-3rd-party-haptics')
    p = [v for v in adt_haptics.phandles(root) if v]
    assert len(p) == len(set(p)), 'phandles repeat'
try:
    adt_haptics.add(with_node)
    raise AssertionError('added twice')
except SystemExit:
    pass

# boot-args in the tree: put, replaced, taken out again
two = adt_bootargs.put(adt_bootargs.put(plain, 'old=1'), ' bt_stream=1   s21x=2 ')
chosen, = find(adt.parse(two)[0], 'chosen')
assert chosen.prop('sweet-boot-args') == b'bt_stream=1 s21x=2\0'
assert adt_bootargs.put(two, '') == plain

# patch 0246 says which bytes are left out
text = open(os.path.join(HERE, '../xnu/patches/0246-s21-p3s-bt-extra-record-haptics-mg.patch')).read()
line = next(l for l in text.splitlines() if l.startswith('+\t0x4c, 0xfc, 0x08'))
pre = bytes(int(x, 16) for x in line[1:].replace(' ', '').strip().strip(',').split(','))
assert len(pre) == 11 and pre[2] == len(pre) - 3 and pre[:2] == b'\x4c\xfc', pre.hex()
assert pre.hex() == '4cfc08e8232c0099920200'
print('kit 124: ok')
