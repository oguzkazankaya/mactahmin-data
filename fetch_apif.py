#!/usr/bin/env python3
"""API-Football (api-sports.io) veri hattı: ESPN / football-data / TFF kaynaklarının yerine geçecek lisanslı kaynak.

İstek tasarrufu esastır (ücretsiz plan: günde 100, dakikada 10 istek):
  * Ham veri apif/store/<sezon>/<KOD>.jsonl dosyalarında tutulur (maç başına bir satır). Bitmiş maçın ayrıntısı
    (istatistik, olaylar, kadrolar) bir kez alınır ve bir daha istenmez ("fin": true).
  * Sezon fikstürü bir istekte gelir; biten sezonun listesi tamamlanınca bir daha istenmez. Süren sezonun listesi
    günde bir kez yenilenir, arada yalnızca bugünün ve dünün maçları (tarih başına bir istek, bütün ligler) sorulur.
  * Ayrıntılar 20 maçlık paketlerle istenir (fixtures?ids=a-b-...): maç başına 3-4 istek yerine 20 maça 1 istek.
  * Her yanıttaki kalan hak okunur; günlük hak RESERVE'e inince durulur. İstekler arasında en az GAP saniye beklenir
    (dakika sınırı aşılmaz: aşılması hesabın askıya alınmasına yol açabiliyor).
  * Puan durumu istenmez (sonuçlardan hesaplanır).

Çıktı (export): uygulamanın bugün okuduğu biçimde CSV (lig: football-data biçimi, kupa: fetch_euro.py biçimi).
Geçiş sırasında karşılaştırma için ayrı klasöre yazılır (varsayılan apif/out); doğrulandıktan sonra data/'ya yazılacak.

Kullanım:
  APISPORTS_KEY=... python3 fetch_apif.py [--seasons 2023,2024] [--comps E0,FAC] [--budget 90] [--export] [--offline]
  --offline: hiç istek atmaz, yalnızca kayıttan CSV üretir.
"""
import argparse
import csv
import json
import math
import os
import re
import unicodedata
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

API = "https://v3.football.api-sports.io"
ROOT = os.path.dirname(os.path.abspath(__file__))
STORE = os.environ.get("APIF_STORE") or os.path.join(ROOT, "apif", "store")   # arşiv sezonları ayrı klasörde
LONDON = ZoneInfo("Europe/London")

# uygulamadaki yarışma kodu -> API-Football lig kimliği (2026-12-03'te /leagues ile doğrulandı;
# UEL / UECL kimlikleri API belgesindeki bilinen değerler, ilk istekte doğrulanacak)
DOMESTIC = {"E0": 39, "E1": 40, "SP1": 140, "SP2": 141, "D1": 78, "D2": 79,
            "I1": 135, "I2": 136, "F1": 61, "F2": 62, "T1": 203, "T2": 204}
EURO = {"UCL": 2, "UEL": 3, "UECL": 848}
CUPS = {"FAC": 45, "EFL": 48, "CDR": 143, "DFB": 81, "CIT": 137, "CDF": 66, "TKF": 206}
# milli takım yarışmaları (2026-12-07'de /leagues ile doğrulandı). API sezonları bizimkine uymuyor (Dünya Kupası 2026,
# Uluslar Ligi 2026 = 2026-27, hazırlık maçları takvim yılı): maçlar tarihlerine göre bizim sezonlara dağıtılır (nat_season)
NATIONAL = {"WC": 1, "EC": 4, "UNL": 5, "WCQ": 32, "ECQ": 960, "FRI": 10}
# yaz turnuvaları (Haziran-Temmuz): Temmuz'daki maçlar turnuvanın başladığı sezonda kalır
TOURNAMENTS = {"WC", "EC"}
ALL = {**DOMESTIC, **EURO, **CUPS, **NATIONAL}
BY_ID = {v: k for k, v in ALL.items()}
NAT_IDS = {v: k for k, v in NATIONAL.items()}
# ligler gibi 4 sezon (bu sezon + 3 yıllık arşiv)
SEASONS = 4

FINISHED = {"FT", "AET", "PEN"}
# oynanmayacak / sonucu masa başında: ayrıntı istenmez
DEAD = {"CANC", "ABD", "AWD", "WO", "PST"}
LIVE = {"1H", "HT", "2H", "ET", "BT", "P", "SUSP", "INT", "LIVE"}
# istatistik bazen maç bitiminden sonra gelir: bu süre dolmadan boş istatistikli maç "bitti" sayılmaz
STATS_GRACE = timedelta(hours=72)

# uzatma oynanmayan kupalar (fetch_euro.py ile aynı): berabere maç doğrudan penaltıya gider (final hariç)
NO_EXTRA_TIME = {"EFL", "CIT", "CDF"}
NEUTRAL_SEMIS = {"FAC"}

LEAGUE_FIELDS = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "HTHG", "HTAG", "HTR",
                 "HS", "AS", "HST", "AST", "HF", "AF", "HC", "AC", "HY", "AY", "HR", "AR", "HxG", "AxG"]
CUP_FIELDS = ["Id", "Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HTHG", "HTAG",
              "HS", "AS", "HST", "AST", "HC", "AC", "HY", "AY", "HR", "AR", "Status",
              "HomeElo", "AwayElo", "PH", "PD", "PA", "POver25",
              "Stage", "Leg", "AggHome", "AggAway", "Advance", "Note", "Neutral", "ET", "RegHG", "RegAG", "Pv",
              "HomeId", "AwayId", "Mk", "Mk12", "Pk"]


def season_code(y):
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def season_start(d):
    return d.year if d.month >= 7 else d.year - 1


def nat_season(code, iso):
    """Milli takım maçının bizim sezonu (başlangıç yılı): tarihe göre; yaz turnuvasının Temmuz maçları önceki sezonda."""
    d = datetime.fromisoformat(iso).astimezone(LONDON).date()
    y = season_start(d)
    return y - 1 if code in TOURNAMENTS and d.month == 7 else y


def folder_of(code):
    return "euro" if code in EURO else "national" if code in NATIONAL else "cup"


# ---------------------------------------------------------------- istek katmanı

class Stop(Exception):
    """Hak bitti, hesap kapalı ya da dakika sınırı: bu çalıştırmada başka istek atılmaz."""


