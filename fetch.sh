#!/usr/bin/env bash
# football-data.co.uk CSV dosyalarini data/ klasorune indirir.
# Guncel sezon ve fikstur her calismada yenilenir; gecmis sezonlar yalnizca yoksa indirilir.
set -u
BASE="https://www.football-data.co.uk"
UA="Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LEAGUES="T1 E0 SP1 D1 I1 F1 E1 SP2 D2 I2 F2"
SEASONS=4

year=$(date -u +%Y); month=$(date -u +%-m)
if [ "$month" -ge 7 ]; then start=$year; else start=$((year - 1)); fi

OK=0
fetch() { # url hedef
  local tmp; tmp=$(mktemp)
  if curl -fsSL -A "$UA" --retry 3 --max-time 60 "$1" -o "$tmp" && [ -s "$tmp" ] && head -1 "$tmp" | grep -q "Div"; then
    mkdir -p "$(dirname "$2")"; mv "$tmp" "$2"; echo "OK   $2"; OK=$((OK + 1))
  else
    rm -f "$tmp"; echo "YOK  $1"
  fi
}

for i in $(seq 0 $((SEASONS - 1))); do
  y=$((start - i))
  code=$(printf "%02d%02d" $((y % 100)) $(((y + 1) % 100)))
  for l in $LEAGUES; do
    out="data/$code/$l.csv"
    if [ "$i" -eq 0 ] || [ ! -f "$out" ]; then fetch "$BASE/mmz4281/$code/$l.csv" "$out"; fi
  done
done
fetch "$BASE/fixtures.csv" "data/fixtures.csv"
# hiçbir dosya indirilemediyse "güncellendi" zamanı ilerletilmez (uygulama eski veriyi yeni sanmasın)
if [ "$OK" -gt 0 ]; then date -u +%Y-%m-%dT%H:%M:%SZ > data/updated.txt; else echo "Hicbir dosya indirilemedi; updated.txt degismedi"; fi
