#!/usr/bin/env bash
# Host tools for build-ios-mesa.sh on an Intel Mac runner, where Homebrew has no LLVM bottle any more.
# LLVM, clang, the SPIR-V translator and bison come from conda-forge, at the versions Homebrew gives the
# Apple silicon runners. Only what the build needs is put on the path, so that the iOS cross build cannot
# find a macOS library of the conda environment. Results are exported through GITHUB_PATH / GITHUB_ENV.
set -euo pipefail
[[ "$(uname -s)-$(uname -m)" == Darwin-x86_64 ]] || { echo "Intel Mac only" >&2; exit 1; }

MM_PKG=micromamba-2.10.0-0.tar.bz2
MM_SHA256=17b20c4271d65c030a5c86788f5ca86eb575187209f626edabdb8c6a875c6838
T=${RUNNER_TEMP:?}/s21-host-tools
mkdir -p "$T/mm" "$T/bin" "$T/pkgconfig" "$T/spirv/include"
curl -fsSL --retry 3 -o "$T/$MM_PKG" "https://conda.anaconda.org/conda-forge/osx-64/$MM_PKG"
echo "$MM_SHA256  $T/$MM_PKG" | shasum -a 256 -c -
tar xjf "$T/$MM_PKG" -C "$T/mm"

E=$T/env
MAMBA_ROOT_PREFIX=$T/root "$T/mm/bin/micromamba" create -y -q -p "$E" --override-channels -c conda-forge --platform osx-64 \
   llvmdev=23.1.7 clangdev=23.1.7 libllvmspirv=23.1.4 spirv-tools=2026.4 bison=3.8.2 m4

for t in llvm-config bison; do
   printf '#!/bin/sh\nM4="%s/bin/m4" exec "%s/bin/%s" "$@"\n' "$E" "$E" "$t" > "$T/bin/$t"
   chmod +x "$T/bin/$t"
done
cp "$E/lib/pkgconfig/LLVMSPIRVLib.pc" "$E"/lib/pkgconfig/SPIRV-Tools*.pc "$T/pkgconfig/"
ln -sfn "$E/include/spirv-tools" "$T/spirv/include/spirv-tools"
command -v pkg-config >/dev/null || HOMEBREW_NO_AUTO_UPDATE=1 brew install pkgconf
python3 -m pip install --break-system-packages --user meson ninja mako packaging pyyaml

"$T/bin/llvm-config" --version
"$T/bin/bison" --version | head -1
# a real run: bison starts even when it cannot find its m4
printf '%%%%\ns: ;\n%%%%\n' > "$T/t.y" && "$T/bin/bison" -o "$T/t.c" "$T/t.y"
echo "$T/bin" >> "$GITHUB_PATH"
python3 -c 'import site; print(site.USER_BASE + "/bin")' >> "$GITHUB_PATH"
{
   echo "PKG_CONFIG_PATH=$T/pkgconfig"
   echo "SPIRV_TOOLS_PREFIX=$T/spirv"
   echo "NATIVE_RPATH=$E/lib"
} >> "$GITHUB_ENV"
