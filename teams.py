#!/usr/bin/env python3
"""
Takım kütüphanesi: bütün liglerin ve kupaların takımları için tek kaynak (uygulama ve site okur).

Her takım için: uygulamadaki ad (lig verisindeki football-data adı; ligde yoksa ESPN adı),
ESPN tam adı, kısa adı, kimliği, logo adresi ve oynadığı yarışmalar.

ESPN adı ile football-data adı arasındaki köprü bir kez öğrenilir ve dosyada saklanır:
  1) önceki kütüphanedeki eşleşme (ESPN kimliğiyle),
  2) elle yazılmış eşleşmeler (verify.py ALIAS),
  3) normalleştirilmiş ad eşitliği,
  4) eşleşmeyen takım için ESPN takım fikstürü: aynı tarih + aynı skor + aynı ev/deplasman olan
     football-data maçlarındaki adlar oylanır (en az 2 oy ve tek kazanan).
Yeni takım çıkmadıkça ESPN'e yalnızca lig takım listeleri için gidilir (günde bir; diğer çalışmalarda dosya aynen kalır).

Çıktı: data/teams.csv (Name,Espn,Id,Short,Abbr,Logo,Comps,ApiId; Comps "|" ile ayrılmış; ApiId: API-Football takım kimliği),
       data/teams_meta.txt (lig listelerinin son yenilenme zamanı),
       data/teams_unmatched.txt (eşlenemeyen lig takımları, kontrol için)
Yalnızca standart kütüphane kullanır.
"""
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from verify import ALIAS, norm

ROOT = "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
# lig kodu -> ESPN kısaltması (uygulamadaki Competition.slug ile aynı)
LEAGUES = {"T1": "tur.1", "E0": "eng.1", "SP1": "esp.1", "D1": "ger.1", "I1": "ita.1", "F1": "fra.1",
           "E1": "eng.2", "SP2": "esp.2", "D2": "ger.2", "I2": "ita.2", "F2": "fra.2"}
# ESPN maç dosyaları (kupa / Avrupa): klasör -> kodlar
EVENT_FILES = {"euro": ["UCL", "UEL", "UECL"], "cup": ["FAC", "EFL", "CDR", "DFB", "CIT", "CDF"]}
OUT = f"{ROOT}/teams.csv"
META = f"{ROOT}/teams_meta.txt"
FIELDS = ["Name", "Espn", "Id", "Short", "Abbr", "Logo", "Comps", "ApiId"]
LOGO = "https://a.espncdn.com/i/teamlogos/soccer/500/{}.png"
REFRESH_HOURS = 20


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


def season_codes(today):
    y = today.year if today.month >= 7 else today.year - 1
    return [f"{(y - i) % 100:02d}{(y - i + 1) % 100:02d}" for i in range(4)]


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return [r for r in csv.DictReader(f) if r.get("HomeTeam")]


def parse_date(s):
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def score(r, k):
    try:
        return int(float(r.get(k) or ""))
    except ValueError:
        return None


def league_teams(slug):
    js = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams")
    if js is None:
        return None
    out = []
    for t in ((js.get("sports") or [{}])[0].get("leagues") or [{}])[0].get("teams", []):
        t = t.get("team") or {}
        if not t.get("id") or not t.get("displayName"):
            continue
        logo = next((x.get("href") for x in t.get("logos", []) if x.get("href", "").startswith("https://")), None)
        out.append({"id": str(t["id"]), "espn": t["displayName"], "short": t.get("shortDisplayName") or t["displayName"],
                    "abbr": t.get("abbreviation") or "", "logo": logo or LOGO.format(t["id"])})
    return out


LOGO_CHECK = f"{ROOT}/logo_check.json"
LOGO_RECHECK_DAYS = 30


