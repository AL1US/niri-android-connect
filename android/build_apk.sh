#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
BT="$SDK/build-tools/34.0.0"
PLATFORM="$SDK/platforms/android-34/android.jar"

BUILD="$DIR/build"
rm -rf "$BUILD"
mkdir -p "$BUILD/gen" "$BUILD/obj" "$BUILD/res_compiled" "$BUILD/dex"

# 1. Compile & link resources
"$BT/aapt2" compile --dir "$DIR/res" -o "$BUILD/res_compiled/res.zip"
"$BT/aapt2" link \
  -I "$PLATFORM" \
  --manifest "$DIR/AndroidManifest.xml" \
  -o "$BUILD/unaligned.apk" \
  --java "$BUILD/gen" \
  "$BUILD/res_compiled/res.zip"

# 2. Compile Java sources
javac --release 8 \
  -classpath "$PLATFORM" \
  -d "$BUILD/obj" \
  $(find "$DIR/src" -name "*.java") \
  "$BUILD/gen/dev/niri/connect/R.java"

# 3. Convert to DEX
"$SDK/cmdline-tools/latest/bin/d8" --lib "$PLATFORM" --output "$BUILD/dex" $(find "$BUILD/obj" -name "*.class")

# 4. Package DEX into APK
(cd "$BUILD/dex" && zip -q "$BUILD/unaligned.apk" classes.dex)

# 5. Align & sign
"$BT/zipalign" -f 4 "$BUILD/unaligned.apk" "$BUILD/aligned.apk"

KEYSTORE="$HOME/.android/debug.keystore"
if [[ ! -f "$KEYSTORE" ]]; then
  keytool -genkeypair -v -keystore "$KEYSTORE" -storepass android \
    -alias androiddebugkey -keypass android -keyalg RSA -keysize 2048 \
    -validity 10000 -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi

OUT_APK="$DIR/../static/niri-connect.apk"
"$BT/apksigner" sign \
  --ks "$KEYSTORE" \
  --ks-pass pass:android \
  --key-pass pass:android \
  --out "$OUT_APK" \
  "$BUILD/aligned.apk"

echo "Built APK: $OUT_APK"
