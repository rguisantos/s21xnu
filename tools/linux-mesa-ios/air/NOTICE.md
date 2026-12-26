# AIR frontend (Metal shaders on Mesa) — third-party code

The `*.c`, `*.h` and `meson.build` files in this directory are copied unchanged from
Jesvi-iOS (HakiOS, "Darwin on redwood"), `tools/mesa/air/` at commit `1b184e5`:
the AIR frontend that reads Apple's Metal shader bitcode and produces NIR, and
`air_metal.c`, the `libredwoodair` library the Metal driver calls (`air_metal.h`).

License: MIT, Copyright (c) 2025-2026 the HakiOS authors / Darwin on redwood
contributors. The full text is in `LICENSE.jesvi-ios` (that repository's LICENSE: its
kernel part is APSL 2.0 and is not used here; this code is in its MIT part).

Ours, also MIT: `panfrost-s21.meson` (the build of `libredwoodair` against our Mesa
26.2.4 Panfrost and libs21drm, adapted from their `air-panfrost.patch`) and the
S21-only changes, each marked `S21_AIR`.

`s21_air_math.h` (S21AIR124) is a C rewrite of functions from `userland/metal/compiler/builtins.cpp` of
[AetherMetal](https://github.com/AristraHane/AetherMetal), commit `7b8ad46`: BSD-2-Clause-Patent, Copyright (c) 2026
yzddmr6 and contributors (TurnipMetal) and @hane.fly and contributors. Full text in `LICENSE.aethermetal`.

Status: build only (CI, `S21_AIR=1`); nothing here is installed on the phone yet.
