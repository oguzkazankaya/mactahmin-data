#!/usr/bin/env bash
# Bülten: uygulamanın tahmin motorunu (mactahmin-app deposundaki aynı kod) bu deponun verisiyle çalıştırır
# ve data/bulletin/<tarih>.json dosyalarını üretir. Site bülteni bu dosyaları okur.
set -euo pipefail
# Kotlin derleyicisi yeni Java sürümleriyle (25) çalışmıyor: sunucudaki Java 17 kullanılır
if [ -n "${JAVA_HOME_17_X64:-}" ]; then export JAVA_HOME="$JAVA_HOME_17_X64"; export PATH="$JAVA_HOME/bin:$PATH"; fi
APP_REF="${APP_REF:-ccr-746a9072-meyhgs}"
KV=2.0.21
WORK="$(mktemp -d)"
git clone -q --depth 1 -b "$APP_REF" https://github.com/oguzkazankaya/mactahmin-app "$WORK/app"
curl -sSfL -o "$WORK/kc.zip" "https://github.com/JetBrains/kotlin/releases/download/v$KV/kotlin-compiler-$KV.zip"
unzip -q "$WORK/kc.zip" -d "$WORK"
"$WORK/kotlinc/bin/kotlinc" "$WORK"/app/app/src/main/java/com/mactahmin/app/core/*.kt "$WORK/app/tools/bulletin/Export.kt" \
  -include-runtime -d "$WORK/bulletin.jar" 2>&1 | grep -v '^warning' || true
rm -rf data/bulletin.new
java -cp "$WORK/bulletin.jar" com.mactahmin.tools.ExportKt data data/bulletin.new
rm -rf data/bulletin && mv data/bulletin.new data/bulletin
