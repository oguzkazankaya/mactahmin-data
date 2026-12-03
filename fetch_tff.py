#!/usr/bin/env python3
"""
Türkiye 1. Lig (T2) ve Ziraat Türkiye Kupası (TKF) verisi: TFF'nin resmi sitesinden (tff.org).
ESPN ve football-data bu iki yarışmayı yayınlamadığı için tek kaynak TFF'dir.

Çıktı (uygulamanın diğer liglerle aynı biçimde okuduğu dosyalar):
  data/<sezon>/T2.csv            oynanmış lig maçları (football-data biçimi: Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR)
  data/schedule/<sezon>/T2.csv   oynanmamış lig maçları (Date,Time,HomeTeam,AwayTeam,Status,TimeValid)
  data/standings/<sezon>/T2.csv  resmi puan durumu (Team,P,W,D,L,GF,GA,Pts,Deductions)
  data/cup/<sezon>/TKF.csv       kupa maçları (fetch_euro.py kupa biçimi; Stage: first-round ... final, group-a ...)
  data/tff/clubs.csv             TFF kulüp kimliği -> uygulamadaki ad, logo (takım kütüphanesi teams.py bunu okur)
Tarih / saat İngiltere saatidir (diğer bütün dosyalar gibi); TFF Türkiye saatini yazar.

Takım adları: Süper Lig'de de oynamış takımlar football-data adını alır (Elo ve geçmiş maçlar tek takımda
birleşsin diye). Bu eşleşme TFF'nin Süper Lig fikstür listesi ile football-data T1 dosyaları karşılaştırılarak
öğrenilir (aynı ev sahibi / deplasman / skor). Diğer takımlara okunaklı bir ad verilir (sponsor adı atılır);
adı bir kez verilen kulübün adı değişmez (clubs.csv).

Geçmiş sezon dosyaları yalnızca yoksa indirilir; içinde bulunulan sezonda yalnızca yakın haftalar
yenilenir (gece bir kez hepsi). Yalnızca standart kütüphane kullanır.
"""
import csv
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) mactahmin-data-mirror"
BASE = "https://www.tff.org/Default.aspx?pageID="
IST = ZoneInfo("Europe/Istanbul")
LONDON = ZoneInfo("Europe/London")
LEAGUE_SEASONS = 4
CUP_SEASONS = 4  # ligler gibi: bu sezon + 3 geçmiş sezon arşivi

# içinde bulunulan sezonun sayfaları; geçmiş sezonlar arşiv sayfalarından bulunur
CURRENT_PAGE = {"T2": 142, "T1": 198, "TKF": 598}
ARCHIVE_INDEX = {"T2": 563, "T1": 545, "TKF": 411}

CLUBS = f"{ROOT}/tff/clubs.csv"
CLUB_FIELDS = ["KulupId", "Name", "Tff", "Logo"]
LEAGUE_FIELDS = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"]
SCHEDULE_FIELDS = ["Date", "Time", "HomeTeam", "AwayTeam", "Status", "TimeValid"]
STANDING_FIELDS = ["Team", "P", "W", "D", "L", "GF", "GA", "Pts", "Deductions"]
CUP_FIELDS = ["Id", "Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HTHG", "HTAG", "HS", "AS", "HST", "AST",
              "HC", "AC", "HY", "AY", "HR", "AR", "Status", "HomeElo", "AwayElo", "PH", "PD", "PA", "POver25",
              "Stage", "Leg", "AggHome", "AggAway", "Advance", "Note", "Neutral", "ET", "RegHG", "RegAG", "Pv",
              "HomeId", "AwayId"]

ROUNDS = [("ön eleme", "preliminary-round"), ("1.tur", "first-round"), ("2.tur", "second-round"),
          ("3.tur", "third-round"), ("4.tur", "fourth-round"), ("5.tur", "fifth-round"), ("6.tur", "sixth-round"),
          ("son 16", "round-of-16"), ("çeyrek final", "quarterfinals"), ("yarı final", "semifinals"), ("final", "final")]
