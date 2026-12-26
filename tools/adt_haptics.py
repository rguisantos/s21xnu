#!/usr/bin/env python3
"""Add /product/haptics to an ADT that is already built (a kit's adt.bin).

  adt_haptics.py IN OUT      OUT = IN with the node that mkadt.py --haptics makes; everything else byte for byte the same

The kits reuse one adt.bin (it carries Apple's /product, kept out of git), so the node has to go into that file.
Use it only with a root that has SweetAudio.driver: iOS then plays its haptics on the plug-in's Actuator.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt


def phandles(n):
    v = n.prop('AAPL,phandle')
    yield struct.unpack('<I', v)[0] if v and len(v) == 4 else 0
    for c in n.children:
        yield from phandles(c)


def add(blob):
    root, end = adt.parse(blob)
    if adt.serialize(root) != blob[:end]:
        raise SystemExit('this tree does not come back the same from adt.py: not touched')
    if any(blob[end:]):
        raise SystemExit('there is data after the tree: not touched')
    product = [c for c in root.children if c.name == 'product']
    if len(product) != 1:
        raise SystemExit(f'{len(product)} /product nodes, one expected')
    if any(c.name == 'haptics' for c in product[0].children):
        raise SystemExit('/product/haptics is there already')
    n = adt.Node()
    n.props = [('name', 0, b'haptics\0'), ('AAPL,phandle', 0, struct.pack('<I', max(phandles(root)) + 1)),
               ('closed-loop', 0, struct.pack('<I', 1)), ('supports-3rd-party-haptics', 0, struct.pack('<I', 1))]
    product[0].children.append(n)
    return adt.serialize(root)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    old = open(sys.argv[1], 'rb').read()
    new = add(old)
    open(sys.argv[2], 'wb').write(new)
    print(f'{sys.argv[2]}: {len(old)} -> {len(new)} bytes, /product/haptics added')
