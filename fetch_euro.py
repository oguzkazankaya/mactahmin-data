#!/usr/bin/env python3
"""
Avrupa kupaları (Şampiyonlar Ligi, Avrupa Ligi, Konferans Ligi) ve yerel kupalar (FA Cup, Lig Kupası,
Kral Kupası) verisini ESPN'den,
takım güç reytinglerini ClubElo'dan indirip uygulamanın okuduğu CSV biçimine çevirir.

Çıktı:
  data/euro/<sezon>/<KOD>.csv   (KOD: UCL, UEL, UECL) maçlar; Stage = tur (league-phase,
                                knockout-round-playoffs, round-of-16, quarterfinals, semifinals, final),
                                Leg = 1/2. ayak, AggHome/AggAway = toplam skor, Advance = tur atlayan (H/A)
                                ET = 1: maç uzatmaya gitti. Bu maçlarda FTHG/FTAG uzatmalar dahil sonuçtur,
                                RegHG/RegAG 90 dakikanın skorudur; kartlar 90 dakikaya kadar sayılır, korner yazılmaz
                                (tahminler 90 dakikaya göredir). Kartlarda football-data kuralı: ikinci sarıdan kırmızı
                                görende ilk sarı sayılmaz.
  data/cup/<sezon>/<KOD>.csv    yerel kupalar (KOD: FAC, EFL, CDR, DFB, CIT, CDF), aynı biçim
  data/euro/<sezon>/<KOD>_table.csv  lig aşaması resmi puan tablosu
  data/elo/ratings.csv          ClubElo günlük reytingleri
  data/elo/fixtures.csv         ClubElo fikstür olasılıkları
  data/euro/unmatched.txt       ClubElo'da eşleşmeyen takım adları (kontrol için)

Yalnızca standart kütüphane kullanır.
"""
import csv
import difflib
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

COMPS = {"UCL": "uefa.champions", "UEL": "uefa.europa", "UECL": "uefa.europa.conf"}
# yerel kupalar: data/cup/<sezon>/<KOD>.csv (uygulamadaki Competition kodları ve ESPN kısaltmaları)
CUPS = {"FAC": "eng.fa", "EFL": "eng.league_cup", "CDR": "esp.copa_del_rey",
        "DFB": "ger.dfb_pokal", "CIT": "ita.coppa_italia", "CDF": "fra.coupe_de_france"}
# yarı final de tarafsız sahada oynanan kupalar (FA Cup: Wembley)
NEUTRAL_SEMIS = {"FAC"}
# uzatma oynanmayan kupalar: berabere biten maç doğrudan penaltıya gider (yalnız finalde uzatma var).
# İtalya ve Fransa kupaları 2024-25 / 2025-26 maç özetlerinden doğrulandı (penaltı maçlarında uzatma olayı yok)
NO_EXTRA_TIME = {"EFL", "CIT", "CDF"}
SEASONS = 4  # tutulan sezon sayısı (bu sezon dahil)
FOLDER = {**{c: "euro" for c in COMPS}, **{c: "cup" for c in CUPS}}
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
ROOT = "data"
FIELDS = ["Id", "Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HTHG", "HTAG",
          "HS", "AS", "HST", "AST", "HC", "AC", "HY", "AY", "HR", "AR", "Status",
          "HomeElo", "AwayElo", "PH", "PD", "PA", "POver25",
          "Stage", "Leg", "AggHome", "AggAway", "Advance", "Note", "Neutral", "ET", "RegHG", "RegAG", "Pv",
          "HomeId", "AwayId"]
# Biten maç satırını yazan ayrıştırıcının sürümü. Kural değişince (ör. ikinci sarı, 90 dakika skoru) artırılır:
# daha eski sürümle yazılmış biten maçların günleri yeniden çekilir; çekilemeyen gün sonraki çalışmada tekrar denenir.
PARSER_V = 4  # 3: takım kimlikleri (HomeId / AwayId); 4: EFL penaltı = uzatma değil
# bir çalışmada yeniden çekilecek en fazla eski gün (adım zaman aşımına düşmesin, kalan sonraki turlara)
REDO_MAX = 40
TABLE_FIELDS = ["Rank", "Team", "P", "W", "D", "L", "GF", "GA", "GD", "Pts", "Note"]
# Gelecekteki maçlar için kaç gün ileri bakılır (lig aşamasının kalan haftaları dahil)
AHEAD_DAYS = 120


