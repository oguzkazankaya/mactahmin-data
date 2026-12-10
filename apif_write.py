"""API-Football kaydından uygulamanın ve sitenin okuduğu data/ dosyalarını yazar (yalnızca süren sezon).

Geçmiş sezonların dosyalarına dokunulmaz (donmuş arşiv). Dosya biçimleri eski kaynaklarınkiyle aynıdır; uygulamanın
eski sürümleri de aynen okur:
  data/<sezon>/<LİG>.csv            oynanmış lig maçları (football-data sütunları + oranlar)
  data/fixtures.csv                 önümüzdeki günlerin lig maçları ve oranları
  data/schedule/<sezon>/<LİG>.csv   bütün sezon fikstürü
  data/euro|cup/<sezon>/<KOD>.csv   Avrupa ve yerel kupalar
  data/euro/<sezon>/<KOD>_table.csv lig aşaması puan tablosu
  data/standings/<sezon>/<LİG>.csv  resmi puan durumu (puan silme cezaları, Zone: API açıklamasından sıranın anlamı)
  data/teams.csv                    takım kütüphanesi (Id ve ApiId: API takım kimliği)
  data/players/<sezon>/...          kadrolar, oyuncu bilgileri ve maç maç oyuncu istatistikleri
  data/corrections.csv, verify.txt, updated.txt
"""
import csv
import json
import os
import shutil
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

import fetch_apif as A

ODDS_FIELDS = ["AvgH", "AvgD", "AvgA", "Avg>2.5", "Avg<2.5", "AHh", "AvgAHH", "AvgAHA",
               "B365H", "B365D", "B365A", "B365>2.5", "B365<2.5", "B365AHH", "B365AHA",
               # motorun piyasa beklentisi ve öneri süzgeci: bütün pazarların ortalama oranları (fetch_apif.market_book);
               # Mk12: maç günü oranları (maça 12 saatten az kala alınan ilk defter, fetch_apif.keep_matchday)
               "Mk", "Mk12",
               # Pk: forumda paylaşılabilen, oranı açılmış seçenekler (fetch_apif.pick_book); yalnızca oynanmamış maçta
               "Pk"]
