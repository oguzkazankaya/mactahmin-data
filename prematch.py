"""Maç öncesi motoru için son bilgiler: 75 dakika içinde başlayacak maçların ilk 11'leri ve son oranları.

15 dakikada bir çalışır (.github/workflows/prematch.yml). Yaklaşan maç yoksa hiç istek atmaz.
Çıktı: data/prematch/<sezon>.csv — maç başına satır:
  Comp, Fixture, Kickoff (UTC), HomeApi, AwayApi, Mk (bütün pazarların ortalama oranları, fetch_apif.market_book),
  OddsAt, HomeXI, AwayXI (ilk 11 oyuncu kimlikleri, ';' ile), LineupAt
Bülten üreticisi (tools/bulletin/Export.kt) bu dosyayla tahmini günceller; maç başlayınca tahmin kilitlenir
(data/frozen) ve bu dosyadaki bilgi bir daha kullanılmaz.

  APISPORTS_KEY=... python3 prematch.py [--window 75]
"""
import argparse
import csv
import os
import sys
from datetime import datetime, timedelta, timezone

import fetch_apif as A

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FIELDS = ["Comp", "Fixture", "Kickoff", "HomeApi", "AwayApi", "Mk", "OddsAt", "HomeXI", "AwayXI", "LineupAt"]
# ilk 11 genelde maçtan 20-60 dakika önce açıklanır
LINEUP_FROM = timedelta(minutes=60)
# oranlar bu aralıktan sık yenilenmez (kadro açıklanınca hemen yenilenir)
ODDS_EVERY = timedelta(minutes=30)
# günlük hakkın bu kadarı canlı skor sunucusuna bırakılır
RESERVE = 2500


def when(s):
    """ISO zaman (bozuk ya da boşsa None)"""
    try:
        t = datetime.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None
    return t if t is None or t.tzinfo else t.replace(tzinfo=timezone.utc)


def read(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["Fixture"]: r for r in csv.DictReader(f)}


def write(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["Kickoff"], r["Fixture"])):
            w.writerow(r)
    os.replace(tmp, path)


def soon_in_data(now, window):
    """İstek atmadan: verideki fikstürlerde [now, now+window] içinde başlayan maç var mı (lig ve kupa dosyaları)."""
    sc = A.season_code(A.season_start(now.astimezone(A.LONDON).date()))
    paths = [os.path.join(DATA, "fixtures.csv")]
    for folder in ("euro", "cup", "national"):
        d = os.path.join(DATA, folder, sc)
        if os.path.isdir(d):
            paths += [os.path.join(d, f) for f in os.listdir(d)
                      if f.endswith(".csv") and not f.endswith("_table.csv") and not f.endswith("_groups.csv")]
    for p in paths:
        with open(p, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r.get("Status") and r["Status"] != "pre":
                    continue
                try:
                    ko = datetime.strptime(f"{r['Date']} {r['Time'] or '00:00'}", "%d/%m/%Y %H:%M").replace(tzinfo=A.LONDON)
                except (KeyError, ValueError):
                    continue
                if now - timedelta(minutes=5) <= ko <= now + window:
                    return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=75, help="bu kadar dakika içinde başlayacak maçlar")
    ap.add_argument("--budget", type=int, default=150)
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    window = timedelta(minutes=a.window)
    out = os.environ.get("GITHUB_OUTPUT")

    def done(changed):
        if out:
            with open(out, "a") as f:
                f.write(f"changed={1 if changed else 0}\n")

    if not soon_in_data(now, window):
        print("Yaklaşan maç yok: istek atılmadı")
        return done(False)
    client = A.Client(a.budget, RESERVE, 0.4)
    st = client.status()
    if st and st[1] - st[0] <= RESERVE:
        print(f"Günlük hak az ({st[1] - st[0]}): canlı skora bırakıldı")
        return done(False)
    sc = A.season_code(A.season_start(now.astimezone(A.LONDON).date()))
    path = os.path.join(DATA, "prematch", f"{sc}.csv")
    rows = read(path)
    before = {k: dict(v) for k, v in rows.items()}
    nat_ids = set()
    for y in {A.season_start(d) for d in (now.astimezone(A.LONDON).date(), (now + window).astimezone(A.LONDON).date())}:
        d = os.path.join(DATA, "national", A.season_code(y))
        for f in os.listdir(d) if os.path.isdir(d) else []:
            if f.endswith(".csv") and not f.endswith("_groups.csv"):
                nat_ids.update(x.get("Id", "") for x in csv.DictReader(open(os.path.join(d, f), encoding="utf-8-sig")))
    try:
        days = sorted({now.date(), (now + window).date()})
        fixtures = []
        for d in days:
            fixtures += client.get("fixtures", date=d.isoformat(), timezone="UTC") or []
        for it in fixtures:
            fx, lg, tm = it.get("fixture") or {}, it.get("league") or {}, it.get("teams") or {}
            code = A.BY_ID.get(lg.get("id"))
            if code is None or (fx.get("status") or {}).get("short") not in ("NS", "TBD"):
                continue
            # milli maçlar: yalnızca verimizdeki (dünyadaki bütün hazırlık maçları değil)
            if code in A.NATIONAL and str(fx.get("id")) not in nat_ids:
                continue
            try:
                ko = datetime.fromisoformat(fx["date"].replace("Z", "+00:00"))
            except (KeyError, ValueError):
                continue
            if not (now < ko <= now + window):
                continue
            fid = str(fx["id"])
            r = rows.setdefault(fid, {"Comp": code, "Fixture": fid})
            r.update({"Comp": code, "Kickoff": ko.isoformat(timespec="minutes"),
                      "HomeApi": str((tm.get("home") or {}).get("id")), "AwayApi": str((tm.get("away") or {}).get("id"))})
            fresh_lineup = False
            if not r.get("HomeXI") and ko - now <= LINEUP_FROM:
                xi = {}
                for t in client.get("fixtures/lineups", fixture=fid) or []:
                    ids = [str((p.get("player") or {}).get("id")) for p in t.get("startXI") or []
                           if (p.get("player") or {}).get("id")]
                    xi[str((t.get("team") or {}).get("id"))] = ids
                h, w = xi.get(r["HomeApi"]) or [], xi.get(r["AwayApi"]) or []
                if len(h) >= 10 and len(w) >= 10:
                    r.update({"HomeXI": ";".join(h), "AwayXI": ";".join(w), "LineupAt": now.isoformat(timespec="minutes")})
                    fresh_lineup = True
            last = when(r.get("OddsAt"))
            if fresh_lineup or last is None or now - last >= ODDS_EVERY:
                items = client.get("odds", fixture=fid) or []
                mk = A.market_book(items[0], (r["HomeApi"], r["AwayApi"]), sc) if items else ""
                if mk:
                    r.update({"Mk": mk, "OddsAt": now.isoformat(timespec="minutes")})
    except A.Stop as e:
        print(f"Durduruldu: {e}")
    # 3 günden eski maçlar atılır
    rows = {k: v for k, v in rows.items() if (when(v.get("Kickoff")) or now - timedelta(days=9)) > now - timedelta(days=3)}
    changed = rows != before
    if changed:
        write(path, rows)
    n_xi = sum(1 for r in rows.values() if r.get("HomeXI") and when(r["Kickoff"]) > now)
    print(f"Maç öncesi: {sum(1 for r in rows.values() if when(r['Kickoff']) > now)} yaklaşan maç, "
          f"{n_xi} maçta ilk 11, {client.used} istek; değişiklik: {'var' if changed else 'yok'}")
    done(changed)


if __name__ == "__main__":
    sys.exit(main())
