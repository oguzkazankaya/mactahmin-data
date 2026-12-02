"""Geçici: ESPN istatistik adları (skor tablosu ve maç özeti)."""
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
for slug, day in [("eng.1", "20261129"), ("tur.1", "20261129")]:
    sb = get(f"{S}/{slug}/scoreboard?dates={day}")
    e = sb["events"][0]
    c = e["competitions"][0]["competitors"][0]
    out[f"{slug}_scoreboard"] = [[s.get("name"), s.get("abbreviation"), s.get("displayValue")] for s in c.get("statistics", [])]
    sm = get(f"{S}/{slug}/summary?event={e['id']}")
    teams = (sm.get("boxscore") or {}).get("teams", [])
    out[f"{slug}_boxscore"] = [[t.get("team", {}).get("displayName"), t.get("homeAway"), [[s.get("name"), s.get("label"), s.get("displayValue")] for s in t.get("statistics", [])]] for t in teams]
json.dump(out, open(f"{OUT}/stats.json", "w"), indent=1, ensure_ascii=False)