MONTHS = {"ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6, "temmuz": 7, "ağustos": 8,
          "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12}

# Süper Lig'de oynamamış (ya da eşleşmesi öğrenilemeyen) takımların okunaklı adları: TFF kulüp kimliği -> ad.
# TFF adları sponsor içerir ve sezondan sezona değişir ("EKENLER BETON SİVASSPOR"); kimlik değişmez.
NAMES = {
    # 1. Lig
    "3593": "Boluspor", "2861": "Manisa FK", "130": "Bandırmaspor", "6": "Keçiörengücü", "964": "Esenler Erokspor",
    "3661": "Ümraniyespor", "8758": "Mardin 1969", "3602": "Sarıyer", "82": "Muğlaspor", "3629": "Giresunspor",
    "9387": "Iğdır FK", "4167": "Serik Belediyespor", "2020": "Vanspor", "34": "Batman Petrolspor", "2744": "Tuzlaspor",
    "3591": "Altay", "3594": "Sakaryaspor", "3601": "Bursaspor", "3605": "Adanaspor", "31": "Şanlıurfaspor",
    "4879": "Yeni Malatyaspor",
    # kupa (alt lig takımları)
    "3096": "Beyoğlu Yeni Çarşı", "114": "Turgutlu 1984", "263": "Çayelispor", "3095": "Gaziemir", "4342": "Kastamonuspor",
    "2375": "1461 Trabzon FK", "30": "Kahramanmaraşspor", "37": "Elazığspor", "91": "Nazillispor", "98": "Düzcespor",
    "262": "Kelkit Hürriyet", "3051": "Osmaniyespor", "3641": "Erbaaspor", "4258": "İskenderunspor", "4398": "Erciyes 38",
    "4499": "Kırşehirspor", "4517": "Karaköprü Belediyespor", "4631": "1922 Konyaspor", "6039": "Arnavutköy Belediyespor",
    "8742": "Adana Adaletgücü", "9908": "Kahramanmaraş İstiklal", "10337": "Mazıdağı Fosfatspor", "10467": "Kilis Birlikgücü",
    "2551": "Çankaya FK", "9498": "Adana 01 FK", "4152": "Eskişehir Anadolu", "1484": "Isparta 32", "1515": "Bornova 1877",
    "2035": "Erzincanspor", "2466": "Tokat Metal 1963", "3690": "Karadeniz Ereğli 1980", "3463": "Kapadokya Spor",
    "4491": "Kartalimen Spor", "8486": "Gemlik Sümerbey", "3853": "Bucak Oğuzhanspor", "4485": "Büyükçekmece Gücü",
    "3696": "Büyükçekmece Tepecik", "7787": "Yozgat Bozokspor", "1092": "Küçükçekmece Sinopspor", "131": "İnegölspor",
    "105": "Ayvalıkgücü Belediyespor", "6496": "68 Aksaray Belediyespor", "4908": "Nevşehir Belediyespor",
    "4515": "Viranşehir Belediyespor", "9399": "Niğde Belediyespor", "3292": "Karacabey Belediyespor",
}
# atılacak ekler (kulüp hukuki adı)
SUFFIXES = [" FUTBOL SPOR KULÜBÜ", " FUTBOL KULÜBÜ SK", " FUTBOL KULÜBÜ", " SPOR KULÜBÜ", " FUTBOL A.Ş.", " A.Ş.", " AŞ",
            " KULÜBÜ", " FUTBOL", " FK SPOR KULÜBÜ", " SPORTİF YATIRIMLAR", " SPOR FAALİYETLERİ", " SPORTİF FAALİYETLER",
            " FUTBOL YATIRIMLARI", " SPOR YAT.", " SK"]


def log(*a):
    print(*a, flush=True)


_last = [0.0]


def get(page, query="", tries=3):
    """TFF sayfası (cp1254). Sunucuyu yormamak için istekler arasında kısa bekleme."""
    url = f"{BASE}{page}{query}"
    for i in range(tries):
        wait = 0.35 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            s = raw.decode("cp1254", "replace")
            if "<title>" not in s:
                raise ValueError("boş sayfa")
            return s
        except Exception as e:  # noqa: BLE001
            log(f"  hata ({i + 1}/{tries}) {url}: {e}")
            time.sleep(2 + 4 * i)
    return None


def strip(s):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or ""))).strip()


