#!/usr/bin/env python3
"""Arşiv dosyaları (istek atmaz; yalnızca ham kayıttan yazar).

  data/events/<sezon>/<KOD>.json   maç olayları: goller (asistiyle), kartlar, oyuncu değişiklikleri
                                   [["gg/aa/yyyy", ev sahibi, deplasman, [[dakika, tür, ev mi (1/0), oyuncu, öbür oyuncu], ...]], ...]
                                   tür: gol | pen | kk (kendi kalesine) | sari | kirmizi | deg (öbür oyuncu: oyuna giren;
                                   oyuncu: çıkan). Golde öbür oyuncu asist yapandır.
  data/coaches/<sezon>.json       maçların teknik direktörleri (o maçtaki, kadro kaydından): {"<KOD>": [["gg/aa/yyyy",
                                   ev sahibi, deplasman, ev sahibi TD, deplasman TD], ...]} (bilinmeyen TD boş)
  data/<sezon>/<LİG>.csv, data/euro|cup/<sezon>/<KOD>.csv
                                   yalnızca --csv ile: arşiv sezonlarının (uygulamanın açılışta okumadığı eski sezonlar)
                                   maç dosyaları, bir kez yazılır. Süren ve son sezonların dosyalarına dokunulmaz.
  data/archive/teams.csv           yalnızca --csv ile: takım -> arşiv sezonları ve oynadığı yarışmalar
                                   (Team,Seasons; Seasons: "1011:E0|FAC;1112:E0|FAC|UEL")

Kullanım:
  APIF_STORE=../mactahmin-arsiv python3 apif_archive.py --seasons 2010-2022 --csv   (arşiv, bir kez)
  python3 apif_archive.py --seasons 2026                                            (süren sezonun olayları; veri güncellemesi)
"""
import argparse
import csv
import json
import os

import fetch_apif as A


def season_list(spec):
    out = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        elif part.strip():
            out.append(int(part))
    return out


def stores_of(season):
    out = {}
    for code in A.ALL:
        if os.path.exists(A.store_path(season, code)):
            out[(season, code)] = A.load_store(season, code)
    return out


def kept(code, r):
    """Arşive giren maç: oynanmış; ligde yalnızca normal sezon, kupada kullanılan turlar (ön eleme yok)."""
    if r["st"] not in A.FINISHED or r["g"][0] is None:
        return False
    stg = A.stage_of(code, r["r"])
    return stg is not None and not stg.startswith("?")


def minute(el, ex):
    if el is None:
        return ""
    return f"{el}'" + (f"+{ex}'" if ex else "")


def events_of(r):
    """Kayıttaki olaylar -> [dakika, tür, ev mi, oyuncu, öbür oyuncu]"""
    det = r.get("det") or {}
    ev = det.get("ev") or []
    hid = r["h"][0]
    # sahadaki oyuncular (değişiklikte çıkan / giren ayrımı için; kaynak eski sezonlarda ikisini ters yazabiliyor)
    on = {}
    for lu in det.get("lu") or []:
        on[lu.get("t")] = {p[0] for p in lu.get("xi") or [] if p and p[0]}
    real_goals = None
    if r["st"] == "PEN":
        # penaltı atışları skor olayı değil: uzatmalar sonundaki skordan fazlası atışlardır
        real_goals = (r["g"][0] or 0) + (r["g"][1] or 0)
    out = []
    goals = 0
    for el, ex, tid, typ, detail, pid, pname, aid, aname in sorted(ev, key=lambda e: ((e[0] or 0), (e[1] or 0))):
        side = 1 if tid == hid else 0
        m = minute(el, ex)
        detail = (detail or "").lower()
        if typ == "Goal":
            if "missed" in detail:
                continue
            if real_goals is not None and goals >= real_goals:
                continue
            goals += 1
            kind = "kk" if "own" in detail else "pen" if "penalty" in detail else "gol"
            out.append([m, kind, side, pname, aname if kind == "gol" and aname and aname != pname else None])
        elif typ == "Card":
            kind = "kirmizi" if ("red" in detail or "second yellow" in detail) else "sari"
            out.append([m, kind, side, pname, None])
        elif typ and typ.lower() == "subst":
            pitch = on.setdefault(tid, set())
            p_out, p_in, n_out, n_in = pid, aid, pname, aname
            if pitch and pid not in pitch and aid in pitch:
                p_out, p_in, n_out, n_in = aid, pid, aname, pname
            pitch.discard(p_out)
            if p_in:
                pitch.add(p_in)
            if n_out or n_in:
                out.append([m, "deg", side, n_out, n_in])
    # boş alanlar kısaltılır
    return [[x for x in e] if e[4] is not None else e[:4] for e in out]