NEAR_DAYS = 14


def full_scan():
    """Günün ilk çalışması (00:17 UTC) uzak günleri de tarar; TAM_TARAMA=1 ile her zaman."""
    return os.environ.get("TAM_TARAMA") == "1" or datetime.now(timezone.utc).hour < 3


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            print(f"  hata ({i + 1}/{tries}) {url}: {e}")
            time.sleep(2 + 3 * i)
    return None


# ------------------------------------------------------------------ ESPN

def minute_of(display):
    """ "14'" -> (14, False);  "45'+2'" -> (45, True) """
    m = re.match(r"(\d+)'(\+\d+')?", display or "")
    if not m:
        return None, False
    return int(m.group(1)), m.group(2) is not None


def parse_event(ev, div):
    comp = ev["competitions"][0]
    teams = {c["homeAway"]: c for c in comp["competitors"]}
    if "home" not in teams or "away" not in teams:
        return None
    h, a = teams["home"], teams["away"]
    hid, aid = h["team"]["id"], a["team"]["id"]
    utc = datetime.strptime(ev["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    loc = utc.astimezone(LONDON)
    st_type = ev.get("status", {}).get("type", {})
    state = st_type.get("state", "pre")
    # ertelenen / iptal edilen / yarıda kalan maçlar ESPN'de "post" görünür ama oynanmamıştır (0-0 sayılmamalı)
    if state == "post" and (st_type.get("completed") is False or any(k in st_type.get("name", "") for k in ("POSTPONED", "CANCEL", "ABANDON", "SUSPEND"))):
        state = "postponed"
    row = {k: "" for k in FIELDS}
    stage = (ev.get("season") or {}).get("slug", "")
    row.update({
        "Id": ev["id"], "Div": div,
        "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"),
        "HomeTeam": h["team"].get("displayName", ""), "AwayTeam": a["team"].get("displayName", ""),
        "Status": state,
        "Stage": stage,
        "Leg": (comp.get("leg") or {}).get("value", ""),
        "Note": " | ".join(n.get("headline") or n.get("text") or "" for n in comp.get("notes", []) if n),
        "Neutral": 1 if (comp.get("neutralSite") or stage == "final" or (stage == "semifinals" and div in NEUTRAL_SEMIS)) else 0,
        "HomeId": hid, "AwayId": aid,
    })
    series = comp.get("series") or {}
    agg = {c.get("id"): c for c in series.get("competitors", [])}
    if hid in agg and aid in agg:
        ah, aa = agg[hid].get("aggregateScore"), agg[aid].get("aggregateScore")
        if ah is not None and aa is not None:
            row["AggHome"], row["AggAway"] = int(ah), int(aa)
        if series.get("completed"):
            if agg[hid].get("winner"):
                row["Advance"] = "H"
            elif agg[aid].get("winner"):
                row["Advance"] = "A"
    # tek maçlık eleme (final, yerel kupa turları): tur atlayan maçın kazananı (penaltılar dahil)
    single = not row["Leg"] and stage not in ("", "league-phase")
    if not row["Advance"] and state == "post" and single:
        row["Advance"] = "H" if h.get("winner") else ("A" if a.get("winner") else "")
    if state == "post":
        row["FTHG"], row["FTAG"] = h.get("score", ""), a.get("score", "")
        name = st_type.get("name", "")
        # penaltıyla biten maç uzatmaya gitmiş sayılır; uzatması olmayan kupada (EFL, final hariç) gitmemiştir
        et = "AET" in name or ("PEN" in name and not (div in NO_EXTRA_TIME and stage != "final"))
        hthg = htag = 0
        rhg = rag = 0
        hy = ay = hr = ar = 0
        booked = set()
        for d in comp.get("details", []):
            t = d.get("type", {}).get("text", "")
            tid = d.get("team", {}).get("id")
            mnt, added = minute_of(d.get("clock", {}).get("displayValue", ""))
            try:
                secs = float((d.get("clock") or {}).get("value"))
            except (TypeError, ValueError):
                secs = (mnt or 0) * 60
            # uzatmalı maçta 90+ eklemeleri 5400 sn'de kalır; uzatma olayları daha büyük saatle gelir
            in90 = secs <= 5400
            if d.get("scoringPlay") and not d.get("shootout"):
                if mnt is not None and mnt <= 45:
                    hthg += tid == hid; htag += tid == aid
                if in90:
                    rhg += tid == hid; rag += tid == aid
            if d.get("shootout") or (et and not in90):
                continue
            ath = ((d.get("athletesInvolved") or [{}])[0] or {}).get("id")
            if t == "Yellow Card":
                hy += tid == hid; ay += tid == aid
                if ath:
                    booked.add((tid, ath))
            elif t == "Red Card":
                hr += tid == hid; ar += tid == aid
                # ikinci sarıdan kırmızı: ilk sarı sayılmaz (football-data ile aynı)
                if ath and (tid, ath) in booked:
                    hy -= tid == hid; ay -= tid == aid
                    booked.discard((tid, ath))
        row.update({"HTHG": hthg, "HTAG": htag, "HY": hy, "AY": ay, "HR": hr, "AR": ar,
                    "ET": 1 if et else "", "RegHG": rhg if et else "", "RegAG": rag if et else "", "Pv": PARSER_V})

        def stat(c, name):
            for s in c.get("statistics", []):
                if s.get("name") == name:
                    try:
                        return int(float(s.get("displayValue", "")))
                    except ValueError:
                        return ""
            return ""
        row.update({
            "HS": stat(h, "totalShots"), "AS": stat(a, "totalShots"),
            "HST": stat(h, "shotsOnTarget"), "AST": stat(a, "shotsOnTarget"),
            "HC": "" if et else stat(h, "wonCorners"), "AC": "" if et else stat(a, "wonCorners"),
        })
    return row


def fetch_day(slug, d):
    txt = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d:%Y%m%d}")
    if not txt:
        return None
    try:
        return json.loads(txt).get("events", [])
    except json.JSONDecodeError:
        return None


