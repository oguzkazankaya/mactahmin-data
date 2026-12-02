"""ESPN API yapısını incelemek için geçici betik (birleştirilmeden önce silinecek)."""
import json, os, urllib.request
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
OUT = "probe/out"
os.makedirs(OUT, exist_ok=True)
def get(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"error": str(e)}
S = "https://site.api.espn.com/apis/site/v2/sports/soccer"
V2 = "https://site.api.espn.com/apis/v2/sports/soccer"
jobs = {
  "ucl_range_2627": f"{S}/uefa.champions/scoreboard?dates=20260601-20270630&limit=1000",
  "ucl_day_league": f"{S}/uefa.champions/scoreboard?dates=20261125",
  "ucl_day_ko_playoff_2526": f"{S}/uefa.champions/scoreboard?dates=20260224",
  "ucl_day_r16_2526": f"{S}/uefa.champions/scoreboard?dates=20260310",
  "ucl_day_final_2526": f"{S}/uefa.champions/scoreboard?dates=20260530",
  "ucl_day_qual_2627": f"{S}/uefa.champions/scoreboard?dates=20260819",
  "ucl_standings": f"{V2}/uefa.champions/standings",
  "ucl_standings_2025": f"{V2}/uefa.champions/standings?season=2025",
  "uel_standings": f"{V2}/uefa.europa/standings",
  "uecl_standings": f"{V2}/uefa.europa.conf/standings",
  "ucl_scoreboard_default": f"{S}/uefa.champions/scoreboard",
}
summary = {}
for name, url in jobs.items():
    d = get(url)
    json.dump(d, open(f"{OUT}/{name}.json", "w"), indent=1, ensure_ascii=False)
    summary[name] = {"url": url, "keys": list(d.keys()) if isinstance(d, dict) else type(d).__name__,
                     "events": len(d.get("events", [])) if isinstance(d, dict) else None}
# ilk knockout olayının özeti
d = json.load(open(f"{OUT}/ucl_day_ko_playoff_2526.json"))
if d.get("events"):
    eid = d["events"][0]["id"]
    s = get(f"{S}/uefa.champions/summary?event={eid}")
    json.dump(s, open(f"{OUT}/ko_summary.json", "w"), indent=1, ensure_ascii=False)
json.dump(summary, open(f"{OUT}/_summary.json", "w"), indent=1)
