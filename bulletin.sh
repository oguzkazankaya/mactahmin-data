#!/usr/bin/env bash
# Bülten: uygulamanın tahmin motorunu (mactahmin-app deposundaki aynı kod) bu deponun verisiyle çalıştırır
# ve data/bulletin/<tarih>.json dosyalarını üretir. Site bülteni bu dosyaları okur.
set -euo pipefail
# Kotlin derleyicisi yeni Java sürümleriyle (25) çalışmıyor: sunucudaki Java 17 kullanılır
if [ -n "${JAVA_HOME_17_X64:-}" ]; then export JAVA_HOME="$JAVA_HOME_17_X64"; export PATH="$JAVA_HOME/bin:$PATH"; fi
APP_REF="${APP_REF:-ccr-746a9072-meyhgs}"
KV=2.0.21
WORK="$(mktemp -d)"
# yarım kalan çıktı kaydedilmesin
trap 'rm -rf data/bulletin.new "$WORK"' EXIT
# geliştirme dalı silinmiş / birleştirilmişse ana dal kullanılır (bülten sessizce donmasın)
git clone -q --depth 1 -b "$APP_REF" https://github.com/oguzkazankaya/mactahmin-app "$WORK/app" \
  || { rm -rf "$WORK/app"; git clone -q --depth 1 https://github.com/oguzkazankaya/mactahmin-app "$WORK/app"; }
curl -sSfL -o "$WORK/kc.zip" "https://github.com/JetBrains/kotlin/releases/download/v$KV/kotlin-compiler-$KV.zip"
unzip -q "$WORK/kc.zip" -d "$WORK"
# derleme hatası gizlenmesin: uyarılar süzülür, hata olursa çıktı gösterilip adım başarısız olur
if ! "$WORK/kotlinc/bin/kotlinc" "$WORK"/app/app/src/main/java/com/mactahmin/app/core/*.kt "$WORK/app/tools/bulletin/Export.kt" \
  -include-runtime -d "$WORK/bulletin.jar" > "$WORK/kc.log" 2>&1 || [ ! -s "$WORK/bulletin.jar" ]; then
  grep -v '^warning' "$WORK/kc.log" || true
  echo "Bulten motoru derlenemedi"; exit 1
fi
rm -rf data/bulletin.new
java -cp "$WORK/bulletin.jar" com.mactahmin.tools.ExportKt data data/bulletin.new
[ -s data/bulletin.new/index.json ] || { echo "Bulten eksik uretildi (index.json yok)"; exit 1; }
rm -rf data/bulletin && mv data/bulletin.new data/bulletin