LEAGUE_OUT = A.LEAGUE_FIELDS + ODDS_FIELDS
POS = {"goalkeeper": "G", "defender": "D", "midfielder": "M", "attacker": "F", "g": "G", "d": "D", "m": "M", "f": "F"}
MEDIA = "https://media.api-sports.io/football"


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_rows(path, fields, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def london(r):
    return A.kickoff(r).astimezone(A.LONDON)


def league_name(names, tid, api_name):
    return A.team_name(names, tid, api_name, "League")


def cup_name(names, tid, api_name):
    return A.team_name(names, tid, api_name, "Cup")


def regular(code, r):
    return A.stage_of(code, r["r"]) == ""


# ---------------------------------------------------------------- ligler

def write_leagues(stores, names, cur, data, odds, now, log):
    sc = A.season_code(cur)
    fixtures, n_odds = [], 0
    today = now.astimezone(A.LONDON).date()
    for code in A.DOMESTIC:
        rows = sorted((r for r in stores.get((cur, code), {}).values() if regular(code, r)), key=lambda r: (r["d"], r["id"]))
        if not rows:
            continue
        path = os.path.join(data, sc, f"{code}.csv")
        # eski dosyadaki oranlar korunur (geçiş öncesi maçlar; tahmin isabet ölçümü piyasa oranıyla karşılaştırır)
        old = {(o.get("HomeTeam"), o.get("AwayTeam")): o for o in read_rows(path)}
        played, sched = [], []
        for r in rows:
            loc = london(r)
            home, away = league_name(names, *r["h"]), league_name(names, *r["a"])
            row = {"Div": code, "Date": loc.strftime("%d/%m/%Y"), "Time": loc.strftime("%H:%M"), "HomeTeam": home, "AwayTeam": away}
            o = odds.get(str(r["id"]))
            if o:
                row.update({k: o[k] for k in ODDS_FIELDS if k in o})
                n_odds += 1
            elif (home, away) in old:
                row.update({k: old[(home, away)].get(k, "") for k in ODDS_FIELDS})
            fin = r["st"] in A.FINISHED and r["g"][0] is not None
            status = ("post" if fin else "postponed" if r["st"] in A.DEAD else "in" if r["st"] in A.LIVE else "pre")
            if r["st"] in ("CANC", "AWD", "WO") and not fin:
                continue
            sched.append({"Date": row["Date"], "Time": row["Time"], "HomeTeam": home, "AwayTeam": away, "Status": status,
                          "TimeValid": 0 if r["st"] == "TBD" else 1})
            if fin:
                hg, ag = r["g"]
                row.update({"FTHG": hg, "FTAG": ag, "FTR": "H" if hg > ag else "A" if ag > hg else "D"})
                if r["ht"][0] is not None:
                    hh, ha = r["ht"]
                    row.update({"HTHG": hh, "HTAG": ha, "HTR": "H" if hh > ha else "A" if ha > hh else "D"})
                if "det" in r:
                    row.update({"HS": A.st_of(r, 0, "sh"), "AS": A.st_of(r, 1, "sh"),
                                "HST": A.st_of(r, 0, "sot"), "AST": A.st_of(r, 1, "sot"),
                                "HF": A.st_of(r, 0, "fo"), "AF": A.st_of(r, 1, "fo"),
                                "HC": A.st_of(r, 0, "co"), "AC": A.st_of(r, 1, "co"),
                                "HxG": A.st_of(r, 0, "xg"), "AxG": A.st_of(r, 1, "xg")})
                    if r["det"]["ev"] or r["det"]["s"]:
                        hy, ay, hr, ar = A.cards(r, False)
                        row.update({"HY": hy, "AY": ay, "HR": hr, "AR": ar})
                row.pop("Pk", None)
                played.append(row)
            elif r["st"] not in A.DEAD and today - timedelta(days=1) <= loc.date() <= today + timedelta(days=8):
                fixtures.append(row)
        write_rows(path, LEAGUE_OUT, played)
        write_rows(os.path.join(data, "schedule", sc, f"{code}.csv"),
                   ["Date", "Time", "HomeTeam", "AwayTeam", "Status", "TimeValid"], sched)
    fixtures.sort(key=lambda x: (datetime.strptime(x["Date"], "%d/%m/%Y"), x["Time"], x["Div"]))
    write_rows(os.path.join(data, "fixtures.csv"), LEAGUE_OUT, fixtures)
    log.append(f"ligler yazıldı: {len(fixtures)} yaklaşan maç, {n_odds} maçta API oranı")


# ---------------------------------------------------------------- puan durumları

def euro_note(rank):
    if rank <= 8:
        return "Qualifies for round of 16"
    if rank <= 16:
        return "Knockout phase playoffs - seeded"
    if rank <= 24:
        return "Knockout phase playoffs - unseeded"
    return "Eliminated"


def zone_code(desc):
    """Puan durumundaki sıranın anlamı: API-Football standings 'description' alanından (resmi veri; elle kural yok).
    Kodlar uygulamadaki core/Zones.kt Zone.code ile aynı; tanınmayan açıklama boş (renk çizilmez)."""
    d = (desc or "").strip().lower()
    if not d:
        return ""
    play = any(k in d for k in ("play off", "play-off", "playoff", "play out", "play-out"))
    if "relegation" in d or "play out" in d or "play-out" in d:
        return "rel" if d.startswith("relegation") and not play else "relpo"
    if "champions league" in d:
        return "uclq" if "qualif" in d else "ucl"
    if "europa league" in d:
        return "uelq" if "qualif" in d else "uel"
    if "conference league" in d:
        return "ueclq" if "qualif" in d or play else "uecl"
    if "promotion" in d:
        return "propo" if play else "pro"
    if "qualif" in d or play:
        return "eurq"
    return ""


def write_tables(names, cur, data, stand):
    sc = A.season_code(cur)
    for code, m in stand.items():
        tables = m.get("tables") or []
        if not tables:
            continue
        if code in A.DOMESTIC:
            out = []
            for rank, tid, nm, p, w, d, l, gf, ga, pts, desc, grp in sorted(tables[0], key=lambda x: x[0] or 99):
                ded = max(0, 3 * (w or 0) + (d or 0) - (pts or 0))
                # Zone: sıranın anlamı (Avrupa kupası, yükselme, küme düşme), API'nin açıklamasından
                out.append({"Team": league_name(names, tid, nm), "P": p, "W": w, "D": d, "L": l, "GF": gf, "GA": ga,
                            "Pts": pts, "Deductions": ded, "Zone": zone_code(desc)})
            write_rows(os.path.join(data, "standings", sc, f"{code}.csv"),
                       ["Team", "P", "W", "D", "L", "GF", "GA", "Pts", "Deductions", "Zone"], out)
        elif code in A.EURO:
            big = max(tables, key=len)
            out = [{"Rank": rank, "Team": cup_name(names, tid, nm), "P": p, "W": w, "D": d, "L": l, "GF": gf, "GA": ga,
                    "GD": (gf or 0) - (ga or 0), "Pts": pts, "Note": euro_note(rank or 99)}
                   for rank, tid, nm, p, w, d, l, gf, ga, pts, desc, grp in sorted(big, key=lambda x: x[0] or 99)]
            write_rows(os.path.join(data, "euro", sc, f"{code}_table.csv"),
                       ["Rank", "Team", "P", "W", "D", "L", "GF", "GA", "GD", "Pts", "Note"], out)


# ---------------------------------------------------------------- takım kütüphanesi

LIB_FIELDS = ["Name", "Espn", "Id", "Short", "Abbr", "Logo", "Comps", "ApiId"]


def write_library(stores, names, cur, data):
    """Uygulamadaki ad -> görünen ad, kısa ad, API kimliği, logo, yarışmalar. Var olan takımların adları korunur
    (uygulamadaki ad eşlemesi bozulmasın); yeni takım API adıyla eklenir. "Espn" sütunu tarihsel adıyla kalır:
    eski sürümler bu başlığı okuyor, içinde artık görünen tam ad var."""
    path = os.path.join(data, "teams.csv")
    lib = {r["Name"]: r for r in read_rows(path)}
    by_api = {}
    for n, r in lib.items():
        if (r.get("ApiId") or "").strip().isdigit():
            by_api.setdefault(int(r["ApiId"]), n)
    comps = {}
    for (s, code), st in stores.items():
        # milli takımlar bütün sezonlardan (geçen yazın Dünya Kupası takımları da bayraklarıyla görünsün)
        if s != cur and code not in A.NATIONAL:
            continue
        for r in st.values():
            stg = A.stage_of(code, r["r"])
            if stg is None or stg.startswith("?"):
                continue
            for tid, nm in (r["h"], r["a"]):
                key = (league_name if code in A.DOMESTIC else cup_name)(names, tid, nm)
                comps.setdefault(tid, {"name": key, "api": nm, "c": set(), "nat": code in A.NATIONAL})
                if code in A.DOMESTIC:
                    comps[tid]["name"] = key   # lig adı önceliklidir
                if s == cur:
                    comps[tid]["c"].add(code)
    for tid, x in comps.items():
        name = by_api.get(tid) or x["name"]
        r = lib.get(name)
        if r is None:
            # milli takımın görünen adı Türkçe (API adı İngilizce)
            shown = name if x["nat"] else x["api"]
            r = {"Name": name, "Espn": shown, "Short": shown, "Abbr": ""}
            lib[name] = r
        r["ApiId"] = tid
        if x["c"] or not x["nat"]:
            r["Comps"] = "|".join(sorted(x["c"]))
        elif not r.get("Comps"):
            r["Comps"] = ""
    for r in lib.values():
        api = str(r.get("ApiId") or "").strip()
        r["Id"] = api
        r["Logo"] = f"{MEDIA}/teams/{api}.png" if api else ""
    write_rows(path, LIB_FIELDS, [lib[k] for k in sorted(lib, key=str.lower)])
    return {int(r["ApiId"]): n for n, r in lib.items() if str(r.get("ApiId") or "").strip().isdigit()}


# ---------------------------------------------------------------- oyuncular

def full_name(pr, fallback):
    fn, ln = (pr.get("fn") or "").strip(), (pr.get("ln") or "").strip()
    if fn and ln and len(ln) <= 24:
        return f"{fn.split()[0]} {ln}"
    return pr.get("n") or fallback


def years(dob, today):
    try:
        b = date.fromisoformat(dob)
    except (TypeError, ValueError):
        return None
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


def write_players(stores, names, cur, data, squads, prof, lib_names, now, log):
    sc = A.season_code(cur)
    root = os.path.join(data, "players", sc)
    today = now.astimezone(A.LONDON).date()
    logs = {}      # (takım, oyuncu) -> maç satırları
    seen = {}      # oyuncu -> {ad, mevki}
    for (s, code), st in stores.items():
        if s != cur:
            continue
        for r in st.values():
            pl = (r.get("det") or {}).get("pl")
            if not pl or r["st"] not in A.FINISHED or A.stage_of(code, r["r"]) is None:
                continue
            day = london(r).date().isoformat()
            for side, (tid, opp) in enumerate(((r["h"][0], r["a"][0]), (r["a"][0], r["h"][0]))):
                gf, ga = (r["g"][0], r["g"][1]) if side == 0 else (r["g"][1], r["g"][0])
                for row in pl.get(str(tid), []):
                    pid, nm, mins, pos, sub, g, a, sh, sot, sav, conc, yc, rc = row[:13]
                    rating = row[13] if len(row) > 13 else None
                    more = row[14] if len(row) > 14 else None
                    if not pid:
                        continue
                    # 19. alan: maç puanı (0-10, yoksa null) — form grafiği; 20. alan: ayrıntılı istatistik
                    # (fetch_apif._detail_stats sırası; eski kayıtta null)
                    logs.setdefault((tid, pid), []).append(
                        [str(r["id"]), day, code, str(tid), str(opp), "H" if side == 0 else "A", gf, ga,
                         0 if sub else 1, mins, g, a, sh, sot, yc, rc, sav, conc if (pos or "").upper() == "G" else 0,
                         rating, more])
                    x = seen.setdefault(pid, {"n": nm, "pos": {}})
                    if pos:
                        x["pos"][pos] = x["pos"].get(pos, 0) + 1
    in_squad = {}
    for tid, sq in squads.items():
        for p in sq.get("p") or []:
            if p[0]:
                in_squad.setdefault(p[0], int(tid))
    teams = {int(t) for t in squads} | {t for t, _ in logs}
    if os.path.isdir(root):
        shutil.rmtree(root)
    os.makedirs(os.path.join(root, "team"))
    index = []
    for tid in sorted(teams):
        roster = {p[0]: p for p in (squads.get(str(tid)) or {}).get("p") or [] if p[0]}
        pids = set(roster) | {p for t, p in logs if t == tid}
        players = []
        for pid in pids:
            sq = roster.get(pid)
            pr = prof.get(str(pid)) or {}
            x = seen.get(pid) or {}
            short = (sq[1] if sq else None) or pr.get("n") or x.get("n")
            pos = POS.get(str((sq[4] if sq else "") or "").lower())
            if not pos and x.get("pos"):
                pos = POS.get(max(x["pos"].items(), key=lambda kv: kv[1])[0].lower())
            dob = pr.get("dob")
            o = {"id": str(pid), "name": full_name(pr, short), "short": short, "pos": pos,
                 "no": str(sq[3]) if sq and sq[3] is not None else None,
                 "age": years(dob, today) or (sq[2] if sq else None), "dob": dob, "h": pr.get("h"), "w": pr.get("w"),
                 "bp": pr.get("bp") or None, "bc": pr.get("bc") or None,
                 "nat": pr.get("nat"), "ph": f"{MEDIA}/players/{pid}.png",
                 "log": sorted(logs.get((tid, pid), []), key=lambda g: (g[1], g[0]))}
            if roster and pid not in roster:
                o["left"] = True
                if pid in in_squad and in_squad[pid] != tid:
                    o["now"] = str(in_squad[pid])
            players.append({k: v for k, v in o.items() if v is not None})
            if pid in roster or (not roster and o["log"]):
                index.append({"Player": pid, "Name": o["name"], "Team": tid, "Pos": pos or ""})
        players.sort(key=lambda o: ("GDMF".find(o.get("pos") or "M"), o["name"]))
        nm = lib_names.get(tid) or str(tid)
        with open(os.path.join(root, "team", f"{tid}.json"), "w", encoding="utf-8") as f:
            json.dump({"team": str(tid), "name": nm, "season": sc, "players": players}, f, ensure_ascii=False,
                      separators=(",", ":"))
    index.sort(key=lambda r: (r["Name"].lower(), r["Player"]))
    write_rows(os.path.join(root, "index.csv"), ["Player", "Name", "Team", "Pos"], index)
    write_leaders(root, logs, {r["Player"]: r["Name"] for r in index}, prof, seen)
    log.append(f"oyuncular: {len(teams)} takım, {len(index)} oyuncu")


def match_obj(code, r):
    det = r.get("det") or {}
    return {"id": r["id"], "c": code, "d": r["d"], "h": r["h"], "a": r["a"], "g": r["g"], "ht": r.get("ht"),
            "ven": r.get("vn"), "city": r.get("vc"), "ref": r.get("ref"), "s": det.get("s") or {},
            "lu": det.get("lu") or [], "ev": det.get("ev") or [], "pl": det.get("pl") or {}}


def write_matchfiles(stores, cur, data, log):
    """Bitmiş her maç için tek dosya (maç sayfası; canlı skor tablosu 14 gün tutar, sonrası buradan):
    data/match/<sezon>/<tarih>_<ev>_<deplasman>.json (tarih İngiltere saatiyle, takımlar API kimliği):
    {"id", "d", "h": [kimlik, ad], "a", "g", "ht", "ven", "city", "ref", "s": {takım: istatistikler},
     "lu": [{t, f, c: [kimlik, ad], xi: [[oyuncu, ad, no, mevki, yer]], sub}], "ev": olaylar,
     "pl": {takım: [[oyuncu, ad, dakika, mevki, yedek, gol, asist, şut, isabetli, kurtarış, yenilen, sarı, kırmızı, puan,
                     ayrıntılı (fetch_apif._detail_stats)]]}}"""
    sc = A.season_code(cur)
    root = os.path.join(data, "match", sc)
    os.makedirs(root, exist_ok=True)
    keep = set()
    n = 0
    for (s, code), st in stores.items():
        if s != cur:
            continue
        for r in st.values():
            det = r.get("det") or {}
            if r["st"] not in A.FINISHED or not (det.get("lu") or det.get("s") or det.get("pl")):
                continue
            name = f"{london(r).date().isoformat()}_{r['h'][0]}_{r['a'][0]}.json"
            keep.add(name)
            o = match_obj(code, r)
            text = json.dumps({k: v for k, v in o.items() if v not in (None, "")}, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            p = os.path.join(root, name)
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    if f.read() == text:
                        continue
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            n += 1
    for old in os.listdir(root):
        if old.endswith(".json") and old not in keep:
            os.remove(os.path.join(root, old))
    log.append(f"maç dosyaları: {len(keep)} ({n} yeni / değişen)")


def write_matchinfo(stores, cur, data, squads, inj, now, log):
    """Yaklaşan ve yeni oynanmış maçlar için sakat / cezalı oyuncular ve muhtemel ilk 11:
    data/matchinfo/<sezon>.json -> {"t": zaman, "fx": {maç: {"d": tarih, "h": ev, "a": deplasman, "ven": stadyum, "city", "ref": hakem,
      "inj": {takım: [[oyuncu, ad, "o"|"q", neden], ...]},
      "xi": {takım: {"f": diziliş, "b": örnek maç, "bd": örnek maçın tarihi, "p": [[oyuncu, ad, no, mevki, yer, işaret]]}}}}}
    işaret: 0 son maçtaki yerinde, 1 eksik oyuncunun yerine konan, 2 oynaması şüpheli.
    Muhtemel 11: takımın son lig / Avrupa maçındaki dizilişi (yerel kupa maçında kadro değiştirildiği için o maç
    örnek alınmaz; 45 günden eskiyse son maç), maçta olmayacak oyuncunun yerine aynı mevkide son 6 maçta en çok
    oynayan oyuncu. İstek atılmaz: kayıttaki maç kadrolarından hesaplanır."""
    sc = A.season_code(cur)
    by_team = {}
    rows = []
    for (s, code), st in stores.items():
        if s != cur:
            continue
        for r in st.values():
            rows.append((code, r))
            if r["st"] not in A.FINISHED:
                continue
            for lu in (r.get("det") or {}).get("lu") or []:
                if lu.get("t") and len(lu.get("xi") or []) == 11:
                    by_team.setdefault(lu["t"], []).append((A.kickoff(r), code, r, lu))
    for v in by_team.values():
        v.sort(key=lambda x: x[0], reverse=True)
    fxinj = (inj or {}).get("fx") or {}
    out = {}
    n_xi = 0
    for code, r in rows:
        ko = A.kickoff(r)
        upcoming = r["st"] not in A.FINISHED | A.DEAD | A.LIVE and now - timedelta(hours=3) < ko < now + timedelta(days=7)
        recent = now - timedelta(days=3) < ko <= now + timedelta(days=7)
        if not (upcoming or recent) or r["st"] in A.DEAD:
            continue
        hid, aid = r["h"][0], r["a"][0]
        o = {"d": london(r).date().isoformat(), "h": hid, "a": aid}
        for k, v in (("ven", r.get("vn")), ("city", r.get("vc")), ("ref", r.get("ref"))):
            if v:
                o[k] = v
        teams_inj = (fxinj.get(str(r["id"])) or {}).get("t") or {}
        if teams_inj:
            o["inj"] = teams_inj
        if upcoming:
            xi = {}
            for tid in (hid, aid):
                x = expected_xi(tid, ko, by_team.get(tid) or [], teams_inj.get(str(tid)) or [], squads.get(str(tid)))
                if x:
                    xi[str(tid)] = x
                    n_xi += 1
            if xi:
                o["xi"] = xi
        out[str(r["id"])] = o
    os.makedirs(os.path.join(data, "matchinfo"), exist_ok=True)
    with open(os.path.join(data, "matchinfo", f"{sc}.json"), "w", encoding="utf-8") as f:
        json.dump({"t": now.strftime("%Y-%m-%dT%H:%MZ"), "fx": out}, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    log.append(f"maç bilgisi: {len(out)} maç, {n_xi} muhtemel 11")


def expected_xi(tid, ko, past, injured, squad):
    past = [x for x in past if x[0] < ko]
    if not past:
        return None
    base = next((x for x in past if x[1] not in A.CUPS and ko - x[0] < timedelta(days=45)), past[0])
    _, _, br, blu = base
    out_ids = {p[0] for p in injured if p[2] == "o"}
    doubt = {p[0] for p in injured if p[2] == "q"}
    roster = {p[0] for p in (squad or {}).get("p") or [] if p[0]}
    gone = (lambda pid: pid not in roster) if roster else (lambda pid: False)
    # son 6 maç: ilk 11'e çıkma, dakika, mevki, ad, numara
    use = {}
    for _, _, r, lu in past[:6]:
        mins = {}
        for row in ((r.get("det") or {}).get("pl") or {}).get(str(tid), []):
            mins[row[0]] = row[2] or 0
        for starter, lst in ((True, lu.get("xi") or []), (False, lu.get("sub") or [])):
            for pid, nm, no, pos, _grid in lst:
                if not pid:
                    continue
                u = use.setdefault(pid, {"s": 0, "m": 0, "pos": pos, "n": nm, "no": no})
                u["s"] += 1 if starter else 0
                u["m"] += mins.get(pid, 0)
    xi = []
    taken = set()
    for pid, nm, no, pos, grid in blu["xi"]:
        if pid and pid not in out_ids and not gone(pid):
            xi.append([pid, nm, no, pos, grid, 2 if pid in doubt else 0])
            taken.add(pid)
        else:
            xi.append([None, None, None, pos, grid, 1])
    for slot in xi:
        if slot[0] is not None:
            continue
        pos = slot[3]
        def ok(pid, u, same):
            return pid not in taken and pid not in out_ids and not gone(pid) and ((u["pos"] == pos) if same else (u["pos"] != "G") == (pos != "G"))
        cand = [(u["s"] * 1000 + u["m"], pid, u) for pid, u in use.items() if ok(pid, u, True)] or \
               [(u["s"] * 1000 + u["m"], pid, u) for pid, u in use.items() if ok(pid, u, False)]
        if not cand:
            return None
        _, pid, u = max(cand, key=lambda c: (c[0], -c[1]))
        slot[0], slot[1], slot[2] = pid, u["n"], u["no"]
        if pid in doubt:
            slot[5] = 1
        taken.add(pid)
    out = {"f": blu.get("f"), "b": br["id"], "bd": london(br).date().isoformat(), "p": xi}
    coach = (blu.get("c") or [None, None])[1]
    if coach:
        out["c"] = coach
    return out


LEADERS = 25


# krallık kategorileri: sütun adı -> günlükten değer (maç satırı g; ayrıntı d = g[19] ya da None)
LEADER_CATS = [
    ("Goals", lambda g, d: g[10] or 0),
    ("Assists", lambda g, d: g[11] or 0),
    ("Shots", lambda g, d: g[12] or 0),
    ("OnTarget", lambda g, d: g[13] or 0),
    ("KeyPasses", lambda g, d: (d[1] or 0) if d else 0),
    ("Tackles", lambda g, d: ((d[3] or 0) + (d[5] or 0)) if d else 0),
    ("Dribbles", lambda g, d: (d[9] or 0) if d else 0),
    ("Saves", lambda g, d: g[16] or 0),
    ("Yellow", lambda g, d: g[14] or 0),
    ("Red", lambda g, d: g[15] or 0),
]
LEADERS_EXTRA = 15   # gol / asist dışındaki kategorilerde ilk 15


def write_leaders(root, logs, index_names, prof, seen):
    """Yarışma başına krallıklar (maç maç oyuncu istatistiklerinden): data/players/<sezon>/leaders.csv
    Comp,Player,Name,Team,Goals,Assists,Games,Minutes,TeamName + Shots,OnTarget,KeyPasses,Tackles(top kapma + araya
    girme),Dribbles(başarılı çalım),Saves,Yellow,Red,Rating(ortalama maç puanı; yarışmada en çok puan alan oyuncunun
    maçlarının %40'ı ve en az 3 maçta puan alanlar, yoksa boş),Rated(puan alınan maç).
    Gol ve asistte ilk 25, diğerlerinde ilk 15 (eşitlikte aynı değerdekiler de)."""
    cats = [c for c, _ in LEADER_CATS]
    agg = {}   # (yarışma, oyuncu) -> {kategori..., Games, Minutes, _day, Team, _rs, Rated}
    seen_ev = set()
    for (tid, pid), games in logs.items():
        for g in games:
            if (pid, g[0]) in seen_ev:
                continue
            seen_ev.add((pid, g[0]))
            x = agg.get((g[2], pid))
            if x is None:
                x = agg[(g[2], pid)] = dict({c: 0 for c in cats}, Games=0, Minutes=0, _day="", Team=tid, _rs=0.0, Rated=0)
            d = g[19] if len(g) > 19 and isinstance(g[19], list) else None
            for c, f in LEADER_CATS:
                x[c] += f(g, d)
            x["Games"] += 1
            x["Minutes"] += g[9] or 0
            r = g[18] if len(g) > 18 else None
            if isinstance(r, (int, float)) and r > 0 and (g[9] or 0) > 0:
                x["_rs"] += r
                x["Rated"] += 1
            if g[1] >= x["_day"]:
                x["_day"], x["Team"] = g[1], tid
    # site için takımın görünen adı (uygulama takımı kimlikten bulur)
    shown = {}
    for r in read_rows(os.path.join(root, "..", "..", "teams.csv")):
        api = (r.get("ApiId") or "").strip()
        if api.isdigit():
            shown.setdefault(int(api), r.get("Espn") or r.get("Name") or "")

    def top(mine, key, n):
        ranked = sorted((m for m in mine if key(m[1]) > 0), key=lambda m: (-key(m[1]), m[1]["Minutes"]))
        if len(ranked) > n:
            cut = key(ranked[n - 1][1])
            ranked = [m for m in ranked if key(m[1]) >= cut]
        return {pid for pid, _ in ranked}

    rows = []
    for comp in sorted({c for c, _ in agg}):
        mine = [(pid, v) for (c, pid), v in agg.items() if c == comp]
        most = max((v["Rated"] for _, v in mine), default=0)
        need = max(3, -(-most * 4 // 10))
        for _, v in mine:
            v["Rating"] = round(v["_rs"] / v["Rated"], 2) if v["Rated"] >= need else 0
        keep = set()
        for c in cats + ["Rating"]:
            keep |= top(mine, lambda v, c=c: v[c], LEADERS if c in ("Goals", "Assists") else LEADERS_EXTRA)
        for pid, v in mine:
            if pid not in keep:
                continue
            pr = prof.get(str(pid)) or {}
            name = index_names.get(pid) or full_name(pr, (seen.get(pid) or {}).get("n")) or str(pid)
            row = {"Comp": comp, "Player": pid, "Name": name, "Team": v["Team"], "TeamName": shown.get(v["Team"], ""),
                   "Games": v["Games"], "Minutes": v["Minutes"], "Rated": v["Rated"], "Rating": v["Rating"] or ""}
            row.update({c: v[c] for c in cats})
            rows.append(row)
    rows.sort(key=lambda r: (r["Comp"], -r["Goals"], -r["Assists"], r["Minutes"]))
    write_rows(os.path.join(root, "leaders.csv"),
               ["Comp", "Player", "Name", "Team", "Goals", "Assists", "Games", "Minutes", "TeamName"]
               + [c for c in cats if c not in ("Goals", "Assists")] + ["Rating", "Rated"], rows)


# ---------------------------------------------------------------- logo önbelleği

LOGOS = os.path.join(A.ROOT, "logos")


def mirror_logos(data, log, limit=400):
    """Takım ve yarışma logoları bir kez indirilip depoda saklanır (logos/t/<kimlik>.png, logos/l/<kimlik>.png); uygulama ve
    site logoları buradan gösterir, veri kaynağının görsel sunucusuna kullanıcı başına istek gitmez. Görsel istekleri API
    hakkından düşmez; yine de çalışma başına en fazla [limit] yeni logo indirilir, bulunamayan bir daha denenmez."""
    want = [("l", i) for i in sorted(set(A.ALL.values()))]
    want += [("t", int(r["ApiId"])) for r in read_rows(os.path.join(data, "teams.csv")) if (r.get("ApiId") or "").isdigit()]
    miss_path = os.path.join(LOGOS, "missing.txt")
    missing = set(open(miss_path).read().split()) if os.path.exists(miss_path) else set()
    got = 0
    for kind, i in want:
        path = os.path.join(LOGOS, kind, f"{i}.png")
        tag = f"{kind}/{i}"
        if os.path.exists(path) or tag in missing:
            continue
        if got >= limit:
            break
        url = f"{MEDIA}/{'teams' if kind == 't' else 'leagues'}/{i}.png"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "santra-data"}), timeout=30) as r:
                img = r.read()
            if not img.startswith(b"\x89PNG"):
                missing.add(tag)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(img)
            got += 1
        except urllib.error.HTTPError as e:
            if e.code == 404:
                missing.add(tag)      # kaynakta logo yok: bir daha denenmez
            else:
                log.append(f"logolar: sunucu hatası {e.code}, sonraki çalışmada sürer")
                break
        except Exception as e:  # noqa: BLE001
            # ağ hatası / bozuk yanıt: işaretlenmez, sonraki çalışmada yeniden denenir
            log.append(f"logolar: {e}, sonraki çalışmada sürer")
            break
        time.sleep(0.1)
    os.makedirs(LOGOS, exist_ok=True)
    with open(miss_path, "w") as f:
        f.write("\n".join(sorted(missing)) + ("\n" if missing else ""))
    log.append(f"logolar: {got} yeni, {len(missing)} bulunamadı")


# ---------------------------------------------------------------- milli takımlar: geçmiş sezonlar

def write_national_past(stores, names, cur, data, log):
    """Milli maçların geçmiş sezon dosyaları (geçen yazın Dünya Kupası, Uluslar Ligi'nin geçen sezonu ...): geçmiş sezon
    dosyalarına normalde dokunulmaz, ama milli yarışmalar sonradan eklendi ve API sezonları bizimkine yayılıyor.
    Hepsi kayıttan (istek yok); değişmeyen dosya yeniden yazılmaz (yalnızca CSV'ler aynı içerikle yazılır)."""
    import apif_archive
    past = {k: v for k, v in stores.items() if k[1] in A.NATIONAL and k[0] != cur and v}
    if not past:
        return
    A.export(past, names, data, log)
    apif_archive.write_events(past, names, data, [])
    # teknik direktörler: sezon dosyasındaki kulüp yarışmaları korunur, yalnızca milli yarışmalar eklenir
    tmp = []
    by = {}
    for (s, code), st in past.items():
        by.setdefault(s, {})[(s, code)] = st
    for s, part in by.items():
        p = os.path.join(data, "coaches", f"{A.season_code(s)}.json")
        old = {}
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                old = json.load(f)
        apif_archive.write_coaches(part, names, data, tmp)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                new = json.load(f)
            merged = {**{k: v for k, v in old.items() if k not in A.NATIONAL}, **{k: v for k, v in new.items() if k in A.NATIONAL}}
            text = json.dumps(merged, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
    # maç dosyaları: yalnızca eklenir / güncellenir (o sezonun kulüp maç dosyaları silinmez)
    n = 0
    for (s, code), st in past.items():
        root = os.path.join(data, "match", A.season_code(s))
        os.makedirs(root, exist_ok=True)
        for r in st.values():
            det = r.get("det") or {}
            if r["st"] not in A.FINISHED or not (det.get("lu") or det.get("s") or det.get("pl")):
                continue
            o = match_obj(code, r)
            text = json.dumps({k: v for k, v in o.items() if v not in (None, "")}, ensure_ascii=False,
                              separators=(",", ":"), sort_keys=True)
            p = os.path.join(root, f"{london(r).date().isoformat()}_{r['h'][0]}_{r['a'][0]}.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    if f.read() == text:
                        continue
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            n += 1
    if n:
        log.append(f"milli maçlar (geçmiş sezonlar): {n} maç dosyası")


# ---------------------------------------------------------------- hepsi

def write_all(stores, names, cur, data, log):
    now = datetime.now(timezone.utc)
    odds = A.load_side(cur, "odds")
    stand = A.load_side(cur, "standings")
    squads = A.load_side(cur, "squads")
    prof = A.load_side(cur, "profiles")
    cur_stores = {k: v for k, v in stores.items() if k[0] == cur}
    write_leagues(cur_stores, names, cur, data, odds, now, log)
    # kupalar: mevcut dışa aktarım, yalnızca bu sezon, doğrudan data/ altına
    A.export({k: v for k, v in cur_stores.items() if k[1] not in A.DOMESTIC}, names, data, log, odds)
    write_tables(names, cur, data, stand)
    lib = write_library(stores, names, cur, data)
    # oyuncu sayfaları ve krallıklar kulüp maçlarından (milli maçlar oyuncunun kulüp kaydına karışmaz)
    write_players({k: v for k, v in cur_stores.items() if k[1] not in A.NATIONAL}, names, cur, data, squads, prof, lib,
                  now, log)
    write_matchinfo(cur_stores, cur, data, squads, A.load_side(cur, "injuries"), now, log)
    write_matchfiles(cur_stores, cur, data, log)
    # maç olayları (gol, kart, oyuncu değişikliği): maç sayfası canlı veri tablosunda olmayan (14 günden eski) maçlar için
    import apif_archive
    apif_archive.write_events(cur_stores, names, data, [])
    # maçların teknik direktörleri (o maçtaki; skor kartında gösterilir)
    apif_archive.write_coaches(cur_stores, names, data, [])
    write_national_past(stores, names, cur, data, log)
    mirror_logos(data, log)
    stamp = now.strftime("%Y-%m-%dT%H:%MZ")
    write_rows(os.path.join(data, "corrections.csv"),
               ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "NewDate", "NewTime", "Note", "Checked"], [])
    with open(os.path.join(data, "verify.txt"), "w", encoding="utf-8") as f:
        f.write(f"{stamp} | Veri kaynağı: API-Football (lisanslı)\n")
    with open(os.path.join(data, "updated.txt"), "w", encoding="utf-8") as f:
        f.write(now.strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