def check_logos(teams):
    """ESPN'de görseli olmayan logo adreslerini (alt lig kulüpleri) bulur ve kütüphaneden çıkarır: uygulama ve site
    olmayan görseli istemeden takımın armasını gösterir. Sonuçlar logo_check.json'da: var olan bir daha denetlenmez,
    olmayan 30 günde bir yeniden denenir (ESPN sonradan eklemiş olabilir)."""
    try:
        cache = json.load(open(LOGO_CHECK, encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    today = datetime.now(timezone.utc).date()
    checked = 0
    fresh_results = {}
    for t in teams.values():
        url = t.get("logo")
        if not url:
            continue
        c = cache.get(url)
        if c and (c.get("ok") or (today - datetime.fromisoformat(c["date"]).date()).days < LOGO_RECHECK_DAYS):
            ok = c.get("ok")
        elif checked >= 400:
            continue  # bir çalışmada en fazla 400 istek; kalanlar sonraki çalışmada
        else:
            ok = None
            try:
                req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=20) as r:
                    ok = r.status == 200 and int(r.headers.get("Content-Length") or 1) > 0
            except urllib.error.HTTPError as e:
                ok = False if e.code == 404 else None  # yalnızca kesin "yok"; 403 vb. belirsiz
            except Exception:  # noqa: BLE001 - ağ hatası: bilinmiyor, logo kalır
                ok = None
            checked += 1
            time.sleep(0.03)
            if ok is None:
                continue
            fresh_results[url] = ok
            continue
        if ok is False:
            t.pop("logo", None)
    # güvenlik: bu çalışmada denetlenenlerin üçte birinden fazlası "yok" çıktıysa (sunucu HEAD isteğini reddediyor ya da
    # bir arıza var) sonuçlar uygulanmaz, logolar olduğu gibi kalır
    misses = sum(1 for v in fresh_results.values() if not v)
    if fresh_results and misses > max(5, len(fresh_results) // 3):
        print(f"UYARI logo denetimi: {misses}/{len(fresh_results)} adres yok göründü; sonuçlar uygulanmadı")
    else:
        for url, ok in fresh_results.items():
            cache[url] = {"ok": ok, "date": today.isoformat()}
        for t in teams.values():
            if t.get("logo") in fresh_results and not fresh_results[t["logo"]]:
                t.pop("logo", None)
    with open(LOGO_CHECK, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, sort_keys=True, indent=0)
    bad = sum(1 for c in cache.values() if not c.get("ok"))
    print(f"Logo denetimi: {checked} adres denetlendi, ESPN'de görseli olmayan {bad} logo kütüphaneye yazılmadı")


def past_league_teams(slug, start_year):
    """Geçmiş bir sezonun lig takımları (ESPN puan tablosundan; takım listesi uç noktası sezon parametresini yok sayıyor)."""
    js = get(f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings?season={start_year}", tries=2)
    if js is None:
        return None
    out = []
    for ch in js.get("children") or [js]:
        for e in (ch.get("standings") or {}).get("entries", []):
            t = e.get("team") or {}
            if not t.get("id") or not t.get("displayName"):
                continue
            logo = next((x.get("href") for x in t.get("logos", []) if x.get("href", "").startswith("https://")), None)
            out.append({"id": str(t["id"]), "espn": t["displayName"], "short": t.get("shortDisplayName") or t["displayName"],
                        "abbr": t.get("abbreviation") or "", "logo": logo or LOGO.format(t["id"])})
    return out


def learn(slug, team_id, fd_rows, start_year=None):
    """ESPN takım fikstüründeki biten maçları football-data maçlarıyla oylayarak football-data adını bulur."""
    q = f"?season={start_year}" if start_year else ""
    js = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams/{team_id}/schedule{q}")
    if not js:
        return None
    by_day = {}
    for r in fd_rows:
        d = parse_date(r.get("Date"))
        hg, ag = score(r, "FTHG"), score(r, "FTAG")
        if d and hg is not None and ag is not None:
            by_day.setdefault(d, []).append((r["HomeTeam"], r["AwayTeam"], hg, ag))
    votes = Counter()
    for ev in js.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        if not (comp.get("status") or ev.get("status") or {}).get("type", {}).get("completed"):
            continue
        cs = {c.get("homeAway"): c for c in comp.get("competitors", [])}
        if "home" not in cs or "away" not in cs:
            continue
        try:
            hg = int(float((cs["home"].get("score") or {}).get("value")))
            ag = int(float((cs["away"].get("score") or {}).get("value")))
            utc = datetime.strptime(ev["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, KeyError):
            continue
        side = "home" if str(cs["home"].get("team", {}).get("id")) == team_id else "away"
        d = utc.astimezone(LONDON).date()
        cands = set()
        for dd in (d - timedelta(days=1), d, d + timedelta(days=1)):
            for h, a, x, y in by_day.get(dd, []):
                if (x, y) == (hg, ag):
                    cands.add(h if side == "home" else a)
        # aynı gün aynı skorla biten birden çok maç varsa oy bölünür
        for c in cands:
            votes[c] += 1.0 / len(cands)
    if not votes:
        return None
    (best, v), *rest = votes.most_common(2) + [(None, 0)]
    second = rest[0][1] if rest else 0
    return best if v >= 2 and v >= 2 * second else None


def api_ids():
    """API-Football takım kimlikleri (fetch_apif.py'nin öğrendiği apif/teams.csv): veri adı -> kimlik.
    Lig verisindeki ad ve kupa verisindeki ad ikisi de anahtar; birden çok kimliğe düşen ad atlanır."""
    out, bad = {}, set()
    if not os.path.exists("apif/teams.csv"):
        return {}
    with open("apif/teams.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("League", "Cup"):
            n = (r.get(k) or "").strip()
            if not n or not r.get("ApiId"):
                continue
            if n in out and out[n] != r["ApiId"]:
                bad.add(n)
            out[n] = r["ApiId"]
    for n in bad:
        out.pop(n, None)
    return out


def _read_lib():
    if not os.path.exists(OUT):
        return []
    with open(OUT, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("Name")]


def main():
    today = datetime.now(timezone.utc).date()
    seasons = season_codes(today)
    old_teams = {}
    for r in _read_lib():
        old_teams[r["Name"]] = {"id": r.get("Id") or "", "espn": r.get("Espn") or "", "short": r.get("Short") or "",
                                "abbr": r.get("Abbr") or "", "logo": r.get("Logo") or "",
                                "comps": [c for c in (r.get("Comps") or "").split("|") if c]}
    old_by_id = {t["id"]: (name, t) for name, t in old_teams.items() if t.get("id")}
    # lig takım listeleri günde bir yenilenir (TAM_TARAMA=1 ile her zaman)
    stamp = open(META, encoding="utf-8").read().strip() if os.path.exists(META) else None
    fresh = False
    if stamp and os.environ.get("TAM_TARAMA") != "1":
        try:
            fresh = datetime.now(timezone.utc) - datetime.fromisoformat(stamp.replace("Z", "+00:00")) < timedelta(hours=REFRESH_HOURS)
        except ValueError:
            fresh = False

    teams = {}          # uygulamadaki ad -> kayıt
    unmatched = []
    all_fd = set()
    for div in LEAGUES:
        for s in seasons:
            for r in read_csv(f"{ROOT}/{s}/{div}.csv"):
                all_fd.update((r["HomeTeam"], r["AwayTeam"]))
    for r in read_csv(f"{ROOT}/fixtures.csv"):
        all_fd.update((r["HomeTeam"], r["AwayTeam"]))
    fd_by_norm = {}
    for n in sorted(all_fd):
        fd_by_norm.setdefault(norm(n), n)

    def put(name, rec, comp):
        t = teams.setdefault(name, {**rec, "comps": []})
        for k in ("id", "espn", "short", "abbr", "logo"):
            if not t.get(k) and rec.get(k):
                t[k] = rec[k]
        if comp and comp not in t["comps"]:
            t["comps"].append(comp)

    learned = 0
    fetched = 0
    for div, slug in LEAGUES.items():
        listed = None if fresh else league_teams(slug)
        if listed is not None:
            fetched += 1
        if listed is None:
            # ESPN yanıt vermedi ya da bugün zaten yenilendi: önceki kütüphanedeki bu ligin takımları aynen
            for name, t in old_teams.items():
                if div in t.get("comps", []):
                    put(name, t, div)
            continue
        cur = read_csv(f"{ROOT}/{seasons[0]}/{div}.csv") + [r for r in read_csv(f"{ROOT}/fixtures.csv") if r.get("Div") == div]
        cur_names = {r["HomeTeam"] for r in cur} | {r["AwayTeam"] for r in cur}
        taken = set()
        for rec in listed:
            name = None
            # elle verilen eşleşme (ALIAS) önce: yanlış öğrenilmiş bir ad ALIAS ile düzeltilebilsin
            a = ALIAS.get(norm(rec["espn"]))
            if a in all_fd:
                name = a
            prev = old_by_id.get(rec["id"])
            # önceki kütüphane adı: lig bu sezon başladıysa bu sezonun verisinde olmalı (veri kaynağı takımı yeniden adlandırdıysa eski ad bırakılır)
            if name is None and prev and prev[0] in (cur_names or all_fd):
                name = prev[0]
            if name is None:
                name = fd_by_norm.get(norm(rec["espn"]))
            if name is None and cur:
                name = learn(slug, rec["id"], cur)
                time.sleep(0.15)
                if name:
                    learned += 1
                    print(f"  öğrenildi {div}: {rec['espn']} -> {name}")
            other = teams.get(name, {}).get("id") if name else None
            if name in taken or (other and rec.get("id") and other != rec["id"]):
                # iki farklı ESPN takımı aynı ada eşlenemez (aynı lig ya da başka lig): ikincisi eşlenmemiş sayılır
                print(f"  çakışma {div}: {rec['espn']} -> {name} zaten kullanılıyor")
                name = None
            if name is None:
                # ligde henüz maç yok ya da veri kaynağında yok: ESPN adıyla tutulur
                if cur_names:
                    unmatched.append(f"{div}: {rec['espn']} (id {rec['id']})")
                name = rec["espn"]
            taken.add(name)
            put(name, rec, div)
        time.sleep(0.1)

    # geçmiş sezonların lig takımları (ligden düşen / çıkan takımlar): eski maçlara bakarken de logo görünsün.
    # Lig listeleriyle aynı sıklıkta (günde bir) bakılır; bulunanlar kütüphanede kalır (aşağıdaki kalıcılık).
    # kimliği bilinen ve veri kaynağındaki adla eşlenmiş takım atlanır; yalnızca ESPN adıyla duran (ör. kupadan gelen
    # "Sheffield Wednesday") takımın veri adı ("Sheffield Weds") öğrenilir (aynı kimlik iki ad olursa aşağıda veri adı kalır)
    id_name = {i: n for i, (n, _) in old_by_id.items()}
    id_name.update({t["id"]: n for n, t in teams.items() if t.get("id")})
    known_ids = {i for i, n in id_name.items() if n in all_fd}
    past_added = 0
    if not fresh:
        for div, slug in LEAGUES.items():
            for s in seasons[1:]:
                rows = read_csv(f"{ROOT}/{s}/{div}.csv")
                if not rows:
                    continue
                names = {r["HomeTeam"] for r in rows} | {r["AwayTeam"] for r in rows}
                have = {n for n in names if (teams.get(n) or old_teams.get(n) or {}).get("logo")}
                if have == names:
                    continue  # bu sezonun bütün takımları zaten kütüphanede
                start_year = 2000 + int(s[:2])
                listed = past_league_teams(slug, start_year)
                time.sleep(0.1)
                if not listed:
                    continue
                by_norm = {norm(n): n for n in names}
                for rec in listed:
                    if rec["id"] in known_ids:
                        continue
                    name = None
                    a = ALIAS.get(norm(rec["espn"]))
                    if a in names:
                        name = a
                    if name is None:
                        name = by_norm.get(norm(rec["espn"]))
                    if name is None:
                        name = learn(slug, rec["id"], rows, start_year)
                        time.sleep(0.15)
                    if name is None or (name in teams or name in old_teams) and (teams.get(name) or old_teams.get(name) or {}).get("logo"):
                        if name is None:
                            print(f"  geçmiş sezon eşlenemedi {div} {s}: {rec['espn']} (id {rec['id']})")
                        continue
                    put(name, rec, None)
                    known_ids.add(rec["id"])
                    past_added += 1
                    print(f"  geçmiş sezon {div} {s}: {rec['espn']} -> {name}")
    # bir kez öğrenilen takım kütüphaneden düşmez (ligden düşen takımın eski maçları için logo ve ad):
    # bu sezon hiçbir listede olmayanlar yarışmasız olarak kalır
    ids_now = {x.get("id") for x in teams.values() if x.get("id")}
    for name, t in old_teams.items():
        if name not in teams and not (t.get("id") and t["id"] in ids_now):
            teams[name] = {**{k: v for k, v in t.items() if k != "comps"}, "comps": []}

    # kupa / Avrupa maç dosyalarındaki takımlar (ESPN kimliğiyle; logolar kimlikten)
    espn_to_name = {t["espn"]: n for n, t in teams.items() if t.get("espn")}
    for folder, codes in EVENT_FILES.items():
        for s in seasons:  # 3 yıllık kupa arşivi: ligler gibi 4 sezon
            for code in codes:
                for r in read_csv(f"{ROOT}/{folder}/{s}/{code}.csv"):
                    for side in ("Home", "Away"):
                        espn = r.get(f"{side}Team", "")
                        tid = (r.get(f"{side}Id") or "").strip()
                        if not espn:
                            continue
                        name = espn_to_name.get(espn) or (old_by_id.get(tid) or (None,))[0] \
                            or ALIAS.get(norm(espn)) or fd_by_norm.get(norm(espn)) or espn
                        rec = {"id": tid, "espn": espn, "short": espn, "abbr": "", "logo": LOGO.format(tid) if tid else None}
                        put(name, rec, code if s == seasons[0] else None)

    # TFF verisi (1. Lig ve Türkiye Kupası; ESPN'de yok): adlar fetch_tff.py'nin verdiği adlardır. Takım kütüphanede
    # zaten varsa (ör. Süper Lig'den düşen takım: ESPN kimliği ve logosu) yalnızca yarışma eklenir; yoksa TFF logosuyla eklenir
    tff_logo = {}
    if os.path.exists(f"{ROOT}/tff/clubs.csv"):
        with open(f"{ROOT}/tff/clubs.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("Name") and r.get("Logo"):
                    tff_logo.setdefault(r["Name"], r["Logo"])
    for code, paths in (("T2", [f"{ROOT}/{s}/T2.csv" for s in seasons] + [f"{ROOT}/schedule/{seasons[0]}/T2.csv"]),
                        ("TKF", [f"{ROOT}/cup/{s}/TKF.csv" for s in seasons])):
        for path in paths:
            current = f"/{seasons[0]}/" in path
            for r in read_csv(path):
                for name in (r["HomeTeam"], r["AwayTeam"]):
                    rec = {"espn": name, "short": name, "abbr": "", "logo": tff_logo.get(name)}
                    put(name, rec, code if current else None)

    # aynı ESPN kimliği iki ada bağlanmasın (yanlış öğrenme): lig verisinde olan ad kalır
    by_id = {}
    for name, t in list(teams.items()):
        tid = t.get("id")
        if not tid:
            continue
        if tid in by_id and by_id[tid] != name:
            keep, drop = (by_id[tid], name) if by_id[tid] in all_fd else (name, by_id[tid])
            teams[keep]["comps"] = sorted(set(teams[keep]["comps"]) | set(teams[drop]["comps"]))
            teams.pop(drop, None)
            by_id[tid] = keep
        else:
            by_id[tid] = name

    check_logos(teams)
    for t in teams.values():
        t["comps"] = sorted(t.get("comps", []))
        for k in [k for k, v in t.items() if v in (None, "")]:
            t.pop(k)
    if not teams:
        print("Takım kütüphanesi boş kaldı; eski dosya korunuyor")
        return 1
    apis = api_ids()
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for name, t in sorted(teams.items()):
            w.writerow({"Name": name, "Espn": t.get("espn", ""), "Id": t.get("id", ""), "Short": t.get("short", ""),
                        "Abbr": t.get("abbr", ""), "Logo": t.get("logo", ""), "Comps": "|".join(t.get("comps", [])),
                        "ApiId": apis.get(name) or apis.get(t.get("espn", ""), "")})
    # yenileme damgası yalnızca bütün lig listeleri alındıysa (ESPN hata verdiyse bir sonraki çalışmada yeniden denenir)
    if not fresh and fetched == len(LEAGUES):
        with open(META, "w", encoding="utf-8") as f:
            f.write(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
    # eşlenemeyenler listesi yalnızca lig listeleri işlendiğinde yazılır (ara çalışmalar boş listeyle ezmesin)
    if not fresh and fetched:
        with open(f"{ROOT}/teams_unmatched.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(unmatched))
    print(f"Takım kütüphanesi: {len(teams)} takım, {learned} yeni eşleşme öğrenildi, {past_added} geçmiş sezon takımı eklendi, "
          f"{len(unmatched)} eşlenemeyen"
          + (" (lig listeleri bugün zaten yenilenmişti)" if fresh else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
