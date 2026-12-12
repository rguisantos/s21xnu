#!/bin/bash
# s21-store-stage-local.sh — instala o módulo store/ no S21 (s21xnu) RODANDO LOCALMENTE no Termux com root.
# Uso: S21_STORE_ASSETS=... S21_HWID_FILE=... ./s21-store-stage-local.sh <artifact_dir>
# Requer: root via KernelSU/Magisk, binários no artifact_dir
set -euo pipefail

ART="${1:?uso: s21-store-stage-local.sh <artifact_dir>}"
ASSETS="${S21_STORE_ASSETS:-$HOME/s21-build/work/sapd/out/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2}"
HWID="${S21_HWID_FILE:-$HOME/s21-build/assets/hwid.hex}"

# su wrapper - usa caminhos absolutos pois su pode não ter PATH do Termux
SU="/data/data/com.termux/files/usr/bin/su"
if [ ! -x "$SU" ]; then
    SU="su"
fi

run_root() {
    "$SU" -c "$*"
}

copy_root() {
    local src=$1 dst=$2 mode=$3
    local tmp="${dst}.st-new"
    run_root "cat > '$tmp' && chmod $mode '$tmp' && mv '$tmp' '$dst'" < "$src"
}

echo "=== 1. Diretórios ==="
run_root 'mkdir -p /var/local/sapd/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2 /var/local/scratch/sapd && chmod 755 /var/local/sapd /var/local/scratch/sapd'

echo "=== 2. sapd-ios.real + sapd-ios + libmescal ==="
copy_root "$ART/sapd-ios"        /var/local/sapd/sapd-ios.real 755
copy_root "$ART/sapd-wrap"       /var/local/sapd/sapd-ios      755
copy_root "$ART/libmescal.dylib" /var/local/sapd/libmescal.dylib 755

echo "=== 3. Assets macOS (fora do git) ==="
for f in CommerceCore CommerceKit CoreFP CoreFP.icxs; do
    if [ -r "$ASSETS/$f" ]; then
        copy_root "$ASSETS/$f" "/var/local/sapd/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2/$f" 644
    else
        echo "  AVISO: $ASSETS/$f ausente" >&2
    fi
done

echo "=== 4. hwid.hex ==="
if [ -r "$HWID" ]; then
    copy_root "$HWID" /var/local/sapd/hwid.hex 644
else
    echo "  AVISO: $HWID ausente — login Apple ID vai falhar" >&2
fi

echo "=== 5. Wrappers accountsd/appstored ==="
run_root 'for b in /System/Library/Frameworks/Accounts.framework/accountsd /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored; do
    [ -f "$b.real" ] || mv "$b" "$b.real"
done'
copy_root "$ART/accountsd-wrap-mescal" /System/Library/Frameworks/Accounts.framework/accountsd 755
copy_root "$ART/appstored-wrap-mescal" /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored 755

echo "=== 6. Flag SweetKeyStore (desliga hooks de Keychain do libmescal) ==="
run_root 'touch /var/local/scratch/sapd/no_kc_downgrade'

echo "=== 7. LaunchDaemon (registrar no launchd.plist) ==="
# Copia plist para local acessível pelo python root
run_root "mkdir -p /var/local/sapd/boot"
run_root "cat > /var/local/sapd/boot/org.s21xnu.sapd.plist" < "$ART/boot/org.s21xnu.sapd.plist"

# Registra no launchd.plist usando python (precisa de python3 no sistema ou no Termux)
# Usa python3 do Termux via su
PY="${PYTHON:-/data/data/com.termux/files/usr/bin/python3}"
if [ ! -x "$PY" ]; then
    PY="python3"
fi

run_root "$PY -c '
import plistlib, sys
PLIST_ID=\"org.s21xnu.sapd\"
LAUNCHD=\"/System/Library/xpc/launchd.plist\"
ENTRY=\"/var/local/sapd/boot/org.s21xnu.sapd.plist\"
data=plistlib.load(open(LAUNCHD,\"rb\"))
pl=plistlib.load(open(ENTRY,\"rb\"))
lbl=pl.get(\"Label\",PLIST_ID)
kind=\"dict\" if isinstance(data,dict) else (\"list\" if isinstance(data,list) else \"?\")
print(f\"launchd.plist format: {kind}\", file=sys.stderr)
if kind==\"dict\":
    if lbl in data:
        print(f\"{lbl} present\", file=sys.stderr)
        sys.exit(0)
    data[lbl]=pl
elif kind==\"list\":
    if any(isinstance(e,dict) and e.get(\"Label\")==lbl for e in data):
        print(f\"{lbl} present\", file=sys.stderr)
        sys.exit(0)
    data.append(pl)
else:
    sys.exit(f\"unsupported type: {type(data).__name__}\")
plistlib.dump(data, open(LAUNCHD,\"wb\"))
print(f\"registered {lbl}\", file=sys.stderr)
'
"

echo "=== 8. Restart + verificação E2E ==="
run_root 'pkill -f sapd-ios 2>/dev/null || true; sleep 0.5
     rm -f /var/local/scratch/sapd.out.log /var/local/scratch/sapd.err.log
     SAPD_HOME=/var/local/sapd/sapd-home /var/local/sapd/sapd-ios serve \
         >/var/local/scratch/sapd.out.log 2>&1 </dev/null &'
sleep 3

# curl direto no localhost do device (sem adb forward)
sleep 1
echo "healthz: $(curl -fsS http://127.0.0.1:8099/healthz)"
SIGLEN=$(printf 'hello-s21-mescal!' | curl -fsS -X POST --data-binary @- http://127.0.0.1:8099/sign | wc -c)
echo "SIGN LENGTH: $SIGLEN bytes"; test "$SIGLEN" -ge 400
echo "=== STAGE OK ==="