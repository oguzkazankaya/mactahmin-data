"""Geçici: ESPN kadro ve lig puan tablosu yapısı."""
import json, os, urllib.request
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
OUT = "probe/out"; os.makedirs(OUT, exist_ok=True)
def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=40) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"error": str(e)}
S = "https://site.api.espn.com/apis/site/v2/sports/soccer"
V2 = "https://site.api.espn.com/apis/v2/sports/soccer"
out = {}
sb = get(f"{S}/eng.1/scoreboard?dates=20261129")
eid = sb["events"][0]["id"]
sm = get(f"{S}/eng.1/summary?event={eid}")
ro = sm.get("rosters", [])
out["rosters_keys"] = [list(r.keys()) for r in ro]
out["rosters"] = []
for r in ro:
    out["rosters"].append({
        "team": r.get("team", {}).get("displayName"), "homeAway": r.get("homeAway"), "formation": r.get("formation"),
        "roster_first3": r.get("roster", [])[:3], "roster_len": len(r.get("roster", [])),
    })
# yaklaşan maç: kadro var mı
sb2 = get(f"{S}/eng.1/scoreboard?dates=20261203")
if sb2.get("events"):
    sm2 = get(f"{S}/eng.1/summary?event={sb2['events'][0]['id']}")
    out["upcoming_rosters"] = [{"team": r.get("team", {}).get("displayName"), "len": len(r.get("roster", [])), "formation": r.get("formation")} for r in sm2.get("rosters", [])]
# lig puan tablosu (puan silme): 2023-24 Premier League
st = get(f"{V2}/eng.1/standings?season=2023")
rows = []
for ch in st.get("children", []):
    for e in (ch.get("standings") or {}).get("entries", []):
        d = {x.get("name"): x.get("value") for x in e.get("stats", [])}
        rows.append([e["team"]["displayName"], d.get("gamesPlayed"), d.get("wins"), d.get("ties"), d.get("losses"), d.get("points"), d.get("deductions"), d.get("pointsFor"), d.get("pointsAgainst"), (e.get("note") or {}).get("description")])
out["eng_2023"] = rows
st2 = get(f"{V2}/tur.1/standings")
out["tur_now"] = [[e["team"]["displayName"]] + [ {x.get("name"): x.get("value") for x in e.get("stats", [])}.get(k) for k in ["gamesPlayed","wins","ties","losses","points","deductions"]] for ch in st2.get("children", []) for e in (ch.get("standings") or {}).get("entries", [])]
json.dump(out, open(f"{OUT}/rosters.json", "w"), indent=1, ensure_ascii=False)