def season_code(start):
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def season_start(today):
    return today.year if today.month >= 7 else today.year - 1


def to_london(d, hm):
    """TFF tarih + saat (Türkiye) -> İngiltere saati (dd/mm/yyyy, HH:MM, saat belli mi)."""
    valid = bool(hm) and hm != "00:00"
    h, m = (int(x) for x in (hm if valid else "12:00").split(":"))
    loc = datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(LONDON)
    return loc.strftime("%d/%m/%Y"), loc.strftime("%H:%M") if valid else "", valid


def parse_date(text):
    """'05.12.2026' ya da '1 Aralık 2026 13:00' -> (date, 'HH:MM' | '')"""
    text = (text or "").strip()
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}:\d{2}))?", text)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1])), m[4] or ""
    m = re.match(r"(\d{1,2})\s+(\S+)\s+(\d{4})(?:\s+(\d{1,2}:\d{2}))?", text)
    if m and m[2].lower().replace("i̇", "i") in MONTHS:
        return date(int(m[3]), MONTHS[m[2].lower().replace("i̇", "i")], int(m[1])), m[4] or ""
    tl = text.lower()
    for k, v in MONTHS.items():
        if k in tl:
            m = re.search(r"(\d{1,2})\s+\S+\s+(\d{4})(?:\s+(\d{1,2}:\d{2}))?", text)
            if m:
                return date(int(m[2]), v, int(m[1])), m[3] or ""
    return None, ""


# ---------------------------------------------------------------- sayfa ayrıştırma

ROW_START = re.compile(r'id="ctl00_MPane_m_(\d+)_(\d+)_ctnr_m_\d+_\d+_(\w+?)_ctl(\d+)_lblTarih">([^<]*)</span>')


def rows_of(page_html, control):
    """[control] denetimindeki maç satırları: dict(module, date, time, hid, hname, aid, aname, mac, score, extra, header)"""
    out = []
    # tur başlıkları (kupa): satırlardan önce gelen lblGrup
    headers = [(m.start(), m.group(1).strip()) for m in
               re.finditer(r'_lblGrup">([^<]*)</span>', page_html)]
    starts = [m for m in ROW_START.finditer(page_html) if m.group(3) == control]
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else m.end() + 6000
        chunk = page_html[m.end():end]
        saat = re.match(r'\s*(?:</b>)?\s*(?:&nbsp;)?\s*(?:<[^>]*>\s*)*?<span id="[^"]*(?:lbSaat|lblSaat)">([^<]*)</span>', chunk)
        clubs = re.findall(r'kulup[Ii][Dd]=(\d+)"[^>]*>\s*(?:<span[^>]*>)?\s*([^<]+?)\s*<', chunk)
        mac = re.search(r'macId=(\d+)"[^>]*>(.*?)</a>(.*?)(?=kulup[Ii][Dd]=)', chunk, re.S)
        if len(clubs) < 2 or not mac:
            continue
        hdr = ""
        for pos, h in headers:
            if pos < m.start() and h:
                hdr = h
        out.append({
            "module": m.group(2), "date": m.group(5), "time": (saat.group(1).strip() if saat else ""),
            "hid": clubs[0][0], "hname": html.unescape(clubs[0][1]), "aid": clubs[1][0], "aname": html.unescape(clubs[1][1]),
            "mac": mac.group(1), "score": strip(mac.group(2)), "extra": strip(mac.group(3)), "header": hdr,
        })
    return out


def score_of(text):
    m = re.search(r"(\d+)\s*-\s*(\d+)", text or "")
    return (int(m[1]), int(m[2])) if m else None


