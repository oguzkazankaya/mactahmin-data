"""Geçici: ESPN maç olayları (gol / kart) yapısı."""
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
out = {}
for slug, day in [("eng.1", "20261129"), ("tur.1", "20261129"), ("uefa.champions", "20261125"), ("eng.1", "20231226")]:
    d = get(f"{S}/{slug}/scoreboard?dates={day}")
    evs = []
    for e in d.get("events", [])[:3]:
        c = e["competitions"][0]
        evs.append({
            "name": e["name"], "status": e["status"],
            "competitors": [{"id": x["id"], "homeAway": x["homeAway"], "team": x["team"]["displayName"], "teamId": x["team"]["id"], "score": x.get("score")} for x in c["competitors"]],
            "details": c.get("details", []),
        })
    out[f"{slug}_{day}"] = evs
json.dump(out, open(f"{OUT}/details.json", "w"), indent=1, ensure_ascii=False)
