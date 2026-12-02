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
  "range_nolimit": f"{S}/uefa.champions/scoreboard?dates=20261201-20270131",
  "range_limit200": f"{S}/uefa.champions/scoreboard?dates=20261201-20270131&limit=200",
  "range_uel_season": f"{S}/uefa.europa/scoreboard?dates=20260601-20270630&limit=400",
  "day_20270120": f"{S}/uefa.champions/scoreboard?dates=20270120",
  "day_20270127": f"{S}/uefa.champions/scoreboard?dates=20270127",
  "qual_20260722": f"{S}/uefa.champions/scoreboard?dates=20260722",
  "qual_20260826": f"{S}/uefa.champions/scoreboard?dates=20260826",
  "uecl_qual_20260807": f"{S}/uefa.europa.conf/scoreboard?dates=20260807",
}
summary = {}
for name, url in jobs.items():
    d = get(url)
    json.dump(d, open(f"{OUT}/{name}.json", "w"), indent=1, ensure_ascii=False)
    if isinstance(d, dict) and d.get("events"):
        summary.setdefault("_slugs", {})[name] = sorted({(e.get("season", {}).get("slug"), e["date"][:10]) for e in d["events"]})
    summary[name] = {"url": url, "keys": list(d.keys()) if isinstance(d, dict) else type(d).__name__,
                     "events": len(d.get("events", [])) if isinstance(d, dict) else None}
json.dump(summary, open(f"{OUT}/_summary.json", "w"), indent=1)
