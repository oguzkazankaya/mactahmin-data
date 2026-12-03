#!/usr/bin/env python3
"""
Oyuncu profilleri: dahil edilen lig ve kupalardaki her oyuncunun kimlik bilgileri ve bu sezonki maç maç
istatistikleri (ESPN).

Güncellik kuralları (artımlı; her çalışmada yalnızca gereken çekilir):
  - Biten maçın özeti bir kez çekilir, oyuncu satırları apps/<KOD>.csv'ye yazılır (biten maç değişmez).
    Ayrıştırıcı kuralı değişirse PARSER_V artırılır: eski sürümle yazılmış maçlar yeniden çekilir.
  - Lig maç günleri ESPN takviminden okunur; bir gün yalnızca o günün bütün maçları bittiyse "tamam" sayılır,
    tamamlanmayan ve son 3 gün her çalışmada yeniden taranır (ertelenen / geç biten maçlar kaçmasın).
  - Avrupa ve yerel kupa maçları zaten fetch_euro.py'nin CSV'lerinde (Id, Status=post): oradan okunur.
  - Kadrolar (yaş, boy, uyruk, forma no, mevki) günde bir (günün ilk çalışması) ya da dosyası olmayan takım için.
  - Takım dosyası yalnızca içeriği değiştiyse yeniden yazılır (git geçmişi şişmesin, uygulama gereksiz indirmesin).

Çıktı (data/players/<sezon>/):
  apps/<KOD>.csv     Event,Date,Team,Opp,Venue,GF,GA,Player,Name,Pos,No,Start,Min,G,A,Sh,SoT,YC,RC,Sav,GC,FC,FS,Off
                     (Min: değişiklik / kırmızı kart dakikalarından hesaplanır, uzatmalı maçta 120)
  rosters.csv        Team,Player,Name,Short,Pos,No,Age,Dob,Height(cm),Weight(kg),Nation,NatCode
  team/<TakımId>.json  uygulamanın okuduğu takım dosyası: kadro + her oyuncunun bütün sezon maçları (bütün takımlarıyla)
  index.csv          Player,Name,Team,Pos  (arama için)
  days.txt           taranıp tamamlanan lig maç günleri

Yalnızca standart kütüphane kullanır.
"""
import csv
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
LONDON = ZoneInfo("Europe/London")
LEAGUES = {"T1": "tur.1", "E0": "eng.1", "SP1": "esp.1", "D1": "ger.1", "I1": "ita.1", "F1": "fra.1",
           "E1": "eng.2", "SP2": "esp.2", "D2": "ger.2", "I2": "ita.2", "F2": "fra.2"}
EURO = {"UCL": "uefa.champions", "UEL": "uefa.europa", "UECL": "uefa.europa.conf"}
CUPS = {"FAC": "eng.fa", "EFL": "eng.league_cup", "CDR": "esp.copa_del_rey",
        "DFB": "ger.dfb_pokal", "CIT": "ita.coppa_italia", "CDF": "fra.coupe_de_france"}
SLUG = {**LEAGUES, **EURO, **CUPS}
PARSER_V = 2  # 2: penaltı golü kırmızı kart sanılıyordu (dakikalar kısa)
# oyuncunun adı / mevkii / forma numarası her satırda tekrarlanmasın diye ayrı dosyada (seen.csv: son göründüğü maçtaki)
SEEN_FIELDS = ["Player", "Name", "Pos", "No", "Date", "Photo"]
APP_FIELDS = ["Event", "Date", "Team", "Opp", "Venue", "GF", "GA", "Player", "Start", "Min",
              "G", "A", "Sh", "SoT", "YC", "RC", "Sav", "GC", "FC", "FS", "Off", "V"]
ROSTER_FIELDS = ["Team", "Player", "Name", "Short", "Pos", "No", "Age", "Dob", "Height", "Weight", "Nation", "NatCode", "Photo"]
STAT = {"G": "totalGoals", "A": "goalAssists", "Sh": "totalShots", "SoT": "shotsOnTarget", "YC": "yellowCards",
        "RC": "redCards", "Sav": "saves", "GC": "goalsConceded", "FC": "foulsCommitted", "FS": "foulsSuffered",
        "Off": "offsides"}
# bir çalışmada çekilecek en fazla maç özeti (adım zaman aşımına düşmesin; kalanı sonraki çalışmada)
MAX_EVENTS = int(os.environ.get("OYUNCU_MAKS", "2500"))
RECENT_DAYS = 3