def archive_pages(kind):
    """Arşiv sayfası: sezon kodu -> sayfa kimliği"""
    s = get(ARCHIVE_INDEX[kind])
    out = {}
    if not s:
        return out
    for pid, y1, y2 in re.findall(r'pageI[Dd]=(\d+)[^"\'>]*["\']?[^>]*>\s*(?:<[^>]+>\s*)*(\d{4})-(\d{4})\s*<', s):
        if int(y2) == int(y1) + 1:
            out[season_code(int(y1))] = int(pid)
    return out


# ---------------------------------------------------------------- kulüpler ve adlar

def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_if_changed(path, text):
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if old != text:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        log(f"  yazıldı: {path}")


def csv_text(fields, rows):
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def tr_title(s):
    """'KARŞIYAKA' -> 'Karşıyaka' (Türkçe büyük / küçük harf)"""
    def word(w):
        if not w:
            return w
        low = w.replace("I", "ı").replace("İ", "i").lower()
        first = low[0]
        first = {"i": "İ", "ı": "I"}.get(first, first.upper())
        return first + low[1:]
    return " ".join(".".join(word(p) for p in w.split(".")) for w in s.split(" "))


def clean_name(tff):
    """TFF hukuki adından okunaklı ad: ekler atılır, Türkçe başlık harfi ("SÖKE 1970 SPOR KULÜBÜ" -> "Söke 1970 Spor")"""
    n = " ".join(tff.replace(" ", " ").split()).upper()
    for _ in range(2):
        for suf in SUFFIXES:
            if n.endswith(suf) and len(n) > len(suf) + 3:
                n = n[: -len(suf)].strip()
    n = tr_title(n)
    n = re.sub(r"\bFk\b", "FK", n)
    n = re.sub(r"\bBld\b", "Bld.", n)
    return n


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").replace("ı", "i").replace("İ", "I")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def learn_t1_names(t1_pages, clubs):
    """TFF Süper Lig fikstür listesi + football-data T1 -> kulüp kimliği: football-data adı (oylama)."""
    votes = defaultdict(Counter)
    for code, pid in t1_pages.items():
        fd = read_csv(f"{ROOT}/{code}/T1.csv")
        if not fd:
            continue
        s = get(pid)
        if not s:
            continue
        # fikstür listesi: ev sahibi, skor, deplasman (tarih yok); her ev/deplasman ikilisi sezonda bir kez oynanır
        trip = re.findall(r'kulupId=(\d+)">[^<]*</a></td>\s*<td[^>]*><a href="[^"]*macId=\d+">\s*(\d+)\s*-\s*(\d+)\s*</a></td>\s*<td[^>]*><a href="[^"]*kulupId=(\d+)"', s)
        by_score = defaultdict(list)
        for r in fd:
            try:
                by_score[(int(r["FTHG"]), int(r["FTAG"]))].append((r["HomeTeam"], r["AwayTeam"]))
            except (KeyError, ValueError):
                continue
        for hid, hg, ag, aid in trip:
            cands = by_score.get((int(hg), int(ag)), [])
            if not cands:
                continue
            w = 1.0 / len(cands)
            for h, a in cands:
                votes[hid][h] += w
                votes[aid][a] += w
    learned = {}
    used = set()
    # en güçlü oylardan başlayarak birebir eşleştir
    flat = sorted(((c, kid, name) for kid, cnt in votes.items() for name, c in cnt.items()), reverse=True)
    for c, kid, name in flat:
        if kid in learned or name in used or c < 3:
            continue
        learned[kid] = name
        used.add(name)
    return learned


def logo_of(kid):
    s = get(28, f"&kulupId={kid}")
    if not s:
        return ""
    m = re.search(r'(https?://fys\.tff\.org/TFFUploadFolder/KulupLogolari[\\/][^"\']+)', s)
    return m.group(1).replace("\\", "/") if m else ""


