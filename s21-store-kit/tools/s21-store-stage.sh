#!/bin/bash
# s21-store-stage.sh — instala o módulo store/ no S21 (s21xnu).
# Uso: TRANSPORT=adb ./s21-store-stage.sh <artifact_dir>
set -euo pipefail
ART="${1:?uso: s21-store-stage.sh <artifact_dir>}"
TRANSPORT="${TRANSPORT:-adb}"
ASSETS="${S21_STORE_ASSETS:-$HOME/s21-build/work/sapd/out/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2}"
HWID="${S21_HWID_FILE:-$HOME/s21-build/assets/hwid.hex}"

sh_() {
    if [ "$TRANSPORT" = "adb" ]; then adb shell "$@";
    else ssh -o StrictHostKeyChecking=no "root@${S21_HOST:?set S21_HOST}" "$@"; fi
}
put_file() {
    local src=$1 dst=$2 mode=$3
    if [ "$TRANSPORT" = "adb" ]; then
        adb push "$src" /data/local/tmp/st-new >/dev/null
        sh_ "cat /data/local/tmp/st-new > '$dst.st-new' && chmod $mode '$dst.st-new' && mv '$dst.st-new' '$dst' && rm -f /data/local/tmp/st-new"
    else
        cat "$src" | ssh -o StrictHostKeyChecking=no "root@$S21_HOST" \
            "cat > '$dst.st-new' && chmod $mode '$dst.st-new' && mv '$dst.st-new' '$dst'"
    fi
}

echo "=== 1. Diretórios ==="
sh_ 'mkdir -p /var/local/sapd/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2 /var/local/scratch/sapd && chmod 755 /var/local/sapd /var/local/scratch/sapd'

echo "=== 2. sapd-ios.real + sapd-ios + libmescal ==="
put_file "$ART/sapd-ios"        /var/local/sapd/sapd-ios.real 755
put_file "$ART/sapd-wrap"       /var/local/sapd/sapd-ios      755
put_file "$ART/libmescal.dylib" /var/local/sapd/libmescal.dylib 755

echo "=== 3. Assets macOS (fora do git) ==="
for f in CommerceCore CommerceKit CoreFP CoreFP.icxs; do
    if [ -r "$ASSETS/$f" ]; then put_file "$ASSETS/$f" "/var/local/sapd/sapd-home/Library/Caches/ipatool/sap/apple-assets-v2/$f" 644
    else echo "  AVISO: $ASSETS/$f ausente" >&2; fi
done

echo "=== 4. hwid.hex ==="
if [ -r "$HWID" ]; then put_file "$HWID" /var/local/sapd/hwid.hex 644
else echo "  AVISO: $HWID ausente — login Apple ID vai falhar" >&2; fi

echo "=== 5. Wrappers accountsd/appstored ==="
sh_ 'for b in /System/Library/Frameworks/Accounts.framework/accountsd /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored; do
    [ -f "$b.real" ] || mv "$b" "$b.real"
done'
put_file "$ART/accountsd-wrap-mescal" /System/Library/Frameworks/Accounts.framework/accountsd 755
put_file "$ART/appstored-wrap-mescal" /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstored 755

echo "=== 6. Flag SweetKeyStore (desliga hooks de Keychain do libmescal) ==="
sh_ 'touch /var/local/scratch/sapd/no_kc_downgrade'

echo "=== 7. LaunchDaemon (delegado ao s21-store-stage.py offline) ==="
echo "  Execute: python3 tools/s21-store-stage.py <rootfs_montado> <artifact_dir>"

echo "=== 8. Restart + verificação E2E ==="
sh_ 'pkill -f sapd-ios 2>/dev/null || true; sleep 0.5
     rm -f /var/local/scratch/sapd.out.log /var/local/scratch/sapd.err.log
     SAPD_HOME=/var/local/sapd/sapd-home /var/local/sapd/sapd-ios serve \
         >/var/local/scratch/sapd.out.log 2>&1 </dev/null &'
sleep 3
if [ "$TRANSPORT" = "adb" ]; then adb forward tcp:18099 tcp:8099 >/dev/null
else ssh -f -N -L 18099:127.0.0.1:8099 "root@$S21_HOST"; fi
trap 'if [ "$TRANSPORT" = "adb" ]; then adb forward --remove tcp:18099; else pkill -f 18099:127.0.0.1:8099; fi' EXIT
sleep 1
echo "healthz: $(curl -fsS http://127.0.0.1:18099/healthz)"
SIGLEN=$(printf 'hello-s21-mescal!' | curl -fsS -X POST --data-binary @- http://127.0.0.1:18099/sign | wc -c)
echo "SIGN LENGTH: $SIGLEN bytes"; test "$SIGLEN" -ge 400
echo "=== STAGE OK ==="
