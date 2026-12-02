"""Geçici: ESPN maç anlatımında penaltının verildiği an nasıl görünüyor."""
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
for slug, day in [("eng.1", "20261129"), ("tur.1", "20261129"), ("eng.1", "20231226")]:
    sb = get(f"{S}/{slug}/scoreboard?dates={day}")
    for e in sb.get("events", []):
        dets = e["competitions"][0].get("details", [])
        if not any(d.get("penaltyKick") for d in dets):
            continue
        sm = get(f"{S}/{slug}/summary?event={e['id']}")
        ke = sm.get("keyEvents", [])
        com = sm.get("commentary", [])
        res[e["name"]] = {
            "keys": list(sm.keys()),
            "keyEventTypes": sorted({(k.get("type") or {}).get("text", "") for k in ke}),
            "keyEvents": [{"type": (k.get("type") or {}).get("text"), "typeId": (k.get("type") or {}).get("id"), "clock": (k.get("clock") or {}).get("displayValue"), "team": (k.get("team") or {}).get("displayName"), "text": k.get("text"), "shortText": k.get("shortText")} for k in ke][:40],
            "commentaryPen": [{"time": (c.get("time") or {}).get("displayValue"), "text": c.get("text"), "play": {"type": ((c.get("play") or {}).get("type") or {}).get("text"), "team": ((c.get("play") or {}).get("team") or {}).get("displayName")}} for c in com if "enalt" in (c.get("text") or "")][:20],
            "commentaryCount": len(com),
        }
        if len(res) >= 3:
            break
json.dump(res, open(f"{OUT}/penalty.json", "w"), indent=1, ensure_ascii=False)