def write_events(stores, names, data, log):
    for (s, code), st in sorted(stores.items()):
        sc = A.season_code(s)
        kind = "League" if code in A.DOMESTIC else "Cup"
        rows = []
        for r in sorted(st.values(), key=lambda r: (r["d"], r["id"])):
            if not kept(code, r) or not (r.get("det") or {}).get("ev"):
                continue
            loc = A.kickoff(r).astimezone(A.LONDON)
            rows.append([loc.strftime("%d/%m/%Y"),
                         A.team_name(names, r["h"][0], r["h"][1], kind),
                         A.team_name(names, r["a"][0], r["a"][1], kind),
                         events_of(r)])
        if not rows:
            continue
        p = os.path.join(data, "events", sc, f"{code}.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        old = open(p, encoding="utf-8").read() if os.path.exists(p) else None
        if text != old:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        log.append(f"olaylar {sc} {code}: {len(rows)} maç")


def coaches_of(r):
    """Kadro kaydındaki teknik direktörler (ev sahibi, deplasman); yoksa boş."""
    lus = (r.get("det") or {}).get("lu") or []
    by = {lu.get("t"): lu for lu in lus}
    out = []
    for i, tid in enumerate((r["h"][0], r["a"][0])):
        lu = by.get(tid)
        if lu is None and len(lus) == 2 and all(x.get("t") is None for x in lus):
            lu = lus[i]   # takım kimliği yazılmamış eski kayıt: sıra ev sahibi, deplasman
        c = (lu or {}).get("c") or [None, None]
        out.append((c[1] or "").strip() if len(c) > 1 else "")
    return out


def write_coaches(stores, names, data, log):
    """Sezonun bütün oynanmış maçlarının teknik direktörleri: data/coaches/<sezon>.json (yarışma kodu -> satırlar)."""
    by_season = {}
    for (s, code), st in sorted(stores.items()):
        kind = "League" if code in A.DOMESTIC else "Cup"
        rows = []
        for r in sorted(st.values(), key=lambda r: (r["d"], r["id"])):
            if not kept(code, r):
                continue
            hc, ac = coaches_of(r)
            if not hc and not ac:
                continue
            loc = A.kickoff(r).astimezone(A.LONDON)
            rows.append([loc.strftime("%d/%m/%Y"),
                         A.team_name(names, r["h"][0], r["h"][1], kind),
                         A.team_name(names, r["a"][0], r["a"][1], kind), hc, ac])
        if rows:
            by_season.setdefault(A.season_code(s), {})[code] = rows
    for sc, comps in by_season.items():
        p = os.path.join(data, "coaches", f"{sc}.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        text = json.dumps(comps, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        old = open(p, encoding="utf-8").read() if os.path.exists(p) else None
        if text != old:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        log.append(f"teknik direktörler {sc}: {sum(len(v) for v in comps.values())} maç")


def write_csvs(stores, names, data, log):
    """Arşiv sezonlarının maç dosyaları (ortak dışa aktarımla; ligde yalnızca oynanmış normal sezon maçları)."""
    clean = {}
    for (s, code), st in stores.items():
        if code in A.DOMESTIC:
            clean[(s, code)] = {k: r for k, r in st.items() if kept(code, r)}
        else:
            clean[(s, code)] = st
    A.export(clean, names, data, log)


def write_index(seasons, data, log):
    """Takım -> arşiv sezonları: yazılmış CSV dosyalarından (uygulamanın gördüğü adlarla)."""
    seen = {}
    for s in seasons:
        sc = A.season_code(s)
        for code in A.ALL:
            if code in A.DOMESTIC:
                p = os.path.join(data, sc, f"{code}.csv")
            else:
                p = os.path.join(data, "euro" if code in A.EURO else "cup", sc, f"{code}.csv")
            if not os.path.exists(p):
                continue
            with open(p, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    for t in (row.get("HomeTeam"), row.get("AwayTeam")):
                        if t:
                            seen.setdefault(t, {}).setdefault(sc, set()).add(code)
    order = {c: i for i, c in enumerate(A.ALL)}
    p = os.path.join(data, "archive", "teams.csv")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Team", "Seasons"])
        for team in sorted(seen):
            ss = seen[team]
            w.writerow([team, ";".join(f"{sc}:{'|'.join(sorted(ss[sc], key=order.get))}"
                                       for sc in sorted(ss, key=lambda x: int(x[:2]), reverse=True))])
    log.append(f"arşiv dizini: {len(seen)} takım")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", required=True, help="başlangıç yılları: 2010-2022 ya da 2026")
    ap.add_argument("--csv", action="store_true", help="arşiv sezonlarının maç dosyaları ve takım dizini de yazılır")
    ap.add_argument("--data", default=os.path.join(A.ROOT, "data"))
    a = ap.parse_args()
    seasons = season_list(a.seasons)
    names = A.load_names()
    log = []
    for s in seasons:
        stores = stores_of(s)
        write_events(stores, names, a.data, log)
        write_coaches(stores, names, a.data, log)
        if a.csv:
            write_csvs(stores, names, a.data, log)
    if a.csv:
        write_index(seasons, a.data, log)
    for line in log:
        print(line)


if __name__ == "__main__":
    main()
