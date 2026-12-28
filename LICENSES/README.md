# Third-party code and data in this branch

| What | Where | From | Licence |
|---|---|---|---|
| S5K3J1 register tables (three) | `xnu/patches/0272-s21-camera-3j1-tables.sh`, which writes `bsd/dev/sweet_camera_3j1.h` | Samsung Electronics, `is-cis-3j1-setB.h` in the kernel for the SM-G998B; mirror Exy2100-LOS/android_kernel_samsung_p3s, commit 1c0a146d413e72d25404993f698e1b0160a31963 | GPL-2.0-only, `GPL-2.0.txt` |
| Flips and quarter turns of the scaler stand-in: meaning of the request bits, mapping, walk in tiles; rewritten for our formats | `xnu/patches/0273-s21-scaler-turn.patch` (`SweetMali.cpp`) | DenialOfGravity/ios-redfin, `xnu/src/iokit/Kernel/arm/SweetM2Scaler.cpp`, commit 96c45b3b67bb770dd0600f481a922e99138027d7 | APSL 2.0 (that project's kernel part), the licence of the kernel it is built into |

`tools/camera/import_3j1.py` writes that patch from Samsung's file. Only the names and the packing changed.

The rest of `sweet_camera.c` is ours, written from facts read in the same source (addresses, bits, order).

**Open point.** The kernel is Apple's, under APSL 2.0, and the Free Software Foundation considers the APSL incompatible with the GPL. Credit
and licence text do not solve that for a kernel *binary* that carries these tables. The owner agreed on 2026-12-28 to use them with
licence and credit. Before a kernel with `0272` is handed out to others, either take the tables out of it (load them from the owner's own
phone or a file) or get advice. This is a reading of the licences, not legal advice.