class Clubs:
    def __init__(self):
        self.rows = {r["KulupId"]: r for r in read_csv(CLUBS)}
        self.learned = {}
        self.logo_budget = 80  # çalışma başına en çok bu kadar kulüp sayfası (logo) istenir

    def name(self, kid, tff_name):
        r = self.rows.get(kid)
        if r is None:
            nm = self.learned.get(kid) or NAMES.get(kid) or clean_name(tff_name)
            r = {"KulupId": kid, "Name": nm, "Tff": tff_name, "Logo": ""}
            self.rows[kid] = r
        else:
            r["Tff"] = tff_name or r.get("Tff", "")
            # öğrenilen football-data adı (ör. Süper Lig'e çıkan takım) elle verilmiş addan, o da kayıtlı addan önce gelir
            want = self.learned.get(kid) or NAMES.get(kid)
            if want and r["Name"] != want:
                r["Name"] = want
        return r["Name"]

    def fill_logos(self, wanted):
        for kid in wanted:
            r = self.rows.get(kid)
            if r is None or r.get("Logo") or self.logo_budget <= 0:
                continue
            self.logo_budget -= 1
            r["Logo"] = logo_of(kid)

    def save(self):
        # aynı ada iki kulüp düşmesin (ör. iki "Belediyespor"): ikincisine kimlik eklenir
        seen = Counter()
        for kid in sorted(self.rows, key=lambda k: int(k)):
            seen[self.rows[kid]["Name"]] += 1
        rows = sorted(self.rows.values(), key=lambda r: int(r["KulupId"]))
        write_if_changed(CLUBS, csv_text(CLUB_FIELDS, rows))


# ---------------------------------------------------------------- lig (1. Lig)

def league_weeks(pid):
    s = get(pid)
    if not s:
        return None, []
    weeks = sorted({int(w) for w in re.findall(rf"pageID={pid}&hafta=(\d+)", s, re.I)})
    return s, weeks


def fetch_league_season(code, pid, current, today, cache_path):
    """Sezonun bütün lig maçları (haftalık sayfalardan, tarih ve saatle)."""
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    first, weeks = league_weeks(pid)
    if not weeks:
        return None, first
    full = not current or datetime.now(timezone.utc).hour < 3 or os.environ.get("TAM_TARAMA") == "1"
    for w in weeks:
        rows = cache.get(str(w))
        if rows and not full:
            dates = [parse_date(r["date"])[0] for r in rows]
            near = any(d and -5 <= (d - today).days <= 12 for d in dates)
            stale = any(d and d < today and not score_of(r["score"]) for d, r in zip(dates, rows))
            if not near and not stale:
                continue
        s = get(pid, f"&hafta={w}")
        if not s:
            continue
        got = [r for r in rows_of(s, "dtlHaftaninMaclari")]
        if got:
            for r in got:
                r["week"] = w
            cache[str(w)] = got
    if current:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    out = []
    for w in sorted(cache, key=int):
        out.extend(cache[w])
    return out, first


def parse_standings(page_html, clubs, names_by_id):
    """Resmi puan cetveli + ceza puanları."""
    j = page_html.find("Sezonu Puan Cetveli")
    k = page_html.find("Ceza Puanı Alan", j)
    seg = page_html[j:k if k > 0 else j + 60000]
    rows = []
    for m in re.finditer(r'kulup[Ii][dD]=(\d+)[^>]*>\s*(?:<[^>]+>\s*)*\d+\.\s*([^<]+)<(.*?)(?=kulup[Ii][dD]=|$)', seg, re.S):
        nums = re.findall(r">\s*(-?\d+)\s*<", m.group(3))
        if len(nums) < 8:
            continue
        p, w, d, l, gf, ga, _av, pts = (int(x) for x in nums[:8])
        name = names_by_id.get(m.group(1)) or clubs.name(m.group(1), html.unescape(m.group(2)).strip())
        rows.append({"Team": name, "P": p, "W": w, "D": d, "L": l, "GF": gf, "GA": ga, "Pts": pts,
                     "Deductions": max(0, 3 * w + d - pts)})
    return rows


