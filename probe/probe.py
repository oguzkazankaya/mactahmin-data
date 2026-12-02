"""Geçici: ESPN lig takım adları ve skor tablosu yapısı (birleştirilmeyecek)."""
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
res = {}
for slug in ["tur.1", "eng.1", "esp.1", "ger.1", "ita.1", "fra.1"]:
    t = get(f"{S}/{slug}/teams")
    teams = [x["team"] for x in t.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", [])] if "sports" in t else []
    res[slug] = {"teams": [[x.get("displayName"), x.get("shortDisplayName"), x.get("name"), x.get("location")] for x in teams]}
    sb = get(f"{S}/{slug}/scoreboard?dates=20261129")
    res[slug]["events"] = [[e["date"], e["status"]["type"]["state"], e["status"]["type"].get("shortDetail"), e["status"].get("displayClock"),
                            [(c["homeAway"], c["team"]["displayName"], c.get("score")) for c in e["competitions"][0]["competitors"]]] for e in sb.get("events", [])]
json.dump(res, open(f"{OUT}/espn_teams.json", "w"), indent=1, ensure_ascii=False)
