#!/usr/bin/env python3
"""
Avrupa kupaları (Şampiyonlar Ligi, Avrupa Ligi, Konferans Ligi) verisini ESPN'den,
takım güç reytinglerini ClubElo'dan indirip uygulamanın okuduğu CSV biçimine çevirir.

Çıktı:
  data/euro/<sezon>/<KOD>.csv   (KOD: UCL, UEL, UECL)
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
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

COMPS = {"UCL": "uefa.champions", "UEL": "uefa.europa", "UECL": "uefa.europa.conf"}
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
ROOT = "data"
FIELDS = ["Id", "Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HTHG", "HTAG",
          "HS", "AS", "HST", "AST", "HC", "AC", "HY", "AY", "HR", "AR", "Status",
          "HomeElo", "AwayElo", "PH", "PD", "PA", "POver25"]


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
    state = ev.get("status", {}).get("type", {}).get("state", "pre")
    row = {k: "" for k in FIELDS}
    row.update({
        "Id": ev["id"], "Div": div,
        "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"),
        "HomeTeam": h["team"].get("displayName", ""), "AwayTeam": a["team"].get("displayName", ""),
        "Status": state,
    })
    if state == "post":
        row["FTHG"], row["FTAG"] = h.get("score", ""), a.get("score", "")
        hthg = htag = 0
        hy = ay = hr = ar = 0
        for d in comp.get("details", []):
            t = d.get("type", {}).get("text", "")
            tid = d.get("team", {}).get("id")
            mnt, added = minute_of(d.get("clock", {}).get("displayValue", ""))
            if d.get("scoringPlay") and not d.get("shootout") and mnt is not None and (mnt < 45 or (mnt == 45)):
                if tid == hid:
                    hthg += 1
                elif tid == aid:
                    htag += 1
            if t == "Yellow Card":
                hy += tid == hid; ay += tid == aid
            elif t == "Red Card":
                hr += tid == hid; ar += tid == aid
        row.update({"HTHG": hthg, "HTAG": htag, "HY": hy, "AY": ay, "HR": hr, "AR": ar})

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
            "HC": stat(h, "wonCorners"), "AC": stat(a, "wonCorners"),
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
        return {r["Id"]: r for r in csv.DictReader(f)}


def update_comp(code, slug, start_year, today):
    path = f"{ROOT}/euro/{season_code(start_year)}/{code}.csv"
    rows = load_csv(path)
    s_start, s_end = date(start_year, 6, 20), date(start_year + 1, 6, 30)
    last = min(s_end, today + timedelta(days=21))
    if rows:
        first = max(s_start, today - timedelta(days=4))  # yalnız son günler + gelecek
    else:
        first = s_start  # ilk çalıştırma: tüm sezon
    if first > last:
        return rows
    d = first
    n = 0
    while d <= last:
        evs = fetch_day(slug, d)
        if evs is not None:
            for ev in evs:
                r = parse_event(ev, code)
                if r:
                    rows[r["Id"]] = r
                    n += 1
        d += timedelta(days=1)
        time.sleep(0.15)
    print(f"{code} {season_code(start_year)}: {first}..{last} -> {n} olay, toplam {len(rows)}")
    return rows, path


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

    for sy in (start - 1, start):
        for code, slug in COMPS.items():
            res = update_comp(code, slug, sy, today)
            if isinstance(res, dict):
                continue
            rows, path = res
            for r in rows.values():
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