def do_league(clubs, today, start):
    pages = {season_code(start): CURRENT_PAGE["T2"]}
    arch = archive_pages("T2")
    for i in range(1, LEAGUE_SEASONS):
        c = season_code(start - i)
        if c in arch and not os.path.exists(f"{ROOT}/{c}/T2.csv"):
            pages[c] = arch[c]
    for code, pid in pages.items():
        current = code == season_code(start)
        log(f"1. Lig {code} (sayfa {pid})")
        rows, first = fetch_league_season(code, pid, current, today, f"{ROOT}/tff/cache_T2_{code}.json")
        if not rows:
            log("  maç bulunamadı")
            continue
        # sayfa başlığındaki sezon doğru mu (arşiv / güncel sayfa karışmasın)
        want = f"{2000 + int(code[:2])}-{2000 + int(code[2:])}"
        if first and want not in first:
            log(f"  sayfa {want} sezonu değil; atlandı")
            continue
        played, sched = [], []
        names = {}
        for r in rows:
            h = clubs.name(r["hid"], r["hname"])
            a = clubs.name(r["aid"], r["aname"])
            names[r["hid"]], names[r["aid"]] = h, a
            d, hm = parse_date(r["date"])
            if not d:
                continue
            t = r["time"] or hm
            ld, lt, valid = to_london(d, t)
            sc = score_of(r["score"])
            if sc:
                ftr = "H" if sc[0] > sc[1] else ("A" if sc[0] < sc[1] else "D")
                played.append({"Div": "T2", "Date": ld, "Time": lt, "HomeTeam": h, "AwayTeam": a,
                               "FTHG": sc[0], "FTAG": sc[1], "FTR": ftr, "_d": d})
            elif current:
                st = "pre" if d >= today - timedelta(days=1) else "postponed"
                sched.append({"Date": ld, "Time": lt, "HomeTeam": h, "AwayTeam": a, "Status": st,
                              "TimeValid": 1 if valid else 0, "_d": d})
        played.sort(key=lambda r: (r["_d"], r["Time"], r["HomeTeam"]))
        sched.sort(key=lambda r: (r["_d"], r["Time"], r["HomeTeam"]))
        write_if_changed(f"{ROOT}/{code}/T2.csv", csv_text(LEAGUE_FIELDS, played))
        log(f"  {len(played)} oynanmış maç")
        if current:
            write_if_changed(f"{ROOT}/schedule/{code}/T2.csv", csv_text(SCHEDULE_FIELDS, sched))
            log(f"  {len(sched)} oynanacak maç")
            if first:
                table = parse_standings(first, clubs, names)
                if len(table) >= 16:
                    write_if_changed(f"{ROOT}/standings/{code}/T2.csv", csv_text(STANDING_FIELDS, table))
                else:
                    log(f"  puan durumu okunamadı ({len(table)} satır)")
        clubs.fill_logos(list(names))


# ---------------------------------------------------------------- kupa

def stage_of(header):
    h = (header or "").lower().replace("i̇", "i")
    for key, st in ROUNDS:
        if key in h.replace(" ", "") or key in h:
            return st
    return ""


def cup_row(r, stage, clubs, today):
    h = clubs.name(r["hid"], r["hname"])
    a = clubs.name(r["aid"], r["aname"])
    d, hm = parse_date(r["date"])
    if not d:
        return None
    ld, lt, _ = to_london(d, r["time"] or hm)
    sc = score_of(r["score"])
    row = {k: "" for k in CUP_FIELDS}
    row.update({"Id": f"tff{r['mac']}", "Div": "TKF", "Date": ld, "Time": lt, "HomeTeam": h, "AwayTeam": a,
                "Stage": stage, "Neutral": 1 if stage == "final" else 0, "Pv": 1, "_d": d})
    if sc:
        hg, ag = sc
        row["Status"] = "post"
        uzt = re.search(r"Uzt\.?\s*(\d+)\s*-\s*(\d+)", r["extra"])
        pen = re.search(r"Pen\.?\s*(\d+)\s*-\s*(\d+)", r["extra"])
        fh, fa = (int(uzt[1]), int(uzt[2])) if uzt else (hg, ag)
        row.update({"FTHG": fh, "FTAG": fa})
        if uzt or pen:
            row.update({"ET": 1, "RegHG": hg, "RegAG": ag})
        if not stage.startswith("group"):
            if fh != fa:
                row["Advance"] = "H" if fh > fa else "A"
            elif pen:
                row["Advance"] = "H" if int(pen[1]) > int(pen[2]) else "A"
                row["Note"] = f"Penaltılar {pen[1]}-{pen[2]}"
    else:
        row["Status"] = "pre" if d >= today - timedelta(days=1) else "postponed"
    return row


