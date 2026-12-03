#!/usr/bin/env python3
"""
Lig fikstürü: 6 ligin bütün sezon maç takvimini ESPN'den alır (football-data yalnızca birkaç gün
sonrasını yayınladığı için). Her çalışmada bugünden sezon sonuna kadarki maç günleri yenilenir
(ertelenen ve saati değişen maçlar dahil).

Çıktı: data/schedule/<sezon>/<KOD>.csv   Date,Time,HomeTeam,AwayTeam,Status,TimeValid   (tarih / saat İngiltere saati,
TimeValid=0: saat / tarih henüz kesinleşmedi,
takım adları ESPN adlarıdır; uygulama bunları lig verisindeki adlara eşler)
Yalnızca standart kütüphane kullanır.
"""
import csv
import json
import os
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
SLUGS = {"T1": "tur.1", "E0": "eng.1", "SP1": "esp.1", "D1": "ger.1", "I1": "ita.1", "F1": "fra.1",
         "E1": "eng.2", "SP2": "esp.2", "D2": "ger.2", "I2": "ita.2", "F2": "fra.2"}
FIELDS = ["Date", "Time", "HomeTeam", "AwayTeam", "Status", "TimeValid"]


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            print(f"  hata ({i + 1}/{tries}) {url}: {e}")
            time.sleep(2 + 3 * i)
    return None


NEAR_DAYS = 14  # her çalışmada taranan yakın gelecek; daha ötesi günde bir


def full_scan():
    """Günün ilk çalışması (00:17 UTC) uzak günleri de tarar; TAM_TARAMA=1 ile her zaman."""
    return os.environ.get("TAM_TARAMA") == "1" or datetime.now(timezone.utc).hour < 3


def scoreboard(slug, d):
    return get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d:%Y%m%d}")


def calendar_days(js):
    """Skor tablosundaki lig takvimi: maç günleri listesi (yoksa boş)."""
    out = set()
    for lg in (js or {}).get("leagues", []):
        for c in lg.get("calendar", []) or []:
            if isinstance(c, str):
                try:
                    out.add(datetime.strptime(c[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc).date())
                except ValueError:
                    pass
    return out


def main():
    today = datetime.now(timezone.utc).date()
    y = today.year if today.month >= 7 else today.year - 1
    code = f"{y % 100:02d}{(y + 1) % 100:02d}"
    season_end = date(y + 1, 6, 30)
    for div, slug in SLUGS.items():
        first = scoreboard(slug, today)
        if first is None:
            # ESPN'e ulaşılamadı: sezon sonuna kadar gün gün denemek yerine eski dosya korunur
            print(f"{div}: ESPN yanıt vermedi, eski dosya korunuyor")
            continue
        days = sorted(d for d in calendar_days(first) if today - timedelta(days=1) <= d <= season_end)
        mode = "takvim"
        if not days:
            # takvim yoksa sezon sonuna kadar her gün taranır
            days = [today + timedelta(days=i) for i in range((season_end - today).days + 1)]
            mode = "gün gün"
        rows = {}
        failed = set()
        # uzak günler (14 günden sonrası) günde bir kez taranır; diğer çalışmalarda o günlerin maçları
        # eski dosyadan aynen korunur (alınamayan gün gibi)
        skip_after = None
        if not full_scan():
            skip_after = today + timedelta(days=NEAR_DAYS)
            days = [d for d in days if d <= skip_after]
        for d in days:
            js = first if d == today else scoreboard(slug, d)
            time.sleep(0.12)
            if js is None:
                failed.add(d)
                continue
            for ev in (js or {}).get("events", []):
                comp = ev["competitions"][0]
                t = {c["homeAway"]: c for c in comp["competitors"]}
                if "home" not in t or "away" not in t:
                    continue
                utc = datetime.strptime(ev["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
                loc = utc.astimezone(LONDON)
                st = ev.get("status", {}).get("type", {})
                rows[ev["id"]] = {
                    "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"),
                    "HomeTeam": t["home"]["team"]["displayName"], "AwayTeam": t["away"]["team"]["displayName"],
                    "Status": "postponed" if "POSTPONED" in st.get("name", "") else st.get("state", "pre"),
                    # saat henüz belli değilse ESPN timeValid=false verir (tarih geçici olabilir)
                    "TimeValid": 1 if comp.get("timeValid", True) else 0,
                }
        if not rows:
            print(f"{div}: fikstür alınamadı, eski dosya korunuyor")
            continue
        path = f"{ROOT}/schedule/{code}/{div}.csv"
        # alınamayan günlerin maçları eski dosyadan korunur (kısmi ESPN hatası fikstürü silmesin)
        kept = []
        # başka bir güne taşınıp yeni yerinde görülen maç eski gününden tekrar eklenmesin
        pairs = {(r["HomeTeam"], r["AwayTeam"]) for r in rows.values()}
        if (failed or skip_after) and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    try:
                        rd = datetime.strptime(r["Date"], "%d/%m/%Y").date()
                        far_kept = skip_after is not None and rd > skip_after
                        if (rd in failed or far_kept) and (r["HomeTeam"], r["AwayTeam"]) not in pairs:
                            kept.append({k: r.get(k, "") for k in FIELDS})
                    except (KeyError, ValueError):
                        pass
            print(f"{div}: {len(failed)} gün alınamadı" + (f", {NEAR_DAYS} günden uzak tarihler bu çalışmada taranmadı" if skip_after else "") +
                  f"; {len(kept)} maç eski dosyadan korundu")
        os.makedirs(f"{ROOT}/schedule/{code}", exist_ok=True)
        ordered = sorted(list(rows.values()) + kept, key=lambda r: (datetime.strptime(r["Date"], "%d/%m/%Y"), r["Time"]))
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(ordered)
        print(f"{div}: {len(days)} gün ({mode}), {len(rows)} maç")


if __name__ == "__main__":
    main()