def season_code(start_year):
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def load_csv(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["Id"]: {k: (v if v is not None else "") for k, v in r.items()} for r in csv.DictReader(f)}


def update_comp(code, slug, start_year, today):
    path = f"{ROOT}/{FOLDER[code]}/{season_code(start_year)}/{code}.csv"
    rows = load_csv(path)
    s_start, s_end = date(start_year, 6, 20), date(start_year + 1, 6, 30)
    # tur bilgisi (Stage) olmayan eski kayıtlar varsa bütün sezon bir kez yeniden çekilir
    complete = bool(rows) and all(r.get("Stage") for r in rows.values())
    if complete:
        first = max(s_start, today - timedelta(days=4))  # yalnız son günler + gelecek
        # uzak gelecek (14 günden sonrası) günde bir kez taranır; arada eski kayıtlar aynen kalır
        last = min(s_end, today + timedelta(days=AHEAD_DAYS if full_scan() else NEAR_DAYS))
    else:
        first, last = s_start, s_end
    # eski ayrıştırıcıyla yazılmış biten maçların günleri yeniden çekilir (en yenisinden başlayarak, sınırlı sayıda)
    def old_parse(r):
        try:
            return int(r.get("Pv") or 0) < PARSER_V
        except ValueError:
            return True
    redo = {datetime.strptime(r["Date"], "%d/%m/%Y").date() for r in rows.values()
            if old_parse(r) and r.get("Status") == "post"
            and re.match(r"\d{2}/\d{2}/\d{4}$", r.get("Date", ""))}
    redo = set(sorted(redo, reverse=True)[:REDO_MAX])
    if first > last and not redo:
        return rows
    span = {first + timedelta(days=i) for i in range((last - first).days + 1)} if first <= last else set()
    days = sorted(redo | span)
    n = 0
    seen = set()
    ok_days = set()
    # günler paralel çekilir (ilk doldurmada bütün sezon: sıra ile dakikalar sürerdi); sonuçlar tarih sırasıyla işlenir
    with ThreadPoolExecutor(max_workers=6) as ex:
        fetched = list(ex.map(lambda d: (d, fetch_day(slug, d)), days))
    for d, evs in fetched:
        if evs is not None:
            ok_days.add(d)
            for ev in evs:
                try:
                    r = parse_event(ev, code)
                except (KeyError, TypeError, ValueError, IndexError) as e:
                    # tek bozuk kayıt (ör. kimliği olmayan "belirlenecek" takım) bütün betiği durdurmasın; eski satır korunur
                    print(f"  {code} {d}: maç {ev.get('id')} ayrıştırılamadı ({e!r})")
                    if ev.get("id"):
                        seen.add(str(ev["id"]))
                    continue
                if r:
                    rows[r["Id"]] = r
                    seen.add(r["Id"])
                    n += 1
    # yeniden çekilen günde ESPN'in artık göstermediği biten maç: sonsuza dek yeniden denenmesin
    for r in rows.values():
        if r.get("Status") == "post" and r["Id"] not in seen and old_parse(r):
            try:
                if datetime.strptime(r["Date"], "%d/%m/%Y").date() in ok_days:
                    r["Pv"] = PARSER_V
            except (KeyError, ValueError):
                pass
    # taranan aralıkta artık görünmeyen (ertelenen / silinen) oynanmamış maçları kaldır
    for rid in list(rows):
        r = rows[rid]
        if rid in seen or r.get("Status") == "post":
            continue
        try:
            rd = datetime.strptime(r["Date"], "%d/%m/%Y").date()
        except (KeyError, ValueError):
            continue
        if first < rd < last and rd in ok_days and (rd - timedelta(days=1)) in ok_days and (rd + timedelta(days=1)) in ok_days:
            del rows[rid]
    print(f"{code} {season_code(start_year)}: {first}..{last} -> {n} olay, toplam {len(rows)}")
    return rows, path