def do_cup(clubs, today, start):
    pages = {season_code(start): CURRENT_PAGE["TKF"]}
    arch = archive_pages("TKF")
    for i in range(1, CUP_SEASONS):
        c = season_code(start - i)
        if c in arch and not os.path.exists(f"{ROOT}/cup/{c}/TKF.csv"):
            pages[c] = arch[c]
    for code, pid in pages.items():
        log(f"Türkiye Kupası {code} (sayfa {pid})")
        s = get(pid)
        if not s:
            continue
        rows = []
        main = rows_of(s, "kupaMaclari")
        # tur maçları: tur başlıklı modül (grup modülünün satırlarında ayrı saat alanı var)
        group_modules = {r["module"] for r in main if r["time"] and re.match(r"\d{2}\.\d{2}\.\d{4}", r["date"])}
        for r in main:
            if r["module"] in group_modules:
                continue
            st = stage_of(r["header"])
            row = cup_row(r, st, clubs, today)
            if row:
                rows.append(row)
        # grup aşaması: her grup ve hafta ayrı sayfa
        groups = []
        for g in re.findall(rf"pageID={pid}&grupID=(\d+)#grp", s, re.I):
            if g not in groups:
                groups.append(g)
        weeks = sorted({int(w) for w in re.findall(rf"pageI[Dd]={pid}&(?:amp;)?hafta=(\d+)", s)}) or [1, 2, 3, 4]
        seen = set()
        for gi, g in enumerate(groups):
            letter = "abcdefgh"[gi] if gi < 8 else str(gi)
            for w in weeks:
                gs = get(pid, f"&grupID={g}&hafta={w}")
                if not gs:
                    continue
                for r in rows_of(gs, "kupaMaclari"):
                    if not r["time"] or r["mac"] in seen:
                        continue
                    seen.add(r["mac"])
                    row = cup_row(r, f"group-{letter}", clubs, today)
                    if row:
                        rows.append(row)
        if not rows:
            log("  maç bulunamadı")
            continue
        # aynı maç iki kez (ör. tur sayfası + grup sayfası) yazılmasın
        uniq = {}
        for r in rows:
            uniq[r["Id"]] = r
        rows = sorted(uniq.values(), key=lambda r: (r["_d"], r["Time"], r["HomeTeam"]))
        write_if_changed(f"{ROOT}/cup/{code}/TKF.csv", csv_text(CUP_FIELDS, rows))
        log(f"  {len(rows)} maç ({Counter(r['Stage'] for r in rows)})")
        if code == season_code(start):
            clubs.fill_logos(sorted({k for r in main for k in (r['hid'], r['aid'])}))


def main():
    today = datetime.now(IST).date()
    start = season_start(today)
    clubs = Clubs()
    # Süper Lig'de oynamış takımların football-data adları (kulüp listesi dosyası yoksa ya da gece)
    if not os.path.exists(CLUBS) or datetime.now(timezone.utc).hour < 3 or os.environ.get("TAM_TARAMA") == "1":
        t1 = {season_code(start): CURRENT_PAGE["T1"]}
        arch = archive_pages("T1")
        for i in range(1, LEAGUE_SEASONS):
            c = season_code(start - i)
            if c in arch:
                t1[c] = arch[c]
        clubs.learned = learn_t1_names(t1, clubs)
        log(f"Süper Lig ad eşleşmesi: {len(clubs.learned)} kulüp")
    else:
        # önceki eşleşmeler clubs.csv'de
        pass
    ok = True
    try:
        do_league(clubs, today, start)
    except Exception as e:  # noqa: BLE001
        log(f"1. Lig hatası: {e}")
        ok = False
    try:
        do_cup(clubs, today, start)
    except Exception as e:  # noqa: BLE001
        log(f"Kupa hatası: {e}")
        ok = False
    clubs.save()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