class Client:
    def __init__(self, budget, reserve, gap):
        self.key = os.environ.get("APISPORTS_KEY", "")
        self.budget = budget          # bu çalıştırmada en fazla istek
        self.reserve = reserve        # günlük hakkın bu kadarı hep boş bırakılır
        self.gap = gap                # iki istek arası en az saniye
        self.used = 0
        self.remaining = None         # sunucunun bildirdiği günlük kalan hak
        self.paging = {}              # son yanıtın sayfa bilgisi ({"current": 1, "total": 4})
        self._last = 0.0

    def get(self, path, **params):
        if self.used >= self.budget:
            raise Stop(f"çalıştırma bütçesi doldu ({self.budget})")
        if self.remaining is not None and self.remaining <= self.reserve:
            raise Stop(f"günlük hak {self.remaining}, yedek {self.reserve}")
        wait = self.gap - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"x-apisports-key": self.key or "proxy-injected",
                                                   "User-Agent": "santra-data"})
        self._last = time.monotonic()
        self.used += 1
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                rem = r.headers.get("x-ratelimit-requests-remaining")
                minute = r.headers.get("X-RateLimit-Remaining")
                body = json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError) as e:
            # ağ hatası / bozuk yanıt: bu çalıştırmada başka istek atılmaz, alınan veri yine de kaydedilir
            raise Stop(f"istek hatası: {e}") from e
        if rem is not None and rem.lstrip("-").isdigit():
            self.remaining = int(rem)
        if minute is not None and minute.isdigit() and int(minute) <= 1:
            self._last = time.monotonic() + 60 - self.gap  # dakika penceresi boşalsın
        errs = body.get("errors")
        if errs:
            # {"access": "...suspended..."}, {"rateLimit": ...}, {"requests": "...limit..."}, {"plan": "...season..."}
            if isinstance(errs, dict) and "plan" in errs and len(errs) == 1:
                return None   # bu sezon planda yok: atlanır, istek boşa gitmesin diye sonra sorulmaz
            raise Stop(f"API hatası: {errs}")
        self.paging = body.get("paging") or {}
        print(f"  istek {self.used}: {path} {params} -> {body.get('results')} sonuç, kalan {self.remaining}")
        return body.get("response", [])

    def status(self):
        """Günlük kullanım (status isteği kotadan düşmez): (kullanılan, günlük sınır) ya da None."""
        try:
            req = urllib.request.Request(f"{API}/status", headers={"x-apisports-key": self.key or "proxy-injected",
                                                                     "User-Agent": "santra-data"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8")).get("response") or {}
            q = d.get("requests") or {}
            return int(q.get("current")), int(q.get("limit_day"))
        except Exception:  # noqa: BLE001
            return None

    def pages(self, path, **params):
        """Sayfalı uç nokta (odds, players): bütün sayfalar."""
        out = self.get(path, **params)
        if out is None:
            return None
        total = int(self.paging.get("total") or 1)
        for page in range(2, total + 1):
            more = self.get(path, page=page, **params)
            if not more:
                break
            out.extend(more)
        return out


# ---------------------------------------------------------------- kayıt

def store_path(season, code):
    return os.path.join(STORE, season_code(season), f"{code}.jsonl")


def meta_path(season):
    return os.path.join(STORE, season_code(season), "_meta.json")


def load_store(season, code):
    p = store_path(season, code)
    out = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    out[r["id"]] = r
    return out


def save_store(season, code, rows):
    p = store_path(season, code)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for k in sorted(rows):
            f.write(json.dumps(rows[k], ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    os.replace(tmp, p)


def load_meta(season):
    p = meta_path(season)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_meta(season, meta):
    p = meta_path(season)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1, sort_keys=True)


def pair(x):
    x = x or {}
    return [x.get("home"), x.get("away")]


def compact_fixture(f, old=None):
    """Fikstür / ayrıntı yanıtından saklanacak alanlar. Ayrıntı yoksa eski kaydın ayrıntısı korunur."""
    fx, lg, tm, sc = f["fixture"], f["league"], f["teams"], f.get("score") or {}
    r = {
        "id": fx["id"], "d": fx["date"], "st": ((fx.get("status") or {}).get("short") or "").upper(),
        "el": (fx.get("status") or {}).get("elapsed"),
        "r": lg.get("round", ""),
        "h": [tm["home"]["id"], tm["home"]["name"]], "a": [tm["away"]["id"], tm["away"]["name"]],
        "w": [tm["home"].get("winner"), tm["away"].get("winner")],
        "g": pair(f.get("goals")), "ht": pair(sc.get("halftime")), "ft": pair(sc.get("fulltime")),
        "et": pair(sc.get("extratime")), "pen": pair(sc.get("penalty")),
        "ven": ((fx.get("venue") or {}).get("id")),
        "vn": ((fx.get("venue") or {}).get("name")),
        "vc": ((fx.get("venue") or {}).get("city")),
        "ref": fx.get("referee"),
    }
    if lg.get("id") in NAT_IDS:
        r["ls"] = lg.get("season")   # API sezonu (milli takımlarda bizim sezondan farklı: grup ve oran istekleri için)
    if "statistics" in f or "events" in f or "lineups" in f:
        r["det"] = compact_detail(f)
    elif old and "det" in old:
        r["det"] = old["det"]
        if old.get("fin"):
            r["fin"] = True
    return r


STAT_KEYS = {"Total Shots": "sh", "Shots on Goal": "sot", "Corner Kicks": "co", "Fouls": "fo",
             "Yellow Cards": "yc", "Red Cards": "rc", "expected_goals": "xg", "Ball Possession": "pos",
             "Offsides": "off", "Goalkeeper Saves": "sav", "Total passes": "pas",
             "Shots off Goal": "sof", "Blocked Shots": "bsh", "Shots insidebox": "sib", "Shots outsidebox": "sob",
             "Passes accurate": "pac", "Passes %": "pp", "goals_prevented": "gp"}


def num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip().rstrip("%")
    try:
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            return None


def compact_detail(f):
    stats = {}
    for t in f.get("statistics") or []:
        tid = (t.get("team") or {}).get("id")
        stats[str(tid)] = {STAT_KEYS[s["type"]]: num(s.get("value")) for s in t.get("statistics") or []
                           if s.get("type") in STAT_KEYS}
    events = []
    for e in f.get("events") or []:
        t = e.get("time") or {}
        events.append([t.get("elapsed"), t.get("extra"), (e.get("team") or {}).get("id"), e.get("type"), e.get("detail"),
                       (e.get("player") or {}).get("id"), (e.get("player") or {}).get("name"),
                       (e.get("assist") or {}).get("id"), (e.get("assist") or {}).get("name")])
    lineups = []
    for l in f.get("lineups") or []:
        def pl(x):
            p = x.get("player") or {}
            return [p.get("id"), p.get("name"), p.get("number"), p.get("pos"), p.get("grid")]
        lineups.append({"t": (l.get("team") or {}).get("id"), "f": l.get("formation"),
                        "c": [(l.get("coach") or {}).get("id"), (l.get("coach") or {}).get("name")],
                        "xi": [pl(x) for x in l.get("startXI") or []], "sub": [pl(x) for x in l.get("substitutes") or []]})
    det = {"s": stats, "ev": events, "lu": lineups, "v": DET_VER}
    if "players" in f:
        det["pl"] = compact_players(f)
    return det


def _rating(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, 2) if math.isfinite(x) and 0 < x <= 10 else None


PL_FIELDS = 15   # compact_players satır uzunluğu (13: eski, 14: maç puanı, 15: ayrıntılı istatistik)
# ayrıntı kaydının sürümü: 2 = bütün takım istatistikleri + ayrıntılı oyuncu istatistikleri (süren sezonda bir kez yeniden istenir)
DET_VER = 2


def _detail_stats(st):
    """Oyuncunun maç içi ayrıntılı istatistikleri (maç sayfasında oyuncuya dokununca):
    [pas, kilit pas, isabetli pas, top kapma, şut engelleme, pas arası, ikili mücadele, kazanılan ikili, çalım denemesi,
     başarılı çalım, geçilme, maruz kalınan faul, yapılan faul, ofsayt, kazandırdığı penaltı, yaptırdığı penaltı,
     penaltı golü, kaçan penaltı, kurtarılan penaltı, kaptan]"""
    def n(v):
        return num(v)
    ps, tk, du, dr, fo, pe = (st.get(k) or {} for k in ("passes", "tackles", "duels", "dribbles", "fouls", "penalty"))
    g = st.get("games") or {}
    return [n(ps.get("total")), n(ps.get("key")), n(ps.get("accuracy")), n(tk.get("total")), n(tk.get("blocks")),
            n(tk.get("interceptions")), n(du.get("total")), n(du.get("won")), n(dr.get("attempts")), n(dr.get("success")),
            n(dr.get("past")), n(fo.get("drawn")), n(fo.get("committed")), n(st.get("offsides")), n(pe.get("won")),
            n(pe.get("commited") if "commited" in pe else pe.get("committed")), n(pe.get("scored")), n(pe.get("missed")),
            n(pe.get("saved")), 1 if g.get("captain") else 0]


def compact_players(f):
    """Maçtaki oyuncu istatistikleri: takım kimliği -> [[kimlik, ad, dakika, mevki, yedek mi, gol, asist, şut,
    isabetli şut, kurtarış, yenilen gol, sarı, kırmızı, maç puanı], ...]. Yalnızca sahaya çıkanlar.
    Maç puanı: API-Football'un oyuncuya verdiği 0-10 performans puanı (form grafiği; kısa süre oynayana verilmeyebilir)."""
    out = {}
    for t in f.get("players") or []:
        tid = (t.get("team") or {}).get("id")
        rows = []
        for x in t.get("players") or []:
            p = x.get("player") or {}
            st = (x.get("statistics") or [{}])[0] or {}
            g = st.get("games") or {}
            mins = g.get("minutes")
            if not mins:
                continue
            gl = st.get("goals") or {}
            sh = st.get("shots") or {}
            cd = st.get("cards") or {}
            rows.append([p.get("id"), p.get("name"), mins, g.get("position"), 1 if g.get("substitute") else 0,
                         gl.get("total") or 0, gl.get("assists") or 0, sh.get("total") or 0, sh.get("on") or 0,
                         gl.get("saves") or 0, gl.get("conceded") or 0, cd.get("yellow") or 0, cd.get("red") or 0,
                         _rating(g.get("rating")), _detail_stats(st)])
        out[str(tid)] = rows
    return out


def kickoff(r):
    return datetime.fromisoformat(r["d"])


def needs_detail(r, now, code, cur_season=False):
    """Ayrıntısı alınacak maç: bitmiş ama ayrıntısı kesinleşmemiş, kullandığımız bir turda. Süren sezonda oyuncu
    istatistikleri (oyuncu sayfaları için) olmadan donmuş maç bir kez daha istenir."""
    if r["st"] not in FINISHED:
        return False
    if r.get("fin") and not (cur_season and _players_stale(r)):
        return False
    stg = stage_of(code, r["r"])
    return stg is not None and not stg.startswith("?")


def _players_stale(r):
    """Süren sezonda oyuncu istatistikleri eksik ya da maç puanı eklenmeden önce alınmış (bir kez yeniden istenir)"""
    det = r.get("det") or {"pl": {}}
    if "pl" not in det or det.get("v", 1) < DET_VER:
        return True
    return any(len(row) < PL_FIELDS for rows in det["pl"].values() for row in rows)


def finalize(r, now):
    """Ayrıntı geldikten sonra: istatistik varsa ya da bekleme süresi dolduysa maç donar."""
    if r["st"] in FINISHED and "det" in r and (r["det"]["s"] or now - kickoff(r) > STATS_GRACE):
        r["fin"] = True


# ---------------------------------------------------------------- güncelleme

def update(client, seasons, comps, today, log):
    now = datetime.now(timezone.utc)
    cur = season_start(today)
    stores = {(s, c): load_store(s, c) for s in seasons for c in comps}
    metas = {s: load_meta(s) for s in seasons}
    dirty = set()

    def merge(s, code, items):
        st = stores[(s, code)]
        for f in items:
            old = st.get(f["fixture"]["id"])
            new = compact_fixture(f, old)
            if old != new:
                st[new["id"]] = new
                dirty.add((s, code))

    try:
        _steps(client, seasons, comps, today, now, cur, stores, metas, dirty, merge, log)
    except Stop as e:
        log.append(f"durdu: {e}")
    return stores, metas, dirty


def _steps(client, seasons, comps, today, now, cur, stores, metas, dirty, merge, log):
    # 1) sezon listeleri: biten sezonda yalnız bir kez (tamamlanana dek), süren sezonda günde bir
    for s in seasons:
        for code in comps:
            if code in NATIONAL:
                continue
            m = metas[s].setdefault(code, {})
            if m.get("noplan") or m.get("complete"):
                continue
            last = m.get("listed")
            if last and now - datetime.fromisoformat(last) < timedelta(hours=20):
                continue
            items = client.get("fixtures", league=ALL[code], season=s, timezone="Europe/London")
            if items is None:
                m["noplan"] = True   # ücretsiz plan bu sezonu vermiyor: ücretli plana geçince elle silinir
                log.append(f"{code} {s}: planda yok")
                continue
            merge(s, code, items)
            m["listed"] = now.isoformat(timespec="seconds")
            rows = stores[(s, code)].values()
            if s < cur and rows and all(r["st"] in FINISHED | DEAD for r in rows):
                m["complete"] = True

    # 1b) milli takım yarışmaları: API sezonu başına bir liste, maçlar tarihlerine göre bizim sezonlara
    nat_lists(client, seasons, comps, now, metas[max(seasons)], stores, merge, log)
    if any(c in NATIONAL for c in comps):
        nat_standings(client, comps, stores, now, log)

    # 2) süren sezonda bugünün ve dünün maçları (tarih başına 1 istek, bütün ligler): liste günde birken skorlar taze
    if cur in seasons:
        ids = {ALL[c]: c for c in comps}
        rel = nat_relevant(stores) if "FRI" in comps else set()
        for d in (today - timedelta(days=1), today):
            items = client.get("fixtures", date=d.isoformat(), timezone="Europe/London")
            if items is None:
                break
            mine = {}
            for f in items:
                code = ids.get(f["league"]["id"])
                if not code:
                    continue
                if code in NATIONAL:
                    if nat_season(code, f["fixture"]["date"]) == cur and (code != "FRI" or friendly_ok(f, rel)):
                        mine.setdefault(code, []).append(f)
                elif f["league"].get("season") == cur:
                    mine.setdefault(code, []).append(f)
            for code, fs in mine.items():
                merge(cur, code, fs)

    if "TKF" in comps:
        for s in seasons:
            fetch_tkf_groups(client, s, list(stores[(s, "TKF")].values()))
    if getattr(client, "lists_only", False):
        return
    # 3) ayrıntılar: 20'li paketler, en yeni maçlar önce (süren sezon kullanıcıya en yakın olan)
    todo = []
    for (s, code), st in stores.items():
        for r in st.values():
            if needs_detail(r, now, code, s == cur):
                todo.append((kickoff(r), s, code, r["id"]))
    todo.sort(reverse=True)
    where = {fid: (s, code) for _, s, code, fid in todo}
    for i in range(0, len(todo), 20):
        chunk = [fid for _, _, _, fid in todo[i:i + 20]]
        items = client.get("fixtures", ids="-".join(map(str, chunk)), timezone="Europe/London")
        if items is None:
            break
        got = set()
        for f in items:
            fid = f["fixture"]["id"]
            if fid not in where:
                continue
            s, code = where[fid]
            st = stores[(s, code)]
            new = compact_fixture(f, st.get(fid))
            finalize(new, now)
            st[fid] = new
            got.add(fid)
            dirty.add((s, code))
        # yanıtta gelmeyen maç (silinmiş) sonsuza dek istenmesin
        for fid in chunk:
            if fid not in got:
                s, code = where[fid]
                stores[(s, code)][fid]["fin"] = True
                dirty.add((s, code))
        # ara kayıt: iş yarıda kesilse de alınan veri kaybolmasın (istek boşa gitmesin)
        if (i // 20) % 10 == 9:
            for key in list(dirty):
                save_store(*key, stores[key])

    if cur in seasons and getattr(client, "extras", False):
        extras(client, cur, [c for c in comps], stores, now, log)


# ---------------------------------------------------------------- milli takımlar

def nat_relevant(stores):
    """Hazırlık maçlarından saklananlar: en az bir tarafı resmi milli turnuvalarımızda (Uluslar Ligi, elemeler,
    Avrupa Şampiyonası, Dünya Kupası) oynamış takım olanlar. Dünyadaki bütün hazırlık maçları (yılda ~900) alınmaz."""
    out = set()
    seen = set()
    for (s, code), st in stores.items():
        if code in NATIONAL and code != "FRI":
            seen.add((s, code))
            for r in st.values():
                out.update((r["h"][0], r["a"][0]))
    # kayıtta olup bu çalışmada yüklenmeyen sezonlar da sayılır (yalnızca --comps FRI ile çalıştırılsa da süzgeç aynı)
    for sc in sorted(os.listdir(STORE)) if os.path.isdir(STORE) else []:
        if not (len(sc) == 4 and sc.isdigit()):
            continue
        y = 2000 + int(sc[:2])
        for code in NATIONAL:
            if code == "FRI" or (y, code) in seen:
                continue
            for r in load_store(y, code).values():
                out.update((r["h"][0], r["a"][0]))
    return out


def friendly_ok(f, rel):
    """İki taraf da milli takım (kulüp, B takımı ve FIFA dışı karmalar değil) ve en az biri turnuvalarımızdan"""
    import national_names
    tm = f.get("teams")
    sides = [(tm["home"]["id"], tm["home"]["name"]), (tm["away"]["id"], tm["away"]["name"])] if tm else [f["h"], f["a"]]
    return all(national_names.is_national(n) for _, n in sides) and any(t in rel for t, _ in sides)


def nat_lists(client, seasons, comps, now, meta, stores, merge, log):
    """Milli yarışmaların fikstür listeleri. API sezonları /leagues'ten (haftada bir istek); bizim sezonlarımızla
    örtüşen her API sezonunun listesi bir istekte gelir (süren sezon günde bir, biten sezon tamamlanana dek bir kez)."""
    codes = [c for c in comps if c in NATIONAL]
    if not codes:
        return
    lo, hi = date(min(seasons), 7, 1), date(max(seasons) + 1, 7, 31)
    nm = meta.setdefault("_national", {})
    # hazırlık maçları en sonda: süzgeç öbür yarışmaların takımlarına bakar
    for code in sorted(codes, key=lambda c: c == "FRI"):
        m = nm.setdefault(code, {})
        if not m.get("seasons") or now - datetime.fromisoformat(m["seasons_t"]) > timedelta(days=7):
            resp = client.get("leagues", id=NATIONAL[code])
            if resp:
                m["seasons"] = [[x["year"], x["start"], x["end"]] for x in resp[0].get("seasons") or []]
                m["seasons_t"] = now.isoformat(timespec="seconds")
        rel = nat_relevant(stores) if code == "FRI" else None
        for y, st, en in m.get("seasons") or []:
            if date.fromisoformat(en) < lo or date.fromisoformat(st) > hi:
                continue
            a = m.setdefault("api", {}).setdefault(str(y), {})
            if a.get("complete"):
                continue
            if a.get("listed") and now - datetime.fromisoformat(a["listed"]) < timedelta(hours=20):
                continue
            items = client.get("fixtures", league=NATIONAL[code], season=y, timezone="Europe/London")
            if items is None:
                log.append(f"{code} {y}: planda yok")
                continue
            by = {}
            for f in items:
                if rel is not None and not friendly_ok(f, rel):
                    continue
                sy = nat_season(code, f["fixture"]["date"])
                if (sy, code) in stores:
                    by.setdefault(sy, []).append(f)
            for sy, fs in by.items():
                merge(sy, code, fs)
            a["listed"] = now.isoformat(timespec="seconds")
            if items and date.fromisoformat(en) < now.date() - timedelta(days=7) and \
                    all(((f["fixture"].get("status") or {}).get("short") or "").upper() in FINISHED | DEAD for f in items):
                a["complete"] = True


NAT_STAND = os.path.join(STORE, "_national_standings.json")


_NAT_STAND_CACHE = {}


def nat_stand_load():
    if "d" not in _NAT_STAND_CACHE:
        d = {}
        if os.path.exists(NAT_STAND):
            with open(NAT_STAND, encoding="utf-8") as f:
                d = json.load(f)
        _NAT_STAND_CACHE["d"] = d
    return _NAT_STAND_CACHE["d"]


def nat_standings(client, comps, stores, now, log):
    """Milli turnuvaların grup tabloları ("KOD:API sezonu" -> tablolar). Grup aşaması olan her API sezonu için bir kez;
    grup maçları sürerken (ya da 3 günden yeni sonuç varken) 6 saatte bir yenilenir."""
    data = dict(nat_stand_load())
    want = {}
    for (s, code), st in stores.items():
        if code not in NATIONAL or code == "FRI":
            continue
        for r in st.values():
            if r.get("ls") is not None and stage_of(code, r["r"]) == "group-stage":
                want.setdefault(f"{code}:{r['ls']}", []).append(r)
    changed = False
    for key, rows in sorted(want.items()):
        code, y = key.split(":")
        old = data.get(key)
        last = datetime.fromisoformat(old["t"]) if old and old.get("t") else None
        active = any(r["st"] not in FINISHED | DEAD or now - kickoff(r) < timedelta(days=3) for r in rows)
        if last and (not active or now - last < timedelta(hours=6)):
            continue
        try:
            resp = client.get("standings", league=NATIONAL[code], season=int(y))
        except Stop:
            _save_nat_stand(data) if changed else None
            raise
        if resp is None:
            continue
        tables = []
        for lg in resp:
            for table in (lg.get("league") or {}).get("standings") or []:
                tables.append([[t.get("rank"), t["team"]["id"], t["team"]["name"], (t.get("all") or {}).get("played"),
                                (t.get("all") or {}).get("win"), (t.get("all") or {}).get("draw"),
                                (t.get("all") or {}).get("lose"), ((t.get("all") or {}).get("goals") or {}).get("for"),
                                ((t.get("all") or {}).get("goals") or {}).get("against"), t.get("points"),
                                t.get("description") or "", t.get("group") or ""] for t in table])
        data[key] = {"t": now.isoformat(timespec="seconds"), "tables": tables}
        changed = True
    if changed:
        _save_nat_stand(data)


def _save_nat_stand(data):
    os.makedirs(os.path.dirname(NAT_STAND), exist_ok=True)
    with open(NAT_STAND + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(NAT_STAND + ".tmp", NAT_STAND)
    _NAT_STAND_CACHE.clear()


def nat_group_code(name):
    """API grup adı -> tur kodu: "Group A" -> group-a, "League B - Group C" -> group-b-c; harfsiz tablo (ör. Dünya
    Kupası'ndaki üçüncüler sıralaması) None."""
    lo = (name or "").strip().lower()
    m = re.match(r"league\s+([a-d])[\s,-]*group\s+([a-l]|\d)\b", lo)
    if m:
        return f"group-{m.group(1)}-{m.group(2)}"
    m = re.match(r"group\s+([a-l]|\d)$", lo)
    if m:
        return f"group-{m.group(1)}"
    return None


def nat_groups(code, ls):
    """takım kimliği -> grup kodu (o API sezonunun resmi tablolarından)"""
    out = {}
    for table in (nat_stand_load().get(f"{code}:{ls}") or {}).get("tables") or []:
        for row in table:
            g = nat_group_code(row[11])
            if g:
                out[row[1]] = g
    return out


def nat_stage(code, rnd):
    """Milli turnuva tur adı -> tur kodu."""
    lo = rnd.strip().lower()
    if code == "FRI" or lo.startswith("friendl"):
        return "friendly"
    if re.match(r"^(league [a-d]|group stage|group [a-l]|qualifying round)\s*-\s*\d+$", lo) or lo == "group stage":
        return "group-stage"
    if lo.startswith("quarter-finals"):
        return "quarterfinals"   # Uluslar Ligi: "Quarter-finals - League A"
    if "play-off" in lo or "playoff" in lo or "play off" in lo or "play-out" in lo:
        if "semi" in lo:
            return "playoff-semifinals"
        if lo.endswith("final"):
            return "playoff-final"
        return "playoffs"
    if code in ("WCQ", "ECQ"):
        # elemelerin son aşaması API'de "Semi-finals" / "Final" diye geliyor: play-off yarı finali ve finali
        if lo.startswith("semi"):
            return "playoff-semifinals"
        if lo == "final":
            return "playoff-final"
    if "3rd place" in lo or "third place" in lo:
        return "third-place"
    table = {"round of 32": "round-of-32", "round of 16": "round-of-16", "quarter-finals": "quarterfinals",
             "semi-finals": "semifinals", "final": "final"}
    return table.get(lo, "?" + rnd.strip())


# ---------------------------------------------------------------- süren sezon: oranlar, puan durumu, kadrolar

def side_path(season, name):
    return os.path.join(STORE, season_code(season), f"_{name}.json")


def load_side(season, name):
    p = side_path(season, name)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_side(season, name, obj):
    p = side_path(season, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, p)


def _avg(xs):
    # bozuk değerler (sonsuz, NaN, 1 ve altı) ortalamaya girmez
    xs = [x for x in xs if x and math.isfinite(x) and 1.0 < x < 1000]
    return round(sum(xs) / len(xs), 2) if xs else None


def summarize_odds(item, teams=None, season=None):
    """Bir maçın bütün bahis şirketlerinin oranları -> football-data sütunları (ortalama ve Bet365).
    Asya handikabı: iki tarafın oranı birbirine en yakın çizgi (football-data'daki AHh gibi, ev sahibine göre)."""
    h, d, a, o, u = [], [], [], [], []
    b365 = {}
    ah = {}
    for b in item.get("bookmakers") or []:
        is365 = b.get("id") == 8
        for bt in b.get("bets") or []:
            vals = {}
            for v in bt.get("values") or []:
                try:
                    vals[str(v.get("value"))] = float(v.get("odd"))
                except (TypeError, ValueError):
                    pass
            if bt.get("id") == 1 and all(k in vals for k in ("Home", "Draw", "Away")):
                h.append(vals["Home"]); d.append(vals["Draw"]); a.append(vals["Away"])
                if is365:
                    b365.update({"B365H": vals["Home"], "B365D": vals["Draw"], "B365A": vals["Away"]})
            elif bt.get("id") == 5 and "Over 2.5" in vals and "Under 2.5" in vals:
                o.append(vals["Over 2.5"]); u.append(vals["Under 2.5"])
                if is365:
                    b365.update({"B365>2.5": vals["Over 2.5"], "B365<2.5": vals["Under 2.5"]})
            elif bt.get("id") == 4:
                lines = {}
                for k, x in vals.items():
                    m = re.match(r"(Home|Away)\s*([+-]?\d+(?:\.\d+)?)$", k)
                    if m:
                        lines.setdefault(float(m.group(2)), {})[m.group(1)] = x
                for ln, sd in lines.items():
                    if "Home" in sd and "Away" in sd:
                        e = ah.setdefault(ln, {"h": [], "a": [], "b365": None})
                        e["h"].append(sd["Home"]); e["a"].append(sd["Away"])
                        if is365:
                            e["b365"] = (sd["Home"], sd["Away"])
    out = {"AvgH": _avg(h), "AvgD": _avg(d), "AvgA": _avg(a), "Avg>2.5": _avg(o), "Avg<2.5": _avg(u)}
    out.update(b365)
    cands = [(abs(_avg(e["h"]) - _avg(e["a"])), -len(e["h"]), ln, e) for ln, e in ah.items()
             if len(e["h"]) >= 2 and _avg(e["h"]) and _avg(e["a"])]
    if cands:
        _, _, ln, e = min(cands)
        out.update({"AHh": ln, "AvgAHH": _avg(e["h"]), "AvgAHA": _avg(e["a"])})
        if e["b365"]:
            out.update({"B365AHH": e["b365"][0], "B365AHA": e["b365"][1]})
    mk = market_book(item, teams, season)
    if mk:
        out["Mk"] = mk
    # hep yazılır (boş da olsa): Pk'si olmayan eski kayıt beklemeden yeniden istenir (extras legacy)
    out["Pk"] = pick_book(item, teams, season)
    out = {k: v for k, v in out.items() if v is not None}
    out["t"] = item.get("update")
    return out


def keep_matchday(prev, o, ko, now):
    """Maç günü oranı: maça 12 saatten az kala alınan ilk tam oran defteri ("Mk12", alındığı an "t12") saklanır ve
    sonraki yenilemelerde korunur; "Mk" son oranı tutar. Oranlar 6 saatte bir yenilendiği için maçtan 6-12 saat önceki
    defter olur. Maç günü oranından son orana kayma ve emin tahmin koşulunun maç günü oranıyla ölçümü için."""
    if prev and prev.get("Mk12"):
        o["Mk12"], o["t12"] = prev["Mk12"], prev.get("t12")
    elif o.get("Mk") and ko - now <= timedelta(hours=12):
        o["Mk12"], o["t12"] = o["Mk"], now.isoformat(timespec="seconds")


# Motorun piyasa beklentisi ve öneri süzgeci için bütün pazarlar tek sütunda ("Mk"): "kod=ortalama oran" boşlukla ayrılır.
# Yalnızca motorun önerebildiği seçenekler saklanır; oranı olmayan seçenek motor tarafından hiç hesaplanmaz.
#   1 X 2 | O2.5 U2.5 (toplam gol) | HO1.5 HU1.5 / AO.. AU.. (ev / deplasman golü) | BY BN (KG Var / Yok)
#   1Y 1N XY XN 2Y 2N (MS & KG) | 1O2.5 1U2.5 XO.. 2U.. (MS & Alt/Üst) | YO2.5 YU2.5 NO2.5 NU2.5 (KG & Alt/Üst)
#   CO9.5 CU9.5 (toplam korner) | C1 C2 (daha çok korner) | KO4.5 KU4.5 (toplam kart)
_RES = {"Home": "1", "Draw": "X", "Away": "2"}
_OU = re.compile(r"(Over|Under)\s+(\d+\.5)$")


def _book_keys(bid, value):
    """Bir bahis seçeneğinin motor kodu (bilinmeyen / gereksiz seçenek: None)."""
    v = str(value).strip()
    if bid == 1:
        return _RES.get(v)
    if bid in (5, 16, 17, 45, 80):
        m = _OU.match(v)
        if not m:
            return None
        pre = {5: "", 16: "H", 17: "A", 45: "C", 80: "K"}[bid]
        return f"{pre}{m.group(1)[0]}{m.group(2)}"
    if bid == 8:
        return {"Yes": "BY", "No": "BN"}.get(v)
    if bid == 24:
        r, _, b = v.partition("/")
        return f"{_RES[r]}{b[0]}" if r in _RES and b in ("Yes", "No") else None
    if bid == 25:
        r, _, t = v.partition("/")
        m = _OU.match(t)
        return f"{_RES[r]}{m.group(1)[0]}{m.group(2)}" if r in _RES and m else None
    if bid == 49:
        m = re.match(r"([ou])/(yes|no)\s+(\d+\.5)$", v)
        return f"{'Y' if m.group(2) == 'yes' else 'N'}{m.group(1).upper()}{m.group(3)}" if m else None
    if bid == 55:
        return {"Home": "C1", "Away": "C2"}.get(v)
    # özel pazarlar (sürpriz tahmin adayları): maçta kırmızı kart, geriden gelip kazanma
    if bid == 86:
        return {"Yes": "RY", "No": "RN"}.get(v)
    if bid in (124, 129):
        return {"Yes": "W1" if bid == 124 else "W2"}.get(v)
    return None


def _norm_tokens(s):
    """Ad karşılaştırması için: aksanlar ve noktalama atılır, küçük harf (Türkçe ı/İ dahil)"""
    s = str(s or "").replace("ı", "i").replace("İ", "I").replace("ø", "o").replace("Ø", "O").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return [t for t in re.split(r"[^a-z]+", s.replace(".", ". ")) if t] , s


_TEAM_PLAYERS = {}


def team_players(season, team):
    """Takımın oyuncuları [(kimlik, [tam ad, kısa ad])]: data/players/<sezon>/team/<API kimliği>.json (herkese açık)"""
    key = (str(season), str(team))
    if key not in _TEAM_PLAYERS:
        out = []
        path = os.path.join(ROOT, "data", "players", str(season), "team", f"{team}.json")
        try:
            with open(path, encoding="utf-8") as f:
                for p in json.load(f).get("players") or []:
                    if p.get("id"):
                        out.append((str(p["id"]), [x for x in (p.get("name"), p.get("short")) if x]))
        except (OSError, ValueError):
            pass
        _TEAM_PLAYERS[key] = out
    return _TEAM_PLAYERS[key]


def _name_match(bet, known, loose=False):
    """Bahis şirketinin adı ("Levi Colwill") bilinen adla ("Levi Samuels Colwill", "L. Colwill", "Pedri") aynı kişi mi.
    Sıkı: aynı ad; ya da ilk sözcük aynı ve bütün sözcükler sırayla geçiyor; ya da baş harf + soyad.
    Gevşek ([loose]): soyadı geçiyor ve ilk harf tutuyor ("Danny Welbeck" = "Daniel ... Welbeck")."""
    b, _ = _norm_tokens(bet)
    raw = str(known or "").strip()
    p, _ = _norm_tokens(raw)
    if not b or not p:
        return False
    if re.match(r"^\w{1,2}\.\s", raw, re.UNICODE):
        rest = p[1:]
        return bool(rest) and b[0][0] == p[0][0] and len(b) > len(rest) and b[-len(rest):] == rest
    if b == p:
        return True
    if loose:
        return len(b) >= 2 and b[-1] in p[1:] and b[0][0] == p[0][0]
    if len(b) < 2 or b[0] != p[0]:
        return False
    it = iter(p)
    return all(t in it for t in b)


def scorer_ids(names, teams, season):
    """Gol atar pazarındaki adlar → oyuncu kimliği; yalnızca maçın iki takımının oyuncularında, tek eşleşme varsa
    (önce sıkı kural, eşleşme yoksa gevşek kural)"""
    pool = [x for t in teams for x in team_players(season, t)]
    out = {}
    for n in names:
        for loose in (False, True):
            hits = {pid for pid, known in pool if any(_name_match(n, k, loose) for k in known)}
            if hits:
                if len(hits) == 1:
                    out[n] = hits.pop()
                break
    return out


# motorun kullandığı çizgiler (Simulator ile aynı); 1,30 ve altındaki oranlar hiçbir zaman önerilmediği için saklanmaz
# (piyasa uydurmasında gereken ana pazarlar hariç)
_LINES = {"": (0.5, 4.5), "H": (0.5, 2.5), "A": (0.5, 2.5), "C": (5.5, 13.5), "K": (1.5, 7.5),
          "1": (1.5, 2.5), "X": (1.5, 2.5), "2": (1.5, 2.5), "Y": (2.5, 2.5), "N": (2.5, 2.5)}
_FIT = {"1", "X", "2", "O2.5", "U2.5", "BY", "BN"}
MIN_BOOK_ODD = 1.30


def _keep(k, x):
    if k in _FIT:
        return True
    if x <= MIN_BOOK_ODD:
        return False
    m = re.match(r"([HACK12XYN]?)[OU](\d+\.5)$", k)
    if m:
        lo, hi = _LINES[m.group(1)]
        return lo <= float(m.group(2)) <= hi
    return True


# gol atar (92): oranı bundan yüksek oyuncular saklanmaz (olasılığı ~%10'un altında, sürpriz olamaz)
MAX_SCORER_ODD = 10.0


def market_book(item, teams=None, season=None):
    """Bütün pazarların ortalama oranları ("kod=oran" boşlukla). [teams] (ev, deplasman API kimliği) ve [season]
    verilirse oyuncu gol atar oranları da "G<oyuncu kimliği>" koduyla eklenir (ad dizinle eşleşmezse atlanır)."""
    acc = {}
    for b in item.get("bookmakers") or []:
        for bt in b.get("bets") or []:
            bid = bt.get("id")
            if bid == 92 and teams and season:
                vals = [v for v in bt.get("values") or [] if v.get("value")]
                ids = scorer_ids([v["value"] for v in vals], teams, season)
                seen = set()
                for v in vals:
                    pid = ids.get(v["value"])
                    try:
                        x = float(v.get("odd"))
                    except (TypeError, ValueError):
                        continue
                    if pid and pid not in seen and math.isfinite(x) and MIN_BOOK_ODD < x <= MAX_SCORER_ODD:
                        seen.add(pid)
                        acc.setdefault("G" + pid, []).append(x)
                continue
            if bid not in (1, 5, 8, 16, 17, 24, 25, 45, 49, 55, 80, 86, 124, 129):
                continue
            seen = set()
            for v in bt.get("values") or []:
                k = _book_keys(bid, v.get("value"))
                if not k or k in seen:
                    continue
                try:
                    x = float(v.get("odd"))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(x) and 1.0 < x < 1000:
                    seen.add(k)
                    acc.setdefault(k, []).append(x)
    return " ".join(f"{k}={_avg(xs):g}" for k, xs in sorted(acc.items()) if _avg(xs) and _keep(k, _avg(xs)))


# Forumda paylaşılabilen tahminler ("Pk"): maçta oranı açılmış seçeneklerin kodları (uygulama data/ForumPick.kt, site pick.js,
# sunucu forum_v59.sql ile aynı kodlar), boşlukla. Oranı açılmamış seçenek seçicide gösterilmez (kullanıcı kuralı); ek istek
# yok, aynı oran yanıtından. Katalogda olmayan çizgi / sayı yazılsa da istemci göstermez. Sonucu resmi veriden kesin
# hesaplanamayan pazarlar (Asya handikabı, gol yöntemi, korner dakikaları, ilk yarı kornerleri, oyuncu tekli / üçlü …) yok.
_PK_RES = {"Home": "1", "Draw": "X", "Away": "2"}
_PK_DC = {"Home/Draw": "1X", "Home/Away": "12", "Draw/Away": "X2"}
_PK_YN = {"Yes": "1", "No": "0"}
_PK_HALF = {"1st Half": "1", "Draw": "X", "2nd Half": "2"}
# alt / üst: bahis -> kod öneki
_PK_OU = {5: "", 50: "", 6: "I", 72: "I", 26: "2", 16: "E", 17: "D", 105: "IE", 106: "ID", 107: "2E", 108: "2D",
          45: "C", 57: "EC", 58: "DC", 80: "K", 82: "EK", 83: "DK", 150: "ESK", 151: "DSK",
          211: "ST", 221: "EST", 220: "DST", 87: "SO", 88: "ESO", 243: "ESO", 89: "DSO", 244: "DSO",
          173: "FL", 171: "EFL", 170: "DFL", 164: "OF", 167: "EOF", 168: "DOF", 315: "SV", 318: "ESV", 319: "DSV"}
# 1 X 2: bahis -> kod öneki
_PK_1X2 = {1: "", 13: "IY.", 3: "2Y.", 55: "CR.", 158: "SKR.", 340: "STR.", 176: "SOR.", 175: "FLR.", 165: "OFR.", 316: "SVR.",
           54: "D10.", 136: "D15.", 139: "D30.", 137: "D60.", 138: "D75."}
_PK_DC2 = {12: "", 20: "IYC.", 33: "2YC.", 339: "CRC."}
# evet / hayır: bahis -> kod öneki (+ "1" / "0")
_PK_YESNO = {34: "IKG.", 35: "2KG.", 110: "SD.", 113: "KGY.", 184: "IYG.", 111: "TYG.E", 112: "TYG.D", 59: "OG.", 86: "KK.",
             163: "PN.", 252: "KKG.", 300: "KK2.", 37: "HY.E", 53: "HY.D", 29: "GY.E", 30: "GY.D", 27: "KS.E", 28: "KS.D",
             122: "YK.E", 123: "YK.D"}
# takım seçenekli (Home / Away): bahis -> (ev kodu, deplasman kodu)
_PK_SIDE = {2: ("DNB.1", "DNB.2"), 109: ("IDNB.1", "IDNB.2"), 182: ("2DNB.1", "2DNB.2"), 39: ("YK.E1", "YK.D1"),
            36: ("GY.E1", "GY.D1"), 32: ("HY.E1", "HY.D1"), 48: ("TYG.E1", "TYG.D1"), 99: ("PNG.E", "PNG.D"),
            100: ("PNK.E", "PNK.D"), 222: ("GB.E", "GB.D")}
# ilk / son gol, ilk kart (Home / No goal / Away)
_PK_FIRST = {14: "IG.", 15: "SG.", 185: "IIG.", 250: "IK."}
_PK_HALFMOST = {11: "CY.", 192: "ECY.", 193: "DCY."}
_PK_ODD = {21: "", 22: "I", 63: "2", 23: "E", 60: "D", 338: "C"}
_PK_EXACT = {38: "TG", 46: "ITG", 42: "2TG", 40: "ETG", 41: "DTG"}
_PK_SCORE_BETS = {10: ("S", 9), 31: ("IS", 5), 62: ("2S", 5)}
# handikaplı sonuç: sayı ev sahibinin çizgisi ("Home -1" = ev 1 gol geriden başlar = İddaa (0:1) 1)
_PK_HC = {9: ("HC", 4), 18: ("IHC", 3), 181: ("2HC", 2), 239: ("CHC", 3), 79: ("KHC", 2)}
# oyuncu pazarları: bahis -> (tür, eşikli mi)
_PK_PLAYER = {92: ("G", False), 218: ("G", False), 231: ("G", False), 350: ("K", False),
              93: ("PF", False), 219: ("PF", False), 232: ("PF", False), 94: ("PL", False), 226: ("PL", False), 233: ("PL", False),
              354: ("PA", False), 255: ("PA", False), 256: ("PA", False), 257: ("PB", False), 258: ("PB", False), 259: ("PB", False),
              240: ("PS", True), 241: ("PS", True), 242: ("PT", True), 264: ("PT", True), 269: ("PT", True), 275: ("PT", True),
              266: ("PU", True), 271: ("PU", True), 277: ("PU", True), 267: ("PV", True), 268: ("PV", True), 274: ("PV", True)}
_PK_SCORE = re.compile(r"(\d+):(\d+)$")
_PK_LINE = re.compile(r"(Home|Draw|Away)\s*([+-])(\d)$")
_PK_PN = re.compile(r"(.+?)\s+-\s+(\d+)$")


def _pick_codes(bid, v, raw):
    """Bir bahis seçeneğinin forum tahmini kodları ([raw]: aynı bahsin bütün seçenekleri, birleşik aralıklar için)"""
    if bid in _PK_OU:
        m = _OU.match(v)
        return [f"{_PK_OU[bid]}{m.group(1)[0]}{m.group(2)}"] if m else []
    if bid in (43, 44):
        return [("E" if bid == 43 else "D") + {"Yes": "O0.5", "No": "U0.5"}.get(v, "")] if v in _PK_YN else []
    if bid in _PK_1X2:
        return [_PK_1X2[bid] + _PK_RES[v]] if v in _PK_RES else []
    if bid in _PK_DC2:
        return [_PK_DC2[bid] + _PK_DC[v]] if v in _PK_DC else []
    if bid == 8:
        return [{"Yes": "BY", "No": "BN"}.get(v)]
    if bid in _PK_YESNO:
        return [_PK_YESNO[bid] + _PK_YN[v]] if v in _PK_YN else []
    if bid in _PK_SIDE:
        return [{"Home": _PK_SIDE[bid][0], "Away": _PK_SIDE[bid][1]}.get(v)]
    if bid in _PK_FIRST:
        return [_PK_FIRST[bid] + {"Home": "1", "Away": "2", "No goal": "0", "Draw": "0"}[v]] if v in ("Home", "Away", "No goal", "Draw") else []
    if bid in _PK_HALFMOST:
        return [_PK_HALFMOST[bid] + _PK_HALF[v]] if v in _PK_HALF else []
    if bid in _PK_ODD:
        return [_PK_ODD[bid] + {"Odd": "TEK", "Even": "CIFT"}[v]] if v in ("Odd", "Even") else []
    if bid == 7:
        a, _, b = v.partition("/")
        return [f"IM.{_PK_RES[a]}{_PK_RES[b]}"] if a in _PK_RES and b in _PK_RES else []
    if bid in _PK_SCORE_BETS:
        pre, top = _PK_SCORE_BETS[bid]
        m = _PK_SCORE.match(v)
        if not m or int(m.group(1)) > top or int(m.group(2)) > top:
            return []
        return [f"{pre}{int(m.group(1))}-{int(m.group(2))}"]
    if bid in _PK_EXACT:
        out = [_PK_EXACT[bid] + v] if v.isdigit() else []
        if bid == 38 and v == raw[0]:
            # kesin gol sayısı: aralığın bütün sayılarının oranı açıksa aralık da açık
            have = set(raw)
            out += [c for c, need in (("TA01", ("0", "1")), ("TA23", ("2", "3")), ("TA45", ("4", "5"))) if all(n in have for n in need)]
            if "6" in have and any(x.startswith("more") for x in have):
                out.append("TA6")
        return out
    if bid == 349:
        return [{"Under 2 goals": "TA01", "2 or 3 goals": "TA23", "Over 3 goals": "TA4"}.get(v)]
    if bid == 186:
        return [{"0-1": "TA01", "2-3": "TA23", "4-5": "TA45", "6+": "TA6"}.get(v.replace(" ", ""))]
    if bid == 47:
        m = re.match(r"([12]) by (\d)(\+?)", v)
        if m:
            side, n = "E" if m.group(1) == "1" else "D", int(m.group(2))
            out = [f"FK.{side}{min(n, 3)}"]
            if n == 3 and not m.group(3):
                out.append(f"FM.{side}3")
            if n >= 4:
                out.append(f"FM.{side}4")
            return out
        return {"Draw": ["FK.0"], "Score Draw": ["SD.1"]}.get(v, [])
    if bid in _PK_HC:
        pre, top = _PK_HC[bid]
        m = _PK_LINE.match(v)
        if not m or not 1 <= int(m.group(3)) <= top:
            return []
        n = m.group(3)
        return [(f"{pre}0{n}" if m.group(2) == "-" else f"{pre}{n}0") + "." + _PK_RES[m.group(1)]]
    if bid == 85:
        m = re.match(r"(Exactly|Over|Under)\s+(\d+)$", v)
        if not m:
            return []
        n = int(m.group(2))
        return [{"Exactly": f"CE{n}", "Over": f"CO{n}.5", "Under": f"CU{n - 1}.5"}[m.group(1)]] if n >= 1 else []
    if bid == 295:
        return [{"Under 6": "CA05", "6 - 8": "CA68", "9 - 11": "CA911", "12 - 14": "CA1214", "Over 14": "CA15"}.get(v)]
    return []


def pick_book(item, teams=None, season=None):
    """Maçta oranı açılmış forum tahmini seçenekleri ("kod kod ..."); oyuncular "G<kimlik>" gol atar, "K<kimlik>" kart görür,
    "PF.<kimlik>" ilk golü atar, "PS2.<kimlik>" 2+ şut … (eşikli pazarda "Ad - N")"""
    out = set()
    players = {}  # (tür, eşik) -> adlar
    for b in item.get("bookmakers") or []:
        for bt in b.get("bets") or []:
            bid = bt.get("id")
            vals = []
            for v in bt.get("values") or []:
                try:
                    x = float(v.get("odd"))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(x) and 1.0 < x < 1000 and v.get("value") is not None:
                    vals.append(str(v.get("value")).strip())
            if not vals:
                continue
            if bid in _PK_PLAYER:
                kind, thr = _PK_PLAYER[bid]
                for v in vals:
                    m = _PK_PN.match(v)
                    if thr:
                        name, n = (m.group(1), int(m.group(2))) if m else (v, 1 if kind == "PT" else 0)
                        if 1 <= n <= 9:
                            players.setdefault((kind, n), set()).add(name)
                    elif not m:
                        players.setdefault((kind, 0), set()).add(v)
                continue
            for v in vals:
                out.update(c for c in _pick_codes(bid, v, vals) if c)
    if players and teams and season:
        ids = scorer_ids(sorted({n for ns in players.values() for n in ns}), teams, season)
        for (kind, n), names in players.items():
            for name in names:
                pid = ids.get(name)
                if pid:
                    out.add(f"{kind}{pid}" if kind in ("G", "K") else f"{kind}{n or ''}.{pid}")
    return " ".join(sorted(out))


def extras(client, cur, comps, stores, now, log):
    """Oranlar, puan durumu, kadrolar ve oyuncu bilgileri. İstek tasarrufu için her birinin kendi tazelenme aralığı var:
      oranlar: lig başına 6 saatte bir; ligde 3 saat içinde başlayacak maç varsa 90 dakikada bir (kapanış oranı)
      puan durumu: yeni sonuç varsa 6 saatte bir, yoksa günde bir
      kadrolar: haftada bir (transfer dönemlerinde iki günde bir)
      oyuncu bilgileri: takım başına ayda bir; kadroya yeni giren oyuncu tek tek (çalışma başına en fazla 40)
    Her biri ayrı dosyada saklanır; hata ya da hak bitimi kaydı bozmaz."""
    odds = load_side(cur, "odds")
    stand = load_side(cur, "standings")
    squads = load_side(cur, "squads")
    prof = load_side(cur, "profiles")
    inj = load_side(cur, "injuries")
    try:
        # 0) sakatlık / ceza listesi: tarih başına 1 istek (bütün ligler birden). Bugün ve yarın her çalışmada
        #    (en çok 2,5 saatte bir), 2-3 gün sonrası 12 saatte bir; o gün maçımız yoksa istenmez. Günde ~20 istek.
        refresh_injuries(client, cur, stores, now, inj)
        # 1) oranlar: önümüzdeki 10 günde maçı olan ligler ve kupalar; maç başlayınca oran donar
        for code in comps:
            rows = stores[(cur, code)].values()
            soon = [r for r in rows if r["st"] not in FINISHED | DEAD and now < kickoff(r) < now + timedelta(days=10)]
            missing = [r for r in rows if r["st"] in FINISHED and str(r["id"]) not in odds
                       and now - kickoff(r) < timedelta(days=5)]
            if not soon and not missing:
                continue
            last = odds.setdefault("_t", {}).get(code)
            # tam oran defteri (Mk) olmadan saklanmış yaklaşan maç varsa (eski kayıt) beklemeden yeniden istenir
            # Pk (forumda açık seçenekler) olmayan eski kayıt da
            legacy = any(not {"Mk", "Pk"} <= set(odds.get(str(r["id"]), {"Mk": 1, "Pk": 1})) for r in soon)
            if last and not legacy:
                ago = now - datetime.fromisoformat(last)
                closing = any(kickoff(r) < now + timedelta(hours=3) for r in soon)
                if ago < (timedelta(minutes=90) if closing else timedelta(hours=6)):
                    continue
            if code in NATIONAL:
                # milli yarışmalarda API sezonu ayrı (hazırlık maçları takvim yılı): yaklaşan maçların sezonları
                items = []
                for ls in sorted({r.get("ls") for r in soon + missing if r.get("ls") is not None}):
                    got = client.pages("odds", league=ALL[code], season=ls)
                    if got is None:
                        items = None
                        break
                    items += got
            else:
                items = client.pages("odds", league=ALL[code], season=cur)
            if items is not None:
                odds["_t"][code] = now.isoformat(timespec="seconds")
            for it in items or []:
                fid = (it.get("fixture") or {}).get("id")
                r = stores[(cur, code)].get(fid)
                if r is None:
                    continue
                if str(fid) in odds and kickoff(r) <= now:
                    continue
                o = summarize_odds(it, (r["h"][0], r["a"][0]), season_code(cur))
                if "AvgH" in o or "Mk" in o:
                    keep_matchday(odds.get(str(fid)), o, kickoff(r), now)
                    odds[str(fid)] = o
        # 2) puan durumu (ligler: puan silme cezaları ve resmi sıra; Avrupa: lig aşaması tablosu)
        for code in comps:
            if code not in DOMESTIC and code not in EURO:
                continue
            m = stand.get(code) or {}
            last = datetime.fromisoformat(m["t"]) if m.get("t") else None
            rows = stores[(cur, code)].values()
            fresh_result = last is None or any(r["st"] in FINISHED and kickoff(r) > last - timedelta(hours=3) for r in rows)
            if last and (now - last < timedelta(hours=6) or (not fresh_result and now - last < timedelta(hours=24))):
                continue
            if code in EURO and not any(stage_of(code, r["r"]) == "league-phase" for r in rows):
                continue
            resp = client.get("standings", league=ALL[code], season=cur)
            if resp is None:
                continue
            tables = []
            for lg in resp:
                for table in (lg.get("league") or {}).get("standings") or []:
                    tables.append([[t.get("rank"), t["team"]["id"], t["team"]["name"], (t.get("all") or {}).get("played"),
                                    (t.get("all") or {}).get("win"), (t.get("all") or {}).get("draw"),
                                    (t.get("all") or {}).get("lose"), ((t.get("all") or {}).get("goals") or {}).get("for"),
                                    ((t.get("all") or {}).get("goals") or {}).get("against"), t.get("points"),
                                    t.get("description") or "", t.get("group") or ""] for t in table])
            stand[code] = {"t": now.isoformat(timespec="seconds"), "tables": tables}
        # 3) kadrolar ve oyuncu bilgileri: ligler ve Avrupa kupaları
        teams = set()
        for code in comps:
            if code in DOMESTIC or code in EURO:
                for r in stores[(cur, code)].values():
                    if code in DOMESTIC and stage_of(code, r["r"]) != "":
                        continue
                    if code in EURO and stage_of(code, r["r"]) is None:
                        continue
                    teams.update((r["h"][0], r["a"][0]))

        def age(x):
            return now - datetime.fromisoformat(x["t"]) if x and x.get("t") else timedelta(days=999)
        window = now.month in (1, 7, 8) or (now.month == 9 and now.day <= 5)
        squad_every = timedelta(days=2) if window else timedelta(days=7)
        for tid in sorted(teams, key=lambda t: -age(squads.get(str(t))).total_seconds()):
            if age(squads.get(str(tid))) < squad_every:
                break
            resp = client.get("players/squads", team=tid)
            if resp is None:
                continue
            pl = []
            for sq in resp:
                for p in sq.get("players") or []:
                    pl.append([p.get("id"), p.get("name"), p.get("age"), p.get("number"), p.get("position")])
            squads[str(tid)] = {"t": now.isoformat(timespec="seconds"), "p": pl}
        for tid in sorted(teams, key=lambda t: -age(prof.get("_team", {}).get(str(t))).total_seconds()):
            if age(prof.get("_team", {}).get(str(tid))) < timedelta(days=30):
                break
            resp = client.pages("players", team=tid, season=cur)
            if resp is None:
                continue
            for x in resp:
                p = x.get("player") or {}
                if not p.get("id"):
                    continue
                prof[str(p["id"])] = {"n": p.get("name"), "fn": p.get("firstname"), "ln": p.get("lastname"),
                                      "dob": (p.get("birth") or {}).get("date"), "nat": p.get("nationality"),
                                      "bp": (p.get("birth") or {}).get("place"), "bc": (p.get("birth") or {}).get("country"),
                                      "h": num((p.get("height") or "").replace("cm", "").strip() or None),
                                      "w": num((p.get("weight") or "").replace("kg", "").strip() or None)}
            prof.setdefault("_team", {})[str(tid)] = {"t": now.isoformat(timespec="seconds")}
        # kadroya sonradan giren oyuncular: tek tek (takımın bütün sayfalarını ay dolmadan yeniden istemek yerine)
        new = sorted({p[0] for sq in squads.values() for p in sq.get("p") or [] if p[0] and str(p[0]) not in prof
                      and str(p[0]) not in prof.get("_none", {})})
        for pid in new[:40]:
            resp = client.get("players", id=pid, season=cur)
            if resp is None:
                continue
            if not resp:
                prof.setdefault("_none", {})[str(pid)] = now.isoformat(timespec="seconds")
            for x in resp:
                p = x.get("player") or {}
                if p.get("id"):
                    prof[str(p["id"])] = {"n": p.get("name"), "fn": p.get("firstname"), "ln": p.get("lastname"),
                                          "dob": (p.get("birth") or {}).get("date"), "nat": p.get("nationality"),
                                      "bp": (p.get("birth") or {}).get("place"), "bc": (p.get("birth") or {}).get("country"),
                                          "h": num((p.get("height") or "").replace("cm", "").strip() or None),
                                          "w": num((p.get("weight") or "").replace("kg", "").strip() or None)}
    except Stop as e:
        log.append(f"ek veriler durdu: {e}")
    finally:
        save_side(cur, "odds", odds)
        save_side(cur, "standings", stand)
        save_side(cur, "squads", squads)
        save_side(cur, "profiles", prof)
        save_side(cur, "injuries", inj)


def refresh_injuries(client, cur, stores, now, inj):
    """inj: {"_t": {tarih: son istek}, "fx": {maç: {"d": tarih, "t": {takım: [[oyuncu, ad, "o"|"q", neden], ...]}}}}
    o: maçta yok (sakat, cezalı, kadro dışı), q: oynaması şüpheli."""
    tdy = now.astimezone(LONDON).date()
    ours = {}
    for (s, code), st in stores.items():
        if s != cur:
            continue
        for r in st.values():
            ours[r["id"]] = r
    fx = inj.setdefault("fx", {})
    seen = inj.setdefault("_t", {})
    for k in range(4):
        d = tdy + timedelta(days=k)
        ds = d.isoformat()
        if not any(kickoff(r).astimezone(LONDON).date() == d and r["st"] not in FINISHED | DEAD for r in ours.values()):
            continue
        last = seen.get(ds)
        if last and now - datetime.fromisoformat(last) < (timedelta(hours=2, minutes=30) if k < 2 else timedelta(hours=12)):
            continue
        items = client.get("injuries", date=ds, timezone="Europe/London")
        if items is None:
            continue
        seen[ds] = now.isoformat(timespec="seconds")
        got = {}
        for it in items:
            fid = (it.get("fixture") or {}).get("id")
            p = it.get("player") or {}
            tid = (it.get("team") or {}).get("id")
            if fid not in ours or not p.get("id") or not tid:
                continue
            row = [p["id"], p.get("name"), "q" if (p.get("type") or "").lower().startswith("question") else "o", p.get("reason")]
            lst = got.setdefault(str(fid), {}).setdefault(str(tid), [])
            if all(x[0] != row[0] for x in lst):
                lst.append(row)
        # o günün maçları yeni listeyle değişir (listeden çıkan oyuncu artık sakat değil)
        for fid in [f for f, v in fx.items() if v.get("d") == ds]:
            del fx[fid]
        for fid, teams in got.items():
            fx[fid] = {"d": ds, "t": teams}
    # 10 günden eski kayıtlar atılır
    old = (tdy - timedelta(days=10)).isoformat()
    for fid in [f for f, v in fx.items() if v.get("d", "") < old]:
        del fx[fid]
    for ds in [x for x in seen if x < old]:
        del seen[ds]


# ---------------------------------------------------------------- takım adları

def load_names():
    """API takım kimliği -> uygulamadaki ad. apif/teams.csv: ApiId,ApiName,League (football-data adı),Cup (ESPN adı)"""
    p = os.path.join(ROOT, "apif", "teams.csv")
    out = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out[int(r["ApiId"])] = r
    # iki ayrı kulüp aynı ada eşlenmişse (eski veriyle yanlış eşleşme) ad yalnızca birinde kalır, öbürü API adını alır;
    # yoksa kupa eşleşmeleri ve takım sayfaları iki kulübü karıştırır
    for kind in ("League", "Cup"):
        by = {}
        for tid, r in out.items():
            if r.get(kind):
                by.setdefault(r[kind], []).append(tid)
        for name, ids in by.items():
            if len(ids) < 2:
                continue
            keep = next((t for t in ids if out[t].get("ApiName") == name), None) or \
                next((t for t in ids if out[t].get("League") == name), None) or min(ids)
            for t in ids:
                if t != keep:
                    out[t] = dict(out[t], **{kind: out[t].get("ApiName") or name})
    return out


def learn_names(stores, data_dir):
    """Aynı maçları (tarih + skor) eski veriyle eşleyerek API kimliği -> eski ad öğrenilir. İstek atmaz."""
    names = load_names()
    votes = {}

    def vote(tid, kind, name, api_name, wgt):
        votes.setdefault((tid, kind), {}).setdefault(name, 0)
        votes[(tid, kind)][name] += wgt
        names.setdefault(tid, {"ApiId": str(tid), "ApiName": api_name, "League": "", "Cup": ""})

    for (s, code), st in stores.items():
        sc = season_code(s)
        kind = "League" if code in DOMESTIC else "Cup"
        path = os.path.join(data_dir, sc, f"{code}.csv") if kind == "League" else \
            os.path.join(data_dir, folder_of(code), sc, f"{code}.csv")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8-sig") as f:
            old = list(csv.DictReader(f))
        idx = {}
        for o in old:
            idx.setdefault((o.get("Date"), o.get("FTHG"), o.get("FTAG")), []).append(o)
        for r in st.values():
            if r["st"] not in FINISHED or r["g"][0] is None:
                continue
            loc = kickoff(r).astimezone(LONDON)
            # aynı gün önce; o gün aynı skorlu birden çok maç varsa eşleme yapılmaz (yanlış ad öğrenilmesin).
            # Komşu güne yalnızca o gün hiç aday yoksa bakılır (saat dilimi kayması), oyu daha az sayılır
            for dd, wgt in ((0, 3), (-1, 1), (1, 1)):
                key = ((loc + timedelta(days=dd)).strftime("%d/%m/%Y"), str(r["g"][0]), str(r["g"][1]))
                cands = idx.get(key, [])
                if len(cands) == 1:
                    o = cands[0]
                    vote(r["h"][0], kind, o["HomeTeam"], r["h"][1], wgt)
                    vote(r["a"][0], kind, o["AwayTeam"], r["a"][1], wgt)
                if cands:
                    break
    for (tid, kind), v in votes.items():
        best = max(v.items(), key=lambda kv: kv[1])[0]
        names[tid][kind] = best
    # ikinci adım: aynı gün aynı skorlu birden çok maç yüzünden eşlenemeyen takım, rakibi zaten eşlenmişse
    # o maçtan öğrenilir (ör. Avrupa kupasında aynı akşam aynı skorla biten maçlar)
    votes2 = {}
    for (s, code), st in stores.items():
        sc = season_code(s)
        kind = "League" if code in DOMESTIC else "Cup"
        path = os.path.join(data_dir, sc, f"{code}.csv") if kind == "League" else \
            os.path.join(data_dir, folder_of(code), sc, f"{code}.csv")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8-sig") as f:
            old = list(csv.DictReader(f))
        idx = {}
        for o in old:
            idx.setdefault((o.get("Date"), o.get("FTHG"), o.get("FTAG")), []).append(o)
        for r in st.values():
            if r["st"] not in FINISHED or r["g"][0] is None:
                continue
            (ht, hn), (at, an) = r["h"], r["a"]
            kh, ka = names.get(ht, {}).get(kind), names.get(at, {}).get(kind)
            if bool(kh) == bool(ka):
                continue
            loc = kickoff(r).astimezone(LONDON)
            for dd in (0, -1, 1):
                key = ((loc + timedelta(days=dd)).strftime("%d/%m/%Y"), str(r["g"][0]), str(r["g"][1]))
                hit = [o for o in idx.get(key, []) if (kh and o["HomeTeam"] == kh) or (ka and o["AwayTeam"] == ka)]
                if len(hit) == 1:
                    o = hit[0]
                    tid, nm, api = (at, o["AwayTeam"], an) if kh else (ht, o["HomeTeam"], hn)
                    votes2.setdefault((tid, kind), {}).setdefault(nm, 0)
                    votes2[(tid, kind)][nm] += 1
                    names.setdefault(tid, {"ApiId": str(tid), "ApiName": api, "League": "", "Cup": ""})
                    break
    for (tid, kind), v in votes2.items():
        if not names[tid].get(kind):
            names[tid][kind] = max(v.items(), key=lambda kv: kv[1])[0]
    # milli takımlar: Türkçe ad (kimlikleri kulüplerle çakışmaz; eski veriyle eşleme gerekmez)
    import national_names
    nat = {t for (s, code), st in stores.items() if code in NATIONAL for r in st.values() for t in (r["h"][0], r["a"][0])}
    # kulüp adıyla çakışan milli takım (ör. İspanya 2. Ligi'ndeki "Andorra") "... Milli Takımı" olur: uygulama takımları
    # adla tanır, iki takım karışmasın
    taken = {v for tid, r in names.items() if tid not in nat for v in (r.get("League"), r.get("Cup")) if v}
    for (s, code), st in stores.items():
        if code not in NATIONAL:
            continue
        for r in st.values():
            for tid, api in (r["h"], r["a"]):
                nm = national_names.tr(api)
                if nm in taken:
                    nm += " Milli Takımı"
                names[tid] = {"ApiId": str(tid), "ApiName": api, "League": "", "Cup": nm}
    p = os.path.join(ROOT, "apif", "teams.csv")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ApiId", "ApiName", "League", "Cup"])
        w.writeheader()
        for tid in sorted(names):
            w.writerow({k: names[tid].get(k, "") for k in ["ApiId", "ApiName", "League", "Cup"]})
    return names


def team_name(names, tid, api_name, kind):
    r = names.get(tid)
    if r:
        return r.get(kind) or r.get("Cup" if kind == "League" else "League") or api_name
    return api_name


# ---------------------------------------------------------------- dışa aktarım

ORD = {"1st": "first", "2nd": "second", "3rd": "third", "4th": "fourth", "5th": "fifth", "6th": "sixth",
       "7th": "seventh", "8th": "eighth", "9th": "ninth"}


def stage_of(code, rnd):
    """API tur adı -> uygulamadaki tur kodu (ESPN'den gelen kodlarla aynı). None: dışarıda kalır (ön eleme)."""
    if code in NATIONAL:
        return nat_stage(code, rnd)
    x = rnd.strip()
    lo = x.lower()
    # tekrar maçı (replay) kendi turunun maçıdır
    lo = re.sub(r"\s+replays?$", "", lo)
    # ön eleme turları kullanılmaz (ESPN verisinde de yoktu): ayrıntıları hiç istenmez
    if "qualifying" in lo or lo.startswith("extra preliminary"):
        return None
    if code in ("FAC",) and lo.startswith("preliminary"):
        return None
    if lo.startswith("regular season"):
        return ""
    if code in EURO and (lo in ("play-offs", "playoff round", "play-off round", "play-offs round")
                         or lo.startswith("preliminary")):
        return None
    if code in DOMESTIC:
        return None   # play-off / küme düşme maçları eski veride de yoktu
    if lo.startswith("league stage") or lo.startswith("league phase"):
        return "league-phase"
    if lo.startswith("group stage"):
        return "group-stage"
    m = re.match(r"group\s+([a-z])\b", lo)
    if m:
        return f"group-{m.group(1)}" if code == "TKF" else "group-stage"
    if lo.startswith("group stage"):
        return "group-stage"
    if code in EURO and ("qualifying" in lo or lo in ("play-offs", "playoff round", "play-off round", "preliminary round")):
        return None
    if "knockout round play-offs" in lo or lo == "knockout round playoffs":
        return "knockout-round-playoffs"
    table = {"round of 128": "round-of-128", "round of 64": "round-of-64", "round of 32": "round-of-32",
             "round of 16": "round-of-16", "8th finals": "round-of-16", "1/8-finals": "round-of-16",
             "16th finals": "round-of-32", "32nd finals": "round-of-64",
             "quarter-finals": "quarterfinals", "semi-finals": "semifinals", "final": "final",
             "preliminary round": "preliminary-round", "qualifying round": "qualifying-round"}
    if lo in table:
        return table[lo]
    m = re.match(r"(\d+(?:st|nd|rd|th)) round$", lo)
    if m and m.group(1) in ORD:
        return f"{ORD[m.group(1)]}-round"
    return "?" + x


# Yerel kupaların tur merdiveni: eski (ESPN / TFF) verideki tur kodları ve tur başına tipik eşleşme sayısı.
# API'nin tur adları sezondan sezona değişiyor (ör. 2026-27'de "Round of 128" = FA Cup 2. tur; Türkiye Kupası 4. turu
# "Semi-finals" diye geliyor). Bu yüzden tur, tarih sırası korunarak eşleşme sayısı en yakın basamağa oturtulur.
# Tur adları API'de doğru gelen eski sezonlar (merdiven bu sezonların farklı tur sayısına uymaz):
# İtalya Kupası 2017-18 .. 2020-21 sekiz turluydu (1.-4. tur, son 16, çeyrek, iki ayaklı yarı final, final)
RAW_ROUNDS = {("CIT", 2017), ("CIT", 2018), ("CIT", 2019), ("CIT", 2020)}

LADDER = {
    "FAC": [("first-round", 40), ("second-round", 20), ("third-round", 32), ("fourth-round", 16), ("fifth-round", 8),
            ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "EFL": [("preliminary-round", 1), ("first-round", 35), ("second-round", 25), ("third-round", 16), ("fourth-round", 8),
            ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "CDR": [("qualifying-round", 10), ("first-round", 55), ("second-round", 28), ("round-of-32", 16), ("round-of-16", 8),
            ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "CDF": [("seventh-round", 90), ("eighth-round", 46), ("round-of-64", 32), ("round-of-32", 16), ("round-of-16", 8),
            ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "CIT": [("preliminary-round", 4), ("first-round", 16), ("second-round", 8), ("round-of-16", 8),
            ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "DFB": [("first-round", 32), ("second-round", 16), ("round-of-16", 8), ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
    "TKF": [("preliminary-round", 14), ("first-round", 18), ("second-round", 32), ("third-round", 35), ("fourth-round", 29),
            ("fifth-round", 19), ("round-of-16", 8), ("quarterfinals", 4), ("semifinals", 2), ("final", 1)],
}


def ladder_stages(code, rounds, done):
    """rounds: [(tur adı, eşleşme sayısı)] tarih sırasıyla. done: sezon bitti mi (son tur eksik olabilir mi).
    Dönüş: tur adı -> tur kodu. Sıra korunur, her basamak en fazla bir tura verilir."""
    lad = LADDER[code]
    names = {x for x, _ in lad}
    n, m = len(rounds), len(lad)
    if n == 0:
        return {}
    INF = float("inf")

    def cost(i, j):
        ties, exp = rounds[i][1], lad[j][1]
        # sürmekte olan sezonun son turu eksik olabilir: az eşleşme ucuz, fazla eşleşme pahalı
        if i == n - 1 and not done and ties < exp:
            return 0.2 * (exp - ties) / exp
        c = abs(ties - exp) / exp
        hint = stage_of(code, rounds[i][0].split("#")[0])
        if hint == lad[j][0]:
            return c * 0.2
        # etiket merdivendeki başka bir basamağı açıkça söylüyorsa (ve bölünmüş yanlış etiket değilse) ceza
        if hint in names and "#" not in rounds[i][0]:
            return c + 0.3
        return c

    dp = [[INF] * m for _ in range(n)]
    back = [[-1] * m for _ in range(n)]
    for j in range(m):
        dp[0][j] = cost(0, j)
    GAP = 0.5   # iki tur arasında basamak atlamak (ör. 4. tur yerine 5. tur demek) ancak eşleşme sayısı çok farklıysa
    for i in range(1, n):
        for j in range(1, m):
            for k in range(j):
                if dp[i - 1][k] < INF:
                    v = dp[i - 1][k] + GAP * (j - k - 1) + cost(i, j)
                    if v < dp[i][j]:
                        dp[i][j], back[i][j] = v, k
    j = min(range(m), key=lambda k: dp[n - 1][k])
    out = {}
    for i in range(n - 1, -1, -1):
        out[rounds[i][0]] = lad[j][0]
        j = back[i][j]
    return out


def cards(r, in_reg_only):
    """Sarı / kırmızı (football-data kuralı: ikinci sarıdan kırmızıda ilk sarı sayılmaz); uzatma kartları sayılmaz."""
    hid, aid = r["h"][0], r["a"][0]
    y = {hid: 0, aid: 0}
    red = {hid: 0, aid: 0}
    booked = set()
    for el, ex, tid, typ, det, pid, *_ in r["det"]["ev"]:
        if typ != "Card" or tid not in y:
            continue
        if in_reg_only and el is not None and el > 90:
            continue
        d = (det or "").lower()
        if "second yellow" in d:
            red[tid] += 1
            if (tid, pid) in booked:
                booked.discard((tid, pid))
                y[tid] -= 1
        elif "yellow" in d:
            y[tid] += 1
            booked.add((tid, pid))
        elif "red" in d:
            red[tid] += 1
            if (tid, pid) in booked:   # ikinci sarı "Red Card" olarak gelirse
                booked.discard((tid, pid))
                y[tid] -= 1
    return y[hid], y[aid], red[hid], red[aid]


def st_of(r, side, key):
    tid = r["h"][0] if side == 0 else r["a"][0]
    v = ((r.get("det") or {}).get("s") or {}).get(str(tid), {}).get(key)
    return "" if v is None else v


def round_keys(code, rows):
    """Grup dışı eleme maçı -> tur anahtarı: API etiketi (tekrar maçı kendi turunda) + tarih kümesi.
    API bazen iki ayrı turu aynı etiketle veriyor (Türkiye Kupası 2025-26: Aralık'taki 4. tur ve Mayıs'taki final
    ikisi de "Final"): aynı etiketli maçlar arasında 25 günden uzun ara varsa ayrı tur sayılır."""
    by = {}
    for r in rows:
        stg = stage_of(code, r["r"])
        if stg is None or stg.startswith("group-") or stg == "group-stage":
            continue
        base = re.sub(r"\s+replays?$", "", r["r"].strip(), flags=re.I)
        by.setdefault(base, []).append(r)
    out = {}
    cap = {"final": 1, "semifinals": 2, "quarterfinals": 4}
    for base, rs in by.items():
        rs.sort(key=lambda r: r["d"])
        hint = stage_of(code, base)
        nties = len({tuple(sorted((r["h"][0], r["a"][0]))) for r in rs})
        # yalnızca bariz yanlış etiket bölünür (ertelenen tek maçlar kendi turunda kalsın)
        if hint not in cap or nties <= cap[hint] * 1.5:
            for r in rs:
                out[r["id"]] = base
            continue
        k, prev = 0, None
        for r in rs:
            t = kickoff(r)
            if prev is not None and t - prev > timedelta(days=25):
                k += 1
            prev = t
            out[r["id"]] = base if k == 0 else f"{base}#{k}"
    return out


def group_letters(rows, standings):
    """Grup aşaması maçı -> "group-a" ...: grup, birbiriyle oynayan takımlardan (bağlı bileşen) çıkar;
    harf puan durumundaki çoğunluktan, yoksa grubun ilk maç tarihine göre sırayla verilir."""
    gs = [r for r in rows if stage_of("TKF", r["r"]) == "group-stage"]
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in gs:
        parent[find(r["h"][0])] = find(r["a"][0])
    comps = {}
    for r in gs:
        comps.setdefault(find(r["h"][0]), []).append(r)
    order = sorted(comps.values(), key=lambda rs: min(r["d"] for r in rs))
    used, letter_of = set(), {}
    for i, rs in enumerate(order):
        votes = {}
        for r in rs:
            for t in (r["h"][0], r["a"][0]):
                if t in standings:
                    votes[standings[t]] = votes.get(standings[t], 0) + 1
        best = max((v for v in votes.items() if v[0] not in used), key=lambda kv: kv[1], default=(None, 0))[0]
        if best is None:
            best = next(f"group-{c}" for c in "abcdefgh" if f"group-{c}" not in used)
        used.add(best)
        for r in rs:
            letter_of[r["id"]] = best
    return letter_of


def nat_letters(code, rows):
    """Milli turnuvanın grup maçı -> grup kodu: resmi tablolardan (iki takım aynı gruptaysa); tablo yoksa birbiriyle
    oynayan takımlardan (bağlı bileşen) sırayla harf."""
    out, rest = {}, []
    cache = {}
    for r in rows:
        if stage_of(code, r["r"]) != "group-stage":
            continue
        ls = r.get("ls")
        if ls not in cache:
            cache[ls] = nat_groups(code, ls)
        g = cache[ls]
        gh, ga = g.get(r["h"][0]), g.get(r["a"][0])
        if gh and gh == ga:
            out[r["id"]] = gh
        else:
            rest.append(r)
    if rest:
        used = set(out.values())
        parent = {}

        def find(x):
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for r in rest:
            parent[find(r["h"][0])] = find(r["a"][0])
        comps = {}
        for r in rest:
            comps.setdefault(find(r["h"][0]), []).append(r)
        letters = (f"group-{c}" for c in "abcdefghijklmnopqrstuvwxyz" if f"group-{c}" not in used)
        for rs in sorted(comps.values(), key=lambda rs: min(r["d"] for r in rs)):
            g = next(letters, None)
            if g is None:
                break
            for r in rs:
                out[r["id"]] = g
    return out


NAT_GROUP_FIELDS = ["Group", "Rank", "Team", "TeamId", "P", "W", "D", "L", "GF", "GA", "Pts", "Note"]


def write_nat_groups(code, rows, out_dir, sc, names):
    """Resmi grup tabloları: national/<sezon>/<KOD>_groups.csv (sıra ve puanlar API'nin; ikili averaj gibi kurallar
    bizim hesabımıza bırakılmaz). Bu sezonun maçlarının API sezonları."""
    lss = sorted({r.get("ls") for r in rows if r.get("ls") is not None and stage_of(code, r["r"]) == "group-stage"})
    out = []
    for ls in lss:
        for table in (nat_stand_load().get(f"{code}:{ls}") or {}).get("tables") or []:
            for row in table:
                g = nat_group_code(row[11])
                if not g:
                    continue
                rank, tid, nm, p, w, d, l, gf, ga, pts, desc, _ = row
                out.append({"Group": g, "Rank": rank, "Team": team_name(names, tid, nm, "Cup"), "TeamId": tid,
                            "P": p, "W": w, "D": d, "L": l, "GF": gf, "GA": ga, "Pts": pts, "Note": nat_note(desc)})
    path = os.path.join(out_dir, "national", sc, f"{code}_groups.csv")
    if out:
        write_csv(path, NAT_GROUP_FIELDS, out)
    elif os.path.exists(path):
        os.remove(path)


def nat_note(desc):
    """Grup tablosundaki sıranın anlamı (API açıklamasından, Türkçe kısa)"""
    lo = (desc or "").lower()
    if not lo:
        return ""
    if "relegation" in lo:
        return "Küme düşme play-off'u" if "play" in lo else "Küme düşme"
    if "quarter" in lo:
        return "Çeyrek final"
    if "round of 32" in lo:
        return "Son 32"
    if "round of 16" in lo:
        return "Son 16"
    if "play" in lo:
        return "Üst lig play-off'u" if "promotion" in lo and "world" not in lo and "euro" not in lo else "Play-off"
    if "promotion - world cup" in lo or "promotion - euro" in lo:
        return "Turnuvaya katılım"
    if "promotion" in lo:
        return "Üst lige çıkış"
    return ""


def tkf_groups(season):
    """Türkiye Kupası grup aşaması: takım kimliği -> "group-a" ... (puan durumu isteğinden, kayıtta)"""
    p = os.path.join(STORE, season_code(season), "TKF_groups.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return {int(k): v for k, v in json.load(f).items()}


def fetch_tkf_groups(client, season, rows):
    """Grup aşaması olan sezonda bir kez: standings isteği (1 istek)."""
    p = os.path.join(STORE, season_code(season), "TKF_groups.json")
    if os.path.exists(p) or not any(r["r"].lower().startswith("group") for r in rows):
        return
    resp = client.get("standings", league=ALL["TKF"], season=season)
    if not resp:
        return
    out = {}
    for table in resp[0]["league"].get("standings", []):
        for t in table:
            m = re.search(r"group\s+([a-z])\b", (t.get("group") or "").lower())
            if m:
                out[t["team"]["id"]] = f"group-{m.group(1)}"
    if out:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(out, f, sort_keys=True)


def export(stores, names, out_dir, log, odds=None):
    unknown_rounds = set()
    for (s, code), st in sorted(stores.items()):
        sc = season_code(s)
        rows = sorted(st.values(), key=lambda r: (r["d"], r["id"]))
        if code in DOMESTIC:
            out = []
            for r in rows:
                if r["st"] in DEAD and r["st"] != "PST":
                    continue
                loc = kickoff(r).astimezone(LONDON)
                row = {k: "" for k in LEAGUE_FIELDS}
                row.update({"Div": code, "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"),
                            "HomeTeam": team_name(names, r["h"][0], r["h"][1], "League"),
                            "AwayTeam": team_name(names, r["a"][0], r["a"][1], "League")})
                if r["st"] in FINISHED and r["g"][0] is not None:
                    hg, ag = r["g"]
                    row.update({"FTHG": hg, "FTAG": ag, "FTR": "H" if hg > ag else "A" if ag > hg else "D"})
                    if r["ht"][0] is not None:
                        hh, ha = r["ht"]
                        row.update({"HTHG": hh, "HTAG": ha, "HTR": "H" if hh > ha else "A" if ha > hh else "D"})
                    if "det" in r:
                        row.update({"HS": st_of(r, 0, "sh"), "AS": st_of(r, 1, "sh"),
                                    "HST": st_of(r, 0, "sot"), "AST": st_of(r, 1, "sot"),
                                    "HF": st_of(r, 0, "fo"), "AF": st_of(r, 1, "fo"),
                                    "HC": st_of(r, 0, "co"), "AC": st_of(r, 1, "co"),
                                    "HxG": st_of(r, 0, "xg"), "AxG": st_of(r, 1, "xg")})
                        if r["det"]["ev"] or r["det"]["s"]:
                            hy, ay, hr, ar = cards(r, False)
                            row.update({"HY": hy, "AY": ay, "HR": hr, "AR": ar})
                out.append(row)
            path = os.path.join(out_dir, sc, f"{code}.csv")
            write_csv(path, LEAGUE_FIELDS, out)
        else:
            out = []
            # iki ayaklı eşleşmeler: aynı tur, aynı iki takım
            ties = {}
            plan = {}
            tkf_letters = group_letters(rows, tkf_groups(s)) if code == "TKF" else {}
            if code in NATIONAL:
                tkf_letters = nat_letters(code, rows)
            if code in LADDER and (code, s) not in RAW_ROUNDS:
                # grup dışı turlar: tarih sırasıyla, eşleşme (iki takım) sayısıyla merdivene oturtulur
                first, pairs = {}, {}
                rkey = round_keys(code, rows)
                for r in rows:
                    base = rkey.get(r["id"])
                    if base is None:
                        continue
                    first[base] = min(first.get(base, r["d"]), r["d"])
                    pairs.setdefault(base, set()).add(tuple(sorted((r["h"][0], r["a"][0]))))
                order = sorted(first, key=lambda b: first[b])
                done = s < season_start(datetime.now(LONDON).date())
                plan = ladder_stages(code, [(b, len(pairs[b])) for b in order], done)
            for r in rows:
                stg = stage_of(code, r["r"])
                if stg is None:
                    continue
                if code in LADDER and (code, s) not in RAW_ROUNDS and r["id"] in rkey:
                    stg = plan.get(rkey[r["id"]], stg)
                if stg == "group-stage" and (code == "TKF" or code in NATIONAL):
                    stg = tkf_letters.get(r["id"], "group-stage")
                if stg.startswith("?"):
                    unknown_rounds.add(f"{code}: {stg[1:]}")
                    continue
                r["_stage"] = stg
                if stg not in ("league-phase", "group-stage", "friendly") and not stg.startswith("group-"):
                    ties.setdefault((stg, tuple(sorted((r["h"][0], r["a"][0])))), []).append(r)
            leg = {}
            for (stg, _), legs in ties.items():
                if len(legs) == 2:
                    legs.sort(key=lambda r: r["d"])
                    leg[legs[0]["id"]] = (1, None)
                    leg[legs[1]["id"]] = (2, legs[0])
            for r in rows:
                stg = r.get("_stage")
                if stg is None:
                    continue
                loc = kickoff(r).astimezone(LONDON)
                fin = r["st"] in FINISHED and r["g"][0] is not None
                row = {k: "" for k in CUP_FIELDS}
                row.update({"Id": r["id"], "Div": code, "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"),
                            "HomeTeam": team_name(names, r["h"][0], r["h"][1], "Cup"),
                            "AwayTeam": team_name(names, r["a"][0], r["a"][1], "Cup"),
                            "Status": "post" if fin else "postponed" if r["st"] in DEAD else "in" if r["st"] in LIVE else "pre",
                            "Stage": stg, "HomeId": r["h"][0], "AwayId": r["a"][0], "Pv": "api1",
                            "Neutral": 1 if (stg == "final" or (stg == "semifinals" and code in NEUTRAL_SEMIS)
                                             or code in TOURNAMENTS
                                             or (code == "UNL" and stg in ("semifinals", "third-place"))) else 0})
                lg = leg.get(r["id"])
                if lg:
                    row["Leg"] = lg[0]
                mk = ((odds or {}).get(str(r["id"])) or {}).get("Mk")
                if mk:
                    row["Mk"] = mk
                mk12 = ((odds or {}).get(str(r["id"])) or {}).get("Mk12")
                if mk12:
                    row["Mk12"] = mk12
                pk = ((odds or {}).get(str(r["id"])) or {}).get("Pk")
                if pk and not fin:
                    row["Pk"] = pk
                if fin:
                    hg, ag = r["g"]
                    et = r["st"] in ("AET",) or (r["st"] == "PEN" and not (code in NO_EXTRA_TIME and stg != "final"))
                    row.update({"FTHG": hg, "FTAG": ag, "HTHG": r["ht"][0] if r["ht"][0] is not None else "",
                                "HTAG": r["ht"][1] if r["ht"][1] is not None else ""})
                    if et:
                        row.update({"ET": 1, "RegHG": r["ft"][0], "RegAG": r["ft"][1]})
                    if "det" in r:
                        row.update({"HS": st_of(r, 0, "sh"), "AS": st_of(r, 1, "sh"),
                                    "HST": st_of(r, 0, "sot"), "AST": st_of(r, 1, "sot")})
                        if not et:
                            row.update({"HC": st_of(r, 0, "co"), "AC": st_of(r, 1, "co")})
                        if r["det"]["ev"] or r["det"]["s"]:
                            hy, ay, hr, ar = cards(r, et)
                            row.update({"HY": hy, "AY": ay, "HR": hr, "AR": ar})
                    pen = r["pen"]
                    if pen[0] is not None:
                        row["Note"] = f"Penaltılar {pen[0]}-{pen[1]}"
                    # tur atlayan: tek maçta kazanan (penaltı dahil), iki ayakta toplam skor (+ penaltı)
                    single = stg not in ("league-phase", "group-stage", "friendly") and not stg.startswith("group-") and not lg
                    if lg and lg[0] == 2 and lg[1]["g"][0] is not None:
                        first = lg[1]
                        # ilk maçta ev sahibi bu maçın deplasmanı
                        ah = hg + (first["g"][1] if first["h"][0] == r["a"][0] else first["g"][0])
                        aa = ag + (first["g"][0] if first["h"][0] == r["a"][0] else first["g"][1])
                        row.update({"AggHome": ah, "AggAway": aa})
                        if ah != aa:
                            row["Advance"] = "H" if ah > aa else "A"
                        elif pen[0] is not None:
                            row["Advance"] = "H" if pen[0] > pen[1] else "A"
                        elif r.get("w") and any(r["w"]):
                            row["Advance"] = "H" if r["w"][0] else "A"   # penaltı skoru gelmemiş: kazanan bayrağı
                    elif single:
                        if hg != ag:
                            row["Advance"] = "H" if hg > ag else "A"
                        elif pen[0] is not None:
                            row["Advance"] = "H" if pen[0] > pen[1] else "A"
                        elif r.get("w") and any(r["w"]):
                            row["Advance"] = "H" if r["w"][0] else "A"   # penaltı skoru gelmemiş: kazanan bayrağı
                out.append(row)
            # tur atlayan hâlâ belirsizse (berabere, penaltı skoru da kazanan bilgisi de yok): sonraki turda oynayan
            # takım tur atlamıştır
            def dkey(x):
                return datetime.strptime(x["Date"], "%d/%m/%Y")
            last = {}
            for x in out:
                for t in (x["HomeId"], x["AwayId"]):
                    last[t] = max(last.get(t, dkey(x)), dkey(x))
            for x in out:
                # tek maç berabere ya da iki ayaklı eşleşmede toplam skor eşit (eski deplasman golü kuralı)
                level = (x["FTHG"] == x["FTAG"]) if not x["Leg"] else (x["Leg"] == 2 and x["AggHome"] == x["AggAway"])
                if (x["Status"] == "post" and not x["Advance"] and level
                        and x["Stage"] not in ("league-phase", "group-stage", "friendly", "third-place")
                        and not x["Stage"].startswith("group-")):
                    h_on, a_on = last[x["HomeId"]] > dkey(x), last[x["AwayId"]] > dkey(x)
                    if h_on != a_on:
                        x["Advance"] = "H" if h_on else "A"
            write_csv(os.path.join(out_dir, folder_of(code), sc, f"{code}.csv"), CUP_FIELDS, out)
            if code in NATIONAL:
                write_nat_groups(code, rows, out_dir, sc, names)
    for u in sorted(unknown_rounds):
        log.append(f"bilinmeyen tur adı: {u}")


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- ana akış

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", help="başlangıç yılları, ör. 2023,2024 (varsayılan: son 4 sezon)")
    ap.add_argument("--comps", help="yarışma kodları, ör. E0,FAC (varsayılan: hepsi)")
    ap.add_argument("--budget", type=int, default=int(os.environ.get("APIF_BUDGET", "90")))
    ap.add_argument("--reserve", type=int, default=int(os.environ.get("APIF_RESERVE", "5")))
    ap.add_argument("--gap", type=float, default=float(os.environ.get("APIF_GAP", "7")))
    ap.add_argument("--offline", action="store_true", help="istek atma, yalnızca kayıttan CSV üret")
    ap.add_argument("--lists-only", action="store_true", help="yalnızca sezon listeleri (ayrıntı isteme)")
    ap.add_argument("--export", action="store_true", help="CSV üret")
    ap.add_argument("--write", action="store_true",
                    help="süren sezonun dosyalarını doğrudan data/ altına yaz (veri güncellemesinin asıl adımı); "
                         "oranlar, puan durumu ve kadrolar da istenir")
    ap.add_argument("--out", default=os.path.join(ROOT, "apif", "out"))
    ap.add_argument("--data", default=os.path.join(ROOT, "data"), help="ad eşleme için eski veri")
    a = ap.parse_args()

    today = datetime.now(LONDON).date()
    cur = season_start(today)
    seasons = [int(x) for x in a.seasons.split(",")] if a.seasons else list(range(cur - SEASONS + 1, cur + 1))
    comps = [c.strip().upper() for c in a.comps.split(",")] if a.comps else list(ALL)
    bad = [c for c in comps if c not in ALL]
    if bad:
        sys.exit(f"bilinmeyen yarışma: {bad}")
    log = []
    client = Client(a.budget, a.reserve, a.gap)
    client.lists_only = a.lists_only
    client.extras = a.write
    if a.offline:
        stores = {(s, c): load_store(s, c) for s in seasons for c in comps}
    elif a.write and not os.path.exists(meta_path(cur)):
        # gizli depo açılamadıysa kayıt boştur: baştan doldurmak binlerce istek harcar, çalışma durdurulur
        sys.exit(f"kayıt bulunamadı ({meta_path(cur)}): gizli depo (apif/store) açılamamış olabilir")
    else:
        stores, metas, dirty = update(client, seasons, comps, today, log)
        for (s, c) in dirty:
            save_store(s, c, stores[(s, c)])
        for s, m in metas.items():
            save_meta(s, m)
        print(f"istek: {client.used}, günlük kalan: {client.remaining}")
        st = client.status()
        if st:
            used, limit = st
            print(f"günlük kullanım (canlı skor sunucusu dahil): {used} / {limit}")
            p = os.path.join(STORE, "usage.csv")
            new = not os.path.exists(p)
            with open(p, "a", encoding="utf-8") as f:
                if new:
                    f.write("Time,Used,Limit,ThisRun\n")
                f.write(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')},{used},{limit},{client.used}\n")
            if used > limit * 0.85:
                print(f"::warning::API günlük kullanımı yüksek: {used} / {limit}")
    if a.write:
        import apif_write
        names = learn_names(stores, a.data)
        apif_write.write_all(stores, names, cur, a.data, log)
    elif a.export or a.offline:
        names = learn_names(stores, a.data)
        export(stores, names, a.out, log)
    for line in log:
        print(line)


if __name__ == "__main__":
    main()