def update_table(code, slug, start_year, finished=False):
    """Lig aşaması resmi puan tablosu (ESPN). Tablo yoksa (ör. eski format) dosya yazılmaz.
    Biten sezonun tablosu değişmez: dosyası varsa yeniden indirilmez."""
    if finished and os.path.exists(f"{ROOT}/euro/{season_code(start_year)}/{code}_table.csv"):
        return
    txt = get(f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings?season={start_year}")
    if not txt:
        return
    try:
        d = json.loads(txt)
    except json.JSONDecodeError:
        return
    if (d.get("season") or {}).get("year") != start_year:
        return
    out = []
    for ch in d.get("children", []):
        for e in (ch.get("standings") or {}).get("entries", []):
            st = {x.get("name"): x.get("value") for x in e.get("stats", [])}
            def num(k):
                v = st.get(k)
                try:
                    return int(v)
                except (TypeError, ValueError):
                    return ""
            out.append({
                "Rank": num("rank"), "Team": e.get("team", {}).get("displayName", ""),
                "P": num("gamesPlayed"), "W": num("wins"), "D": num("ties"), "L": num("losses"),
                "GF": num("pointsFor"), "GA": num("pointsAgainst"), "GD": num("pointDifferential"),
                "Pts": num("points"), "Note": (e.get("note") or {}).get("description", ""),
            })
    if not out:
        return
    out.sort(key=lambda r: r["Rank"] if isinstance(r["Rank"], int) else 999)
    path = f"{ROOT}/euro/{season_code(start_year)}/{code}_table.csv"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TABLE_FIELDS)
        w.writeheader()
        w.writerows(out)
    print(f"{code} {season_code(start_year)} puan tablosu: {len(out)} takım")


# ------------------------------------------------------------------ ClubElo

STOP = {"fc", "cf", "sc", "ac", "afc", "sk", "fk", "if", "bk", "aif", "cd", "ud", "club", "de", "the", "and",
        "calcio", "sv", "vfl", "vfb", "tsg", "1", "jk", "nk", "hnk", "fotball", "football", "as", "ss", "us",
        "rc", "rcd", "sd", "ca", "cp", "kv", "krc", "rsc", "bsc", "osc", "ogc", "stade", "olympique", "ff", "gnk", "pfc"}

