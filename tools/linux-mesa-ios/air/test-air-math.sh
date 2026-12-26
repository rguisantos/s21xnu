#!/bin/bash
# SPDX-License-Identifier: MIT
# Runs test_s21_air_math.c on this machine. MESA: Mesa 26.2.4's source tree;
# BUILD: a meson build of it for this machine with libnir made, for example
#   meson setup BUILD MESA -Dgallium-drivers=softpipe -Dvulkan-drivers= -Dplatforms= -Dglx=disabled \
#     -Degl=disabled -Dgles1=disabled -Dgles2=disabled -Dgbm=disabled -Dllvm=disabled -Dtools=nir
#   ninja -C BUILD src/compiler/nir/libnir.a src/compiler/libcompiler.a src/util/libmesa_util.a \
#     src/util/blake3/libblake3.a
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
MESA=${MESA:?} BUILD=${BUILD:?} OUT=${OUT:-$(mktemp -d)}
libs=$(find "$BUILD/src" -name 'lib*.a' | sort)
# the defines Mesa itself was compiled with: the structures of nir.h depend on them
defs=$(python3 - "$BUILD/compile_commands.json" <<'PY'
import json, shlex, sys
for c in json.load(open(sys.argv[1])):
    if c["file"].endswith("nir/nir.c"):
        print("\n".join(a for a in shlex.split(c["command"]) if a.startswith("-D") and '"' not in a))
        break
PY
)
${CC:-cc} -std=gnu11 $defs -Wall -Wno-unused-function -g -I"$HERE" -I"$MESA/include" -I"$MESA/src" \
   -I"$MESA/src/compiler" -I"$MESA/src/compiler/nir" -I"$BUILD/src" -I"$BUILD/src/compiler" -I"$BUILD/src/compiler/nir" \
   "$HERE/test_s21_air_math.c" -o "$OUT/test_s21_air_math" -Wl,--start-group $libs -Wl,--end-group -lm -lpthread -ldl -lz
"$OUT/test_s21_air_math"
