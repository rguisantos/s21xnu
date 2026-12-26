#!/usr/bin/env python3
"""Put boot-args beyond the 607 bytes of the command line into an ADT that is already built (a kit's adt.bin).

  adt_bootargs.py IN OUT "arg=1 other=2"      OUT = IN with /chosen sweet-boot-args; "" takes it out again

The kernel (xnu/patches/0247) looks there only for an argument that the command line does not have. libs21ci, libs21eagl and
Mesa read kern.bootargs, the command line alone: keep their arguments there.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt

NAME, MOST = 'sweet-boot-args', 1023


def put(blob, args):
    args = ' '.join(args.split())
    raw = args.encode('ascii')
    if len(raw) > MOST:
        raise SystemExit(f'{len(raw)} bytes of boot-args, the kernel keeps {MOST}')
    root, end = adt.parse(blob)
    if adt.serialize(root) != blob[:end] or any(blob[end:]):
        raise SystemExit('this tree does not come back the same from adt.py: not touched')
    chosen = [c for c in root.children if c.name == 'chosen']
    if len(chosen) != 1:
        raise SystemExit(f'{len(chosen)} /chosen nodes, one expected')
    props = [p for p in chosen[0].props if p[0] != NAME]
    chosen[0].props = props + ([(NAME, 0, raw + b'\0')] if raw else [])
    return adt.serialize(root)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    new = put(open(sys.argv[1], 'rb').read(), sys.argv[3])
    open(sys.argv[2], 'wb').write(new)
    print(f'{sys.argv[2]}: {len(new)} bytes')