ALIASES = {
    "atletico madrid": "Atletico", "atletico": "Atletico", "internazionale": "Inter", "inter milan": "Inter",
    "manchester city": "Man City", "manchester united": "Man United", "paris saint-germain": "Paris SG",
    "paris saint germain": "Paris SG", "bayern munich": "Bayern", "borussia dortmund": "Dortmund",
    "bayer leverkusen": "Leverkusen", "tottenham hotspur": "Tottenham", "newcastle united": "Newcastle",
    "sporting cp": "Sporting", "psv eindhoven": "PSV", "red bull salzburg": "Salzburg", "club brugge": "Brugge",
    "slavia prague": "Slavia Praha", "sparta prague": "Sparta Praha", "fc copenhagen": "FC Kobenhavn",
    "copenhagen": "FC Kobenhavn", "olympiacos": "Olympiakos", "red star belgrade": "Crvena Zvezda",
    "crvena zvezda": "Crvena Zvezda", "bodo/glimt": "Bodoe/Glimt", "bodo glimt": "Bodoe/Glimt",
    "eintracht frankfurt": "Frankfurt", "real sociedad": "Sociedad", "athletic club": "Bilbao",
    "athletic bilbao": "Bilbao", "real betis": "Betis", "celta vigo": "Celta", "lyon": "Lyon",
    "olympique lyonnais": "Lyon", "marseille": "Marseille", "olympique de marseille": "Marseille",
    "nottingham forest": "Forest", "brighton & hove albion": "Brighton", "shakhtar donetsk": "Shakhtar",
    "dynamo kyiv": "Dynamo Kyiv", "dinamo kiev": "Dynamo Kyiv", "union st.-gilloise": "St Gillis",
    "union saint-gilloise": "St Gillis", "fenerbahce": "Fenerbahce", "galatasaray": "Galatasaray",
    "besiktas": "Besiktas", "basaksehir": "Bueyueksehir", "istanbul basaksehir": "Bueyueksehir",
    "ferencvaros": "Ferencvaros", "young boys": "Young Boys", "ajax amsterdam": "Ajax",
    "feyenoord rotterdam": "Feyenoord", "az alkmaar": "AZ Alkmaar", "rb leipzig": "RB Leipzig",
    "west ham united": "West Ham", "wolverhampton wanderers": "Wolves", "rangers": "Rangers", "celtic": "Celtic",
    "sporting braga": "Braga", "sc braga": "Braga", "fc porto": "Porto", "benfica": "Benfica",
    "dinamo zagreb": "Dinamo Zagreb", "maccabi tel aviv": "Maccabi Tel-Aviv", "pafos": "Pafos",
    "qarabag": "Karabakh Agdam", "kairat almaty": "Kairat", "lincoln red imps": "Lincoln",
}


def norm(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9/ ]", " ", s)
    return " ".join(t for t in s.split() if t not in STOP)


class EloIndex:
    def __init__(self, ratings_csv, fixtures_csv):
        self.elo = {}
        self.by_norm = {}
        if ratings_csv:
            for r in csv.DictReader(io.StringIO(ratings_csv)):
                try:
                    self.elo[r["Club"]] = float(r["Elo"])
                except (KeyError, ValueError):
                    continue
                self.by_norm.setdefault(norm(r["Club"]), r["Club"])
        self.fixtures = []
        if fixtures_csv:
            self.fixtures = list(csv.DictReader(io.StringIO(fixtures_csv)))
        self.cache = {}
        self.unmatched = set()

    def match(self, name):
        if name in self.cache:
            return self.cache[name]
        res = None
        low = name.lower().strip()
        nn = norm(name)
        if low in ALIASES and ALIASES[low] in self.elo:
            res = ALIASES[low]
        elif nn in ALIASES and ALIASES[nn] in self.elo:
            res = ALIASES[nn]
        elif nn in self.by_norm:
            res = self.by_norm[nn]
        else:
            cand = difflib.get_close_matches(nn, list(self.by_norm.keys()), n=1, cutoff=0.82)
            if cand:
                res = self.by_norm[cand[0]]
        if res is None:
            self.unmatched.add(name)
        self.cache[name] = res
        return res

    def fixture_probs(self, d, home, away):
        """ClubElo fikstür satırından (ev, beraberlik, deplasman, 2.5 üst) olasılıkları."""
        for f in self.fixtures:
            if f.get("Home") != home or f.get("Away") != away:
                continue
            try:
                fd = datetime.strptime(f["Date"], "%Y-%m-%d").date()
            except (KeyError, ValueError):
                continue
            if abs((fd - d).days) > 1:
                continue
            ph = pd = pa = 0.0
            for k, v in f.items():
                if not k or not k.startswith("GD"):
                    continue
                try:
                    p = float(v)
                except (TypeError, ValueError):
                    continue
                if k == "GD=0":
                    pd += p
                elif k.startswith("GD<") or k.startswith("GD=-"):
                    pa += p
                else:
                    ph += p
            over = tot = 0.0
            for k, v in f.items():
                m = re.match(r"R:(\d+)-(\d+)", k or "")
                if not m:
                    continue
                try:
                    p = float(v)
                except (TypeError, ValueError):
                    continue
                tot += p
                if int(m.group(1)) + int(m.group(2)) >= 3:
                    over += p
            s = ph + pd + pa
            if s <= 0:
                return None
            return ph / s, pd / s, pa / s, (over / tot if tot > 0 else None)
        return None