RED_KINDS = {"red-card", "yellow-red-card", "second-yellow-card"}
RED_TEXTS = {"red card", "yellow red card", "second yellow card", "second yellow"}


def get(url, tries=3, missing=None):
    """404 için `missing` döner (kalıcı yok), ağ hatasında None."""
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return missing
            print(f"  hata ({i + 1}/{tries}) {url}: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"  hata ({i + 1}/{tries}) {url}: {e}")
        time.sleep(2 + 3 * i)
    return None


def full_scan():
    return os.environ.get("TAM_TARAMA") == "1" or datetime.now(timezone.utc).hour < 3


def season_start(today):
    return today.year if today.month >= 7 else today.year - 1


def season_code(y):
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_if_changed(path, text):
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if old == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def csv_text(fields, rows):
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def minute(display):
    m = re.match(r"\s*(\d+)", display or "")
    return int(m.group(1)) if m else None


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0
    return int(f) if f == f else 0  # NaN -> 0


def parse_summary(js, eid):
    """Maç özeti -> oyuncu satırları. Bitmemiş ya da kadrosu olmayan maç için None."""
    if not js:
        return None
    try:
        comp = js["header"]["competitions"][0]
    except (KeyError, IndexError, TypeError):
        return None
    st = comp.get("status", {}).get("type", {})
    if not st.get("completed"):
        return None
    rosters = js.get("rosters") or []
    # eksik kadro (bazı alt lig kupa maçlarında yalnızca golcüler yazılır): ilk 11'i belli olmayan maç alınmaz
    if len(rosters) != 2 or not all(sum(1 for p in r.get("roster") or [] if p.get("starter")) >= 10 for r in rosters):
        return None
    score = {}
    for c in comp.get("competitors", []):
        score[str(c.get("id"))] = num(c.get("score"))
    day = (comp.get("date") or "")[:16]
    try:
        d = datetime.strptime(day, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc).astimezone(LONDON).date()
    except ValueError:
        return None
    events = js.get("keyEvents") or []
    extra = any((e.get("period") or {}).get("number", 0) in (3, 4) for e in events if not e.get("shootout"))
    end = 120 if extra else 90
    sub_in, sub_out, sent_off = {}, {}, {}
    for e in events:
        if e.get("shootout"):
            continue
        kind = ((e.get("type") or {}).get("type") or "").lower()
        text = ((e.get("type") or {}).get("text") or "").lower()
        mn = minute((e.get("clock") or {}).get("displayValue"))
        if mn is None:
            continue
        mn = min(mn, end)
        parts = [str(((p or {}).get("athlete") or {}).get("id") or "") for p in e.get("participants") or []]
        if kind == "substitution" or text == "substitution":
            if len(parts) >= 2:
                sub_in.setdefault(parts[0], mn)
                sub_out.setdefault(parts[1], mn)
        elif kind in RED_KINDS or text in RED_TEXTS:
            if parts and parts[0]:
                sent_off.setdefault(parts[0], mn)
    rows = []
    for r in rosters:
        team = str((r.get("team") or {}).get("id") or "")
        other = [x for x in rosters if x is not r][0]
        opp = str((other.get("team") or {}).get("id") or "")
        venue = "H" if r.get("homeAway") == "home" else "A"
        for p in r.get("roster") or []:
            a = p.get("athlete") or {}
            pid = str(a.get("id") or "")
            if not pid:
                continue
            starter = bool(p.get("starter"))
            st = {s.get("name"): s.get("value") for s in p.get("stats") or []}
            played = starter or bool(p.get("subbedIn"))
            if not played:
                continue  # yedek kulübesinde kaldı
            start = 0 if starter else sub_in.get(pid)
            stop = min(x for x in (sub_out.get(pid), sent_off.get(pid), end) if x is not None)
            if start is None:
                mins = ""  # oyuna girdi ama dakikası bilinmiyor
            else:
                mins = max(1, stop - start) if stop > start else 1
            row = {"Event": eid, "Date": d.isoformat(), "Team": team, "Opp": opp, "Venue": venue,
                   "GF": score.get(team, 0), "GA": score.get(opp, 0), "Player": pid,
                   "Name": a.get("displayName") or "", "Pos": ((p.get("position") or {}).get("abbreviation") or ""),
                   "No": p.get("jersey") or "", "Start": 1 if starter else 0, "Min": mins, "V": PARSER_V,
                   "Photo": 1 if (a.get("headshot") or {}).get("href") else ""}
            for k, name in STAT.items():
                row[k] = num(st.get(name))
            rows.append(row)
    return rows


def league_events(code, slug, today, done_days, start_year):
    """Lig: takvimdeki bugüne kadarki maç günlerinden biten maçlar (kimlik -> gün) ve bütün maçları bitmiş,
    en az RECENT_DAYS gün önceki günler (bu günler maçları gerçekten kaydedilince "tamam" sayılır)."""
    first = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={today:%Y%m%d}")
    cal = first
    if today >= date(start_year + 1, 6, 1):
        # sezon bitince ESPN takvimi yeni sezona geçebilir: sezon ortasındaki bir günün takvimi okunur
        cal = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={start_year + 1}0115")
    days = set()
    for lg in (cal or {}).get("leagues", []):
        for c in lg.get("calendar", []) or []:
            if isinstance(c, str):
                try:
                    days.add(datetime.strptime(c[:10], "%Y-%m-%d").date())
                except ValueError:
                    pass
    lo = date(start_year, 7, 1)
    todo = sorted(d for d in days if lo <= d <= today
                  and ((code, d.isoformat()) not in done_days or (today - d).days < RECENT_DAYS))
    out, complete_days = {}, set()

    def day(d):
        js = first if d == today else get(
            f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d:%Y%m%d}")
        return d, js

    with ThreadPoolExecutor(6) as ex:
        for d, js in ex.map(day, todo):
            if js is None:
                continue
            complete = True
            for e in js.get("events") or []:
                st = ((e.get("status") or {}).get("type") or {})
                name = st.get("name") or ""
                if st.get("completed") and "CANCELED" not in name and "POSTPONED" not in name:
                    out[str(e.get("id"))] = d
                elif st.get("state") != "post":
                    complete = False
            if complete and (today - d).days >= RECENT_DAYS:
                complete_days.add(d)
    return out, complete_days


def cup_events(code, sc):
    folder = "euro" if code in EURO else "cup"
    out = {}
    for r in read_csv(f"{ROOT}/{folder}/{sc}/{code}.csv"):
        if r.get("Status") == "post" and r.get("Id"):
            try:
                out[r["Id"]] = datetime.strptime(r.get("Date", ""), "%d/%m/%Y").date()
            except ValueError:
                out[r["Id"]] = None
    return out


def roster(team_id, slug):
    js = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams/{team_id}/roster")
    if not js:
        return None
    rows = []
    for a in js.get("athletes") or []:
        pid = str(a.get("id") or "")
        if not pid:
            continue
        dob = (a.get("dateOfBirth") or "")[:10]
        rows.append({"Team": str(team_id), "Player": pid, "Name": a.get("displayName") or "",
                     "Short": a.get("shortName") or "",
                     "Pos": ((a.get("position") or {}).get("abbreviation") or ""), "No": a.get("jersey") or "",
                     "Age": a.get("age") or "", "Dob": dob,
                     # ESPN boyu inç, kiloyu libre verir
                     "Height": round(num(a.get("height")) * 2.54) or "", "Weight": round(num(a.get("weight")) * 0.4536) or "",
                     "Nation": a.get("citizenship") or "",
                     "NatCode": ((a.get("citizenshipCountry") or {}).get("abbreviation") or ""),
                     # ESPN'de fotoğrafı olan oyuncu (uygulama yalnızca bunlar için görsel ister)
                     "Photo": 1 if (a.get("headshot") or {}).get("href") else ""})
    return rows


def team_slug(comps):
    cs = [c for c in comps.split("|") if c]
    for c in cs:
        if c in LEAGUES:
            return LEAGUES[c]
    for c in cs:
        if c in EURO:
            return EURO[c]
    return None  # yalnızca kupada oynayan alt lig takımı: ESPN kadrosu yok, oyuncular maç özetlerinden gelir


def main():
    today = datetime.now(LONDON).date()
    y = season_start(today)
    # geçmiş sezon (ör. OYUNCU_SEZON=2024): yalnızca maç satırları (geçmiş kadrolar ESPN'de yok); tahmin ölçümü için
    past = os.environ.get("OYUNCU_SEZON")
    if past:
        y = int(past)
        today = min(today, date(y + 1, 6, 30))
    sc = season_code(y)
    base = f"{os.environ.get('OYUNCU_KOK', ROOT)}/players/{sc}"
    os.makedirs(f"{base}/apps", exist_ok=True)
    os.makedirs(f"{base}/team", exist_ok=True)

    # --- maçlar ---
    done_days = set()
    if os.path.exists(f"{base}/days.txt"):
        with open(f"{base}/days.txt", encoding="utf-8") as f:
            for line in f:
                p = line.split()
                if len(p) == 2:
                    done_days.add((p[0], p[1]))
    apps = {}
    for code in SLUG:
        apps[code] = read_csv(f"{base}/apps/{code}.csv")
    seen = {r["Player"]: r for r in read_csv(f"{base}/seen.csv")}

    def note(r):
        old_r = seen.get(r["Player"])
        if not r.get("Name"):
            return
        # yedekten giren oyuncunun maç mevkii "SUB": gerçek mevkii bilinen bir maçtan alınır
        real = lambda pos: pos not in ("SUB", "", None)
        if old_r is None or r["Date"] >= old_r.get("Date", ""):
            new = {k: r.get(k, "") for k in SEEN_FIELDS}
            if not real(new["Pos"]) and old_r and real(old_r.get("Pos")):
                new["Pos"] = old_r["Pos"]
            if "Photo" not in r and old_r:  # fotoğraf bilgisi taşımayan eski satır
                new["Photo"] = old_r.get("Photo", "")
            seen[r["Player"]] = new
        elif not real(old_r.get("Pos")) and real(r.get("Pos")):
            old_r["Pos"] = r["Pos"]

    for rows in apps.values():
        for r in rows:
            note(r)  # eski biçimdeki dosyalardan geçiş
    have = {}
    for code, rows in apps.items():
        for r in rows:
            if str(r.get("V")) == str(PARSER_V):
                have[r["Event"]] = code
    # özeti olup kadrosu yayımlanmamış maçlar (çoğu alt lig kupa maçı): bir hafta denendikten sonra bırakılır
    nodata = set()
    if os.path.exists(f"{base}/nodata.txt"):
        with open(f"{base}/nodata.txt", encoding="utf-8") as f:
            nodata = {line.strip() for line in f if line.strip()}
    wanted, when, day_events = {}, {}, {}
    for code, slug in LEAGUES.items():
        evs, complete_days = league_events(code, slug, today, done_days, y)
        for eid, d in evs.items():
            wanted[eid] = code
            when[eid] = d
            day_events.setdefault((code, d.isoformat()), []).append(eid)
        for d in complete_days:
            day_events.setdefault((code, d.isoformat()), [])
    for code in list(EURO) + list(CUPS):
        for eid, d in cup_events(code, sc).items():
            wanted[eid] = code
            when[eid] = d
    todo = [(eid, code) for eid, code in wanted.items() if eid not in have and eid not in nodata]
    todo.sort(key=lambda x: int(x[0]) if x[0].isdigit() else 0, reverse=True)  # yeniler önce
    if len(todo) > MAX_EVENTS:
        print(f"{len(todo)} maç bekliyor; bu çalışmada {MAX_EVENTS} tanesi çekiliyor (kalanı sonraki çalışmada)")
        todo = todo[:MAX_EVENTS]

    def fetch(item):
        eid, code = item
        js = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{SLUG[code]}/summary?event={eid}", missing={})
        return eid, code, js is not None, parse_summary(js, eid)

    added = 0
    with ThreadPoolExecutor(8) as ex:
        for eid, code, answered, rows in ex.map(fetch, todo):
            if rows is None:
                d = when.get(eid)
                if answered and d is not None and (today - d).days > 7:
                    nodata.add(eid)
                continue
            apps[code] = [r for r in apps[code] if r["Event"] != eid] + rows
            for r in rows:
                note(r)
            have[eid] = code
            added += 1
    # lig günü ancak bütün maçları kaydedildiyse (ya da kadrosuz diye bırakıldıysa) bir daha taranmaz
    for (code, d), eids in day_events.items():
        if (today - date.fromisoformat(d)).days >= RECENT_DAYS and all(e in have or e in nodata for e in eids):
            done_days.add((code, d))
    for code, rows in apps.items():
        if not rows:
            continue
        rows.sort(key=lambda r: (r["Date"], r["Event"], r["Team"], -int(r["Start"]), r["Player"]))
        write_if_changed(f"{base}/apps/{code}.csv", csv_text(APP_FIELDS, rows))
    write_if_changed(f"{base}/seen.csv", csv_text(SEEN_FIELDS, sorted(seen.values(), key=lambda r: int(r["Player"]) if r["Player"].isdigit() else 0)))
    write_if_changed(f"{base}/days.txt", "".join(f"{c} {d}\n" for c, d in sorted(done_days)))
    write_if_changed(f"{base}/nodata.txt", "".join(f"{e}\n" for e in sorted(nodata)))
    print(f"maç özetleri: {added} yeni, toplam {sum(len({r['Event'] for r in v}) for v in apps.values())} maç")

    if past:
        return 0

    # --- kadrolar ---
    teams = read_csv(f"{ROOT}/teams.csv")
    old = {}
    for r in read_csv(f"{base}/rosters.csv"):
        old.setdefault(r["Team"], []).append(r)
    jobs = []
    for t in teams:
        slug = team_slug(t.get("Comps") or "")
        if slug and t.get("Id") and (full_scan() or t["Id"] not in old):
            jobs.append((t["Id"], slug))
    fetched = 0
    with ThreadPoolExecutor(8) as ex:
        for (tid, _), rows in zip(jobs, ex.map(lambda j: roster(*j), jobs)):
            if rows:  # boş / hatalı yanıt eski kadroyu silmesin
                old[tid] = rows
                fetched += 1
    ros = [r for tid in sorted(old, key=lambda x: int(x) if x.isdigit() else 0) for r in old[tid]]
    write_if_changed(f"{base}/rosters.csv", csv_text(ROSTER_FIELDS, ros))
    print(f"kadrolar: {fetched}/{len(jobs)} takım yenilendi, {len(ros)} oyuncu")

    # --- takım dosyaları ---
    meta = {t["Id"]: t for t in teams if t.get("Id")}
    logs = {}
    seen_for = {}
    last_info = seen
    for code, rows in apps.items():
        for r in rows:
            pid = r["Player"]
            logs.setdefault(pid, []).append([r["Event"], r["Date"], code, r["Team"], r["Opp"], r["Venue"],
                                             int(r["GF"]), int(r["GA"]), int(r["Start"]),
                                             int(r["Min"]) if str(r["Min"]).isdigit() else None,
                                             *[int(r[k]) for k in ("G", "A", "Sh", "SoT", "YC", "RC", "Sav", "GC")]])
            seen_for.setdefault(r["Team"], set()).add(pid)
    for v in logs.values():
        v.sort(key=lambda x: (x[1], x[0]))
    in_roster = {}
    for tid, rows in old.items():
        for r in rows:
            in_roster[r["Player"]] = tid
    index = []
    written = 0
    team_ids = set(old) | set(seen_for)
    for tid in team_ids:
        players = []
        squad = {r["Player"]: r for r in old.get(tid, [])}
        for pid, r in squad.items():
            players.append({"id": pid, "name": r["Name"], "short": r["Short"], "pos": r["Pos"], "no": r["No"],
                            "age": num(r["Age"]) or None, "dob": r["Dob"] or None,
                            "h": num(r["Height"]) or None, "w": num(r["Weight"]) or None,
                            "nat": r["Nation"] or None, "natc": r["NatCode"] or None,
                            **({"ph": 1} if r.get("Photo") or seen.get(pid, {}).get("Photo") else {}),
                            "log": logs.get(pid, [])})
        # kadroda olmayan ama bu sezon bu takımda oynamış oyuncular (ayrılan, kiralık giden ya da kadrosu
        # yayımlanmayan takım): son maç bilgisiyle
        for pid in sorted(seen_for.get(tid, set()) - set(squad)):
            li = last_info.get(pid, {})
            players.append({"id": pid, "name": li.get("Name", ""), "short": None, "pos": li.get("Pos") if li.get("Pos") not in ("SUB", "", None) else None,
                            "no": li.get("No") or None, "left": bool(old.get(tid)) and in_roster.get(pid) != tid,
                            "now": in_roster.get(pid) if in_roster.get(pid) not in (None, tid) else None,
                            **({"ph": 1} if li.get("Photo") else {}),
                            "log": logs.get(pid, [])})
        if not players:
            continue
        m = meta.get(tid, {})
        doc = {"team": tid, "name": m.get("Name") or "", "season": sc, "players": players}
        if write_if_changed(f"{base}/team/{tid}.json", json.dumps(doc, ensure_ascii=False, separators=(",", ":"))):
            written += 1
        for p in players:
            if not p.get("left") and not p.get("now"):
                index.append({"Player": p["id"], "Name": p["name"], "Team": tid, "Pos": p.get("pos") or ""})
    index.sort(key=lambda r: (r["Name"], r["Player"]))
    write_if_changed(f"{base}/index.csv", csv_text(["Player", "Name", "Team", "Pos"], index))
    print(f"takım dosyaları: {written} değişti / {len(team_ids)} takım, dizinde {len(index)} oyuncu")
    return 0


if __name__ == "__main__":
    sys.exit(main())
