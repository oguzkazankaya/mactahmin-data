#!/usr/bin/env python3
"""
Veri doğrulama: football-data.co.uk lig verisini ESPN ile karşılaştırır.

- Oynanmış maçların skorları ESPN'deki sonuçla karşılaştırılır; farklıysa ESPN'deki skor düzeltme olarak yazılır.
- Fikstürde olup oynanmış ama veri kaynağına henüz girmemiş maçların sonucu düzeltme olarak eklenir.
- Oynanmamış maçların tarih / saati ESPN ile karşılaştırılır (ertelenen, saati değişen maçlar).
- Lig puan tablolarındaki puan silme cezaları ESPN'in resmi tablosundan alınır.

Çıktı:
  data/corrections.csv                 Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,NewDate,NewTime,Note,Checked
  data/standings/<sezon>/<KOD>.csv     ESPN resmi puan tablosu (Team,P,W,D,L,GF,GA,Pts,Deductions)
  data/verify.txt                      son kontrolün özeti (ilk satır uygulamada gösterilir)

Uygulama düzeltmeleri her açılışta indirip uygular; uygulama güncellemesi gerekmez.
Yalnızca standart kütüphane kullanır.
"""
import csv
import json
import os
import re
import time
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
SLUGS = {"T1": "tur.1", "E0": "eng.1", "SP1": "esp.1", "D1": "ger.1", "I1": "ita.1", "F1": "fra.1",
         "E1": "eng.2", "SP2": "esp.2", "D2": "ger.2", "I2": "ita.2", "F2": "fra.2"}
FIELDS = ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "NewDate", "NewTime", "Note", "Checked"]
TABLE_FIELDS = ["Team", "P", "W", "D", "L", "GF", "GA", "Pts", "Deductions"]
PAST_DAYS = 10     # her çalışmada geriye bakılan gün
AHEAD_DAYS = 14    # her çalışmada ileriye bakılan gün

# ESPN adı -> football-data adı (normalleştirerek eşleşmeyenler)
ALIAS = {
    "amed sfk": "Amedspor", "caykur rizespor": "Rizespor", "erzurum bb": "Erzurumspor", "gaziantep fk": "Gaziantep",
    "goztepe": "Goztep", "corum fk": "Corum", "istanbul basaksehir": "Buyuksehyr", "fatih karagumruk": "Karagumruk",
    "adana demirspor": "Ad. Demirspor", "bodrum fk": "Bodrumspor",
    "afc bournemouth": "Bournemouth", "brighton & hove albion": "Brighton", "coventry city": "Coventry",
    "hull city": "Hull", "ipswich town": "Ipswich", "leeds united": "Leeds", "leicester city": "Leicester",
    "luton town": "Luton", "manchester city": "Man City", "manchester united": "Man United",
    "newcastle united": "Newcastle", "nottingham forest": "Nott'm Forest", "tottenham hotspur": "Tottenham",
    "west ham united": "West Ham", "wolverhampton wanderers": "Wolves",
    "alaves": "Alaves", "athletic club": "Ath Bilbao", "atletico madrid": "Ath Madrid", "celta vigo": "Celta",
    "deportivo": "La Coruna", "deportivo la coruna": "La Coruna", "espanyol": "Espanol", "racing santander": "Santander",
    "rayo vallecano": "Vallecano", "real betis": "Betis", "real sociedad": "Sociedad", "real oviedo": "Oviedo",
    "real valladolid": "Valladolid",
    "1. fc union berlin": "Union Berlin", "bayer leverkusen": "Leverkusen", "borussia dortmund": "Dortmund",
    "borussia monchengladbach": "M'gladbach", "eintracht frankfurt": "Ein Frankfurt", "fc augsburg": "Augsburg",
    "fc cologne": "FC Koln", "hamburg sv": "Hamburg", "sc freiburg": "Freiburg", "sc paderborn 07": "Paderborn",
    "sv elversberg": "Elversberg", "tsg hoffenheim": "Hoffenheim", "vfb stuttgart": "Stuttgart",
    "vfl wolfsburg": "Wolfsburg", "1. fc heidenheim 1846": "Heidenheim", "vfl bochum": "Bochum",
    "sv darmstadt 98": "Darmstadt", "fc st. pauli": "St Pauli", "st. pauli": "St Pauli", "mainz": "Mainz",
    "ac milan": "Milan", "as roma": "Roma", "internazionale": "Inter", "hellas verona": "Verona",
    "aj auxerre": "Auxerre", "as monaco": "Monaco", "le havre ac": "Le Havre", "stade rennais": "Rennes",
    "stade brestois": "Brest", "as saint-etienne": "St Etienne", "saint-etienne": "St Etienne",
    "paris saint-germain": "Paris SG", "olympique lyonnais": "Lyon", "olympique de marseille": "Marseille",
    "clermont foot": "Clermont", "stade de reims": "Reims", "reims": "Reims",
}


def norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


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


def season_start(today):
    return today.year if today.month >= 7 else today.year - 1


def season_code(y):
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def load_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return [r for r in csv.DictReader(f) if r.get("HomeTeam")]


# takım kütüphanesindeki (teams.py) ESPN adı -> veri adı köprüsü; yoksa boş
LIB = {}


def load_library():
    try:
        with open(f"{ROOT}/teams.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("Espn") and r.get("Name"):
                    LIB.setdefault(r["Espn"], r["Name"])
    except (OSError, ValueError, csv.Error):
        pass


def canon(espn_name, known):
    if LIB.get(espn_name) in known:
        return LIB[espn_name]
    n = norm(espn_name)
    if n in ALIAS:
        return ALIAS[n]
    for k in known:
        if norm(k) == n:
            return k
    return None


def tokens(s):
    stop = {"fc", "cf", "ac", "as", "sc", "afc", "cd", "ud", "club", "de", "1", "sv", "vfb", "vfl", "tsg", "fk", "sk"}
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", norm(s)).split() if t not in stop]


def similar(a, b):
    if norm(a) == norm(b):
        return 1.0
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    hit = sum(1 for t in ta if any(u == t or (min(len(u), len(t)) >= 4 and (u[:4] == t[:4])) for u in tb))
    return hit / min(len(ta), len(tb)) * 0.9


def espn_events(slug, d):
    js = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d:%Y%m%d}")
    out = []
    for ev in (js or {}).get("events", []):
        comp = ev["competitions"][0]
        t = {c["homeAway"]: c for c in comp["competitors"]}
        if "home" not in t or "away" not in t:
            continue
        st = ev.get("status", {}).get("type", {})
        utc = datetime.strptime(ev["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
        out.append({
            "home": t["home"]["team"]["displayName"], "away": t["away"]["team"]["displayName"],
            "hs": t["home"].get("score"), "as": t["away"].get("score"),
            "state": st.get("state"), "completed": st.get("completed"), "name": st.get("name", ""),
            "local": utc.astimezone(LONDON),
            # saat henüz belli değilse ESPN yer tutucu saat gösterir (ör. 00:00): saat düzeltmesine kullanılmaz
            "timeValid": ev.get("timeValid", True) is not False,
        })
    return out if js is not None else None


def main():
    today = datetime.now(timezone.utc).date()
    load_library()
    y = season_start(today)
    code = season_code(y)
    corr_path = f"{ROOT}/corrections.csv"
    first_run = not os.path.exists(corr_path)
    corrections = {}
    for r in load_rows(corr_path):
        corrections[(r["Div"], r["Date"], r["HomeTeam"], r["AwayTeam"])] = r

    fixtures = [r for r in load_rows(f"{ROOT}/fixtures.csv") if r.get("Div") in SLUGS]
    checked = 0
    found = 0
    now_s = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

    for div, slug in SLUGS.items():
        rows = load_rows(f"{ROOT}/{code}/{div}.csv") + [r for r in fixtures if r["Div"] == div]
        known = sorted({r["HomeTeam"] for r in rows} | {r["AwayTeam"] for r in rows})
        by_date = {}
        for r in rows:
            try:
                d = datetime.strptime(r["Date"], "%d/%m/%Y").date()
            except ValueError:
                continue
            by_date.setdefault(d, []).append(r)
        if first_run:
            dates = sorted(d for d in by_date if d <= today + timedelta(days=AHEAD_DAYS))
        else:
            dates = sorted(d for d in by_date if today - timedelta(days=PAST_DAYS) <= d <= today + timedelta(days=AHEAD_DAYS))
        for d in dates:
            evs = espn_events(slug, d)
            time.sleep(0.15)
            if evs is None:
                continue
            for r in by_date[d]:
                # eşleşen ESPN maçı
                best, score = None, 0.0
                for e in evs:
                    h, a = canon(e["home"], known), canon(e["away"], known)
                    sh = 1.0 if h == r["HomeTeam"] else similar(e["home"], r["HomeTeam"])
                    sa = 1.0 if a == r["AwayTeam"] else similar(e["away"], r["AwayTeam"])
                    if sh >= 0.4 and sa >= 0.4 and sh + sa > score:
                        best, score = e, sh + sa
                if best is None:
                    continue
                checked += 1
                key = (div, r["Date"], r["HomeTeam"], r["AwayTeam"])
                played = (r.get("FTHG") or "").strip() != "" and (r.get("FTAG") or "").strip() != ""
                final = best["completed"] and best["state"] == "post" and "POSTPONED" not in best["name"] and "CANCEL" not in best["name"]
                new = None
                if final and best["hs"] not in (None, "") and best["as"] not in (None, ""):
                    if not played:
                        new = {"FTHG": best["hs"], "FTAG": best["as"], "Note": "Sonuç veri kaynağına henüz girmemiş (ESPN)"}
                    elif (str(int(float(r["FTHG"]))), str(int(float(r["FTAG"])))) != (str(best["hs"]), str(best["as"])):
                        new = {"FTHG": best["hs"], "FTAG": best["as"],
                               "Note": f"Skor düzeltildi: {r['FTHG']}-{r['FTAG']} yerine ESPN {best['hs']}-{best['as']}"}
                elif not played and best["state"] == "pre" and best["timeValid"]:
                    nd, nt = best["local"].strftime("%d/%m/%Y"), best["local"].strftime("%H:%M")
                    if nd != r["Date"] or (r.get("Time") and nt != r.get("Time")):
                        new = {"NewDate": nd, "NewTime": nt, "Note": f"Tarih / saat değişti: {r['Date']} {r.get('Time', '')} -> {nd} {nt}"}
                elif "POSTPONED" in best["name"]:
                    new = {"Note": "Ertelendi (ESPN)"}
                if new:
                    row = {k: "" for k in FIELDS}
                    row.update({"Div": div, "Date": r["Date"], "HomeTeam": r["HomeTeam"], "AwayTeam": r["AwayTeam"], "Checked": now_s})
                    row.update(new)
                    if corrections.get(key, {}).get("Note") != row["Note"]:
                        found += 1
                    corrections[key] = row
                elif key in corrections and played and corrections[key].get("FTHG", "") == "" and corrections[key].get("NewDate", "") == "":
                    corrections.pop(key, None)
                elif (key in corrections and corrections[key].get("FTHG", "") == "" and corrections[key].get("NewDate", "") != ""
                      and (played or (best["state"] == "pre" and best["timeValid"]))):
                    # ESPN eski saate döndü ya da maç oynandı: kalmış tarih / saat düzeltmesi artık yanlış saat uygular
                    corrections.pop(key, None)
                elif key in corrections and played and (str(int(float(r["FTHG"]))), str(int(float(r["FTAG"])))) == (corrections[key].get("FTHG"), corrections[key].get("FTAG")):
                    # veri kaynağı da artık aynı sonucu veriyor: düzeltmeye gerek kalmadı
                    corrections.pop(key, None)

        # resmi puan tablosu (puan silme cezaları)
        js = get(f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings?season={y}")
        if js and ((js.get("season") or {}).get("year") != y):
            js = None  # yeni sezonun tablosu henüz yok: geçen sezonun tablosu yeni sezona yazılmasın
        rows_out = []
        for ch in (js or {}).get("children", []):
            for e in (ch.get("standings") or {}).get("entries", []):
                s = {x.get("name"): x.get("value") for x in e.get("stats", [])}
                def num(k):
                    try:
                        return int(s.get(k))
                    except (TypeError, ValueError):
                        return 0
                rows_out.append({
                    "Team": e.get("team", {}).get("displayName", ""), "P": num("gamesPlayed"), "W": num("wins"),
                    "D": num("ties"), "L": num("losses"), "GF": num("pointsFor"), "GA": num("pointsAgainst"),
                    "Pts": num("points"), "Deductions": num("deductions"),
                })
        if rows_out:
            os.makedirs(f"{ROOT}/standings/{code}", exist_ok=True)
            with open(f"{ROOT}/standings/{code}/{div}.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=TABLE_FIELDS)
                w.writeheader()
                w.writerows(rows_out)
        print(f"{div}: {len(dates)} gün kontrol edildi, puan tablosu {len(rows_out)} takım")

    with open(corr_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for k in sorted(corrections, key=lambda k: (k[0], datetime.strptime(k[1], "%d/%m/%Y"))):
            w.writerow(corrections[k])
    summary = f"{now_s} | {checked} maç ESPN ile karşılaştırıldı | {len(corrections)} düzeltme ({found} yeni)"
    with open(f"{ROOT}/verify.txt", "w", encoding="utf-8") as f:
        f.write(summary + "\n")
        for k, r in sorted(corrections.items(), key=lambda kv: kv[0]):
            f.write(f"{r['Div']} {r['Date']} {r['HomeTeam']} - {r['AwayTeam']}: {r['Note']}\n")
    print(summary)


if __name__ == "__main__":
    main()