def main():
    today = datetime.now(timezone.utc).date()
    start = today.year if today.month >= 7 else today.year - 1

    os.makedirs(f"{ROOT}/elo", exist_ok=True)
    use_elo = os.environ.get("CLUBELO") == "1"  # ClubElo su an erisilemiyor; uygulama kendi Elo hesabini yapar
    ratings = get(f"http://api.clubelo.com/{today:%Y-%m-%d}", tries=1) if use_elo else None
    fixtures = get("http://api.clubelo.com/Fixtures", tries=1) if use_elo else None
    if ratings and ratings.startswith("Rank"):
        open(f"{ROOT}/elo/ratings.csv", "w", encoding="utf-8").write(ratings)
    elif os.path.exists(f"{ROOT}/elo/ratings.csv"):
        ratings = open(f"{ROOT}/elo/ratings.csv", encoding="utf-8").read()
    if fixtures and fixtures.startswith("Date"):
        open(f"{ROOT}/elo/fixtures.csv", "w", encoding="utf-8").write(fixtures)
    elif os.path.exists(f"{ROOT}/elo/fixtures.csv"):
        fixtures = open(f"{ROOT}/elo/fixtures.csv", encoding="utf-8").read()
    idx = EloIndex(ratings, fixtures)
    print(f"ClubElo: {len(idx.elo)} takım, {len(idx.fixtures)} fikstür satırı")

    # bu sezon + 3 geçmiş sezon (ligler gibi 3 yıllık arşiv). Biten sezonun dosyası bir kez doldurulur, sonra yalnızca okunur.
    # ONLY_SEASON=2023 gibi verilirse yalnız o sezon işlenir (elle arşiv doldurma)
    only = os.environ.get("ONLY_SEASON")
    years = [int(only)] if only else list(range(start - (SEASONS - 1), start + 1))
    for sy in years:
        for code, slug in {**COMPS, **CUPS}.items():
            if code in COMPS:
                update_table(code, slug, sy, finished=sy < start)
            res = update_comp(code, slug, sy, today)
            if isinstance(res, dict):
                continue
            rows, path = res
            for r in rows.values():
                for k in FIELDS:
                    r.setdefault(k, "")
                he, ae = idx.match(r["HomeTeam"]), idx.match(r["AwayTeam"])
                r["HomeElo"] = f"{idx.elo[he]:.0f}" if he else ""
                r["AwayElo"] = f"{idx.elo[ae]:.0f}" if ae else ""
                r["PH"] = r["PD"] = r["PA"] = r["POver25"] = ""
                if r["Status"] != "post" and he and ae:
                    d = datetime.strptime(r["Date"], "%d/%m/%Y").date()
                    pr = idx.fixture_probs(d, he, ae)
                    if pr:
                        r["PH"], r["PD"], r["PA"] = (f"{x:.4f}" for x in pr[:3])
                        r["POver25"] = f"{pr[3]:.4f}" if pr[3] is not None else ""
            os.makedirs(os.path.dirname(path), exist_ok=True)
            ordered = sorted(rows.values(), key=lambda r: (datetime.strptime(r["Date"], "%d/%m/%Y"), r["Time"]))
            with open(path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                w.writeheader()
                w.writerows(ordered)

    with open(f"{ROOT}/euro/unmatched.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(idx.unmatched)))
    print(f"Eslesmeyen takim: {len(idx.unmatched)}")


if __name__ == "__main__":
    sys.exit(main())
