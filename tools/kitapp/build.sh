#!/bin/bash
# build.sh KEYSTORE OUT.apk: builds and signs the app with Ubuntu's own packages:
#   apt install aapt apksigner dalvik-exchange libandroid-23-java zipalign default-jdk-headless
# The password of KEYSTORE is read from KITAPP_KEY_PASS. The key is never in git: whoever holds it can update an app that has root.
set -euo pipefail
key=$(realpath "$1") out=$(realpath -m "$2")
cd "$(dirname "$0")"
jar=${ANDROID_JAR:-/usr/lib/android-sdk/platforms/android-23/android.jar}
code=$(cat VERSION)
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
mkdir "$w/classes"
javac -nowarn -encoding UTF-8 -source 8 -target 8 -bootclasspath "$jar" -d "$w/classes" src/org/s21xnu/kitapp/*.java 2> "$w/log" || { cat "$w/log"; exit 1; }
aapt package -f -M AndroidManifest.xml -S res -A assets -I "$jar" --min-sdk-version 29 --target-sdk-version 33 \
	--version-code "$code" --version-name "$code" -F "$w/app.apk"
dalvik-exchange --dex --min-sdk-version=26 --output="$w/classes.dex" "$w/classes"
(cd "$w" && aapt add app.apk classes.dex > /dev/null)
zipalign -f 4 "$w/app.apk" "$w/aligned.apk"
apksigner sign --ks "$key" --ks-pass env:KITAPP_KEY_PASS --min-sdk-version 29 --out "$out" "$w/aligned.apk"
apksigner verify --min-sdk-version 29 --print-certs "$out"
