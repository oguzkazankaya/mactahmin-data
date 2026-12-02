"""Geçici: ESPN özet (summary) yanıt boyutu, sıkıştırılmış ve sıkıştırılmamış."""
import json, os, urllib.request, gzip
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
OUT = "probe/out"; os.makedirs(OUT, exist_ok=True)
S = "https://site.api.espn.com/apis/site/v2/sports/soccer"
def raw(url, gz):
    h = {"User-Agent": UA}
    if gz: h["Accept-Encoding"] = "gzip"
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40) as r:
        return len(r.read()), r.headers.get("Content-Encoding")
sb = json.loads(urllib.request.urlopen(urllib.request.Request(f"{S}/eng.1/scoreboard?dates=20261129", headers={"User-Agent": UA}), timeout=40).read())
eid = sb["events"][0]["id"]
out = {}
for name, url in [("summary", f"{S}/eng.1/summary?event={eid}"), ("scoreboard", f"{S}/eng.1/scoreboard?dates=20261129")]:
    out[name] = {"plain": raw(url, False), "gzip": raw(url, True)}
json.dump(out, open(f"{OUT}/sizes.json", "w"), indent=1)
