# mactahmin-data

Santra Live uygulamasının ve santralive.com sitesinin veri deposu. GitHub Actions 3 saatte bir
lisanslı veri kaynağından ([API-Football](https://www.api-football.com), ücretli plan) güncel sezonu çeker ve
`data/` klasörüne yazar. Uygulama ve site yalnızca bu klasörü okur.

Yarışmalar: Süper Lig, TFF 1. Lig, Premier League, Championship, La Liga, LaLiga 2, Bundesliga, 2. Bundesliga,
Serie A, Serie B, Ligue 1, Ligue 2; Şampiyonlar Ligi, Avrupa Ligi, Konferans Ligi; Türkiye Kupası, FA Cup,
Lig Kupası, Kral Kupası, DFB-Pokal, İtalya Kupası, Fransa Kupası.

## Veri hattı

`fetch_apif.py --write` (anahtar `APISPORTS_KEY` gizli değişkeninde):

1. **Kayıt** `apif/store/<sezon>/<KOD>.jsonl` (lisans gereği **gizli depoda**: `oguzkazankaya/mactahmin-apif`; workflow
   `STORE_TOKEN` gizli anahtarıyla bu klasöre açar ve sonra geri yazar): maç başına bir satır (skor, tur, takımlar; bitmiş maçta istatistik,
   olaylar, kadrolar ve oyuncu istatistikleri). Bitmiş maçın ayrıntısı bir kez alınır ve donar; biten sezonlar bir
   daha istenmez. Süren sezonun listesi günde bir, bugünün ve dünün maçları her çalışmada (tarih başına tek istek)
   yenilenir. Ayrıntılar 20 maçlık paketlerle istenir.
2. **Ek bilgiler** (yalnızca süren sezon, `apif/store/<sezon>/_*.json`): bahis oranları (lig başına 6 saatte bir;
   3 saat içinde maç varsa 90 dakikada bir, maç başlayınca donar), puan durumları (yeni sonuç varsa 6 saatte bir, yoksa
   günde bir), takım kadroları (haftada bir; transfer dönemlerinde iki günde bir) ve oyuncu bilgileri (takım başına ayda
   bir; kadroya yeni giren oyuncu tek tek).
3. **Yazım** (`apif_write.py`): süren sezonun dosyaları eski biçimleriyle `data/` altına yazılır. Geçmiş sezonların
   dosyalarına dokunulmaz.

İstek bütçesi: olağan çalışma 50-150 istek (çalışma başına üst sınır 500); günlük hakkın 2500'ü canlı skor sunucusuna
(Supabase) bırakılır. Günlük kullanım her çalışmada gizli depodaki `usage.csv` dosyasına yazılır, %85'i geçerse uyarı verilir.

Ardından `bulletin.sh` uygulamanın tahmin motoruyla bülteni (`data/bulletin/`) üretir.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `data/<sezon>/<LİG>.csv` | Oynanmış lig maçları: football-data.co.uk sütun düzeni (skor, şut, korner, kart, xG, oranlar) |
| `data/fixtures.csv` | Önümüzdeki 8 günün lig maçları ve oranları (bahis şirketleri ortalaması ve Bet365) |
| `data/schedule/<sezon>/<LİG>.csv` | Bütün sezon fikstürü (`Date,Time,HomeTeam,AwayTeam,Status,TimeValid`, İngiltere saati) |
| `data/euro/<sezon>/<KOD>.csv`, `data/cup/<sezon>/<KOD>.csv` | Avrupa ve yerel kupalar (tur, ayak, toplam skor, tur atlayan, penaltılar) |
| `data/euro/<sezon>/<KOD>_table.csv` | Lig aşaması puan tablosu |
| `data/standings/<sezon>/<LİG>.csv` | Resmi puan durumu (`Deductions`: puan silme cezası) |
| `data/teams.csv` | Takım kütüphanesi: uygulamadaki ad, görünen ad, kısa ad, API takım kimliği, logo, yarışmalar |
| `data/players/<sezon>/` | Takım kadroları, oyuncu bilgileri ve maç maç oyuncu istatistikleri (`team/<API takım kimliği>.json`, `index.csv`) |
| `data/players/<sezon>/leaders.csv` | Yarışma başına gol ve asist krallığı (ilk 25; maç maç oyuncu istatistiklerinden) |
| `data/bulletin/` | Günlük bülten (tahminler, öneriler) |
| `data/events/<sezon>/<KOD>.json` | Maç olayları: goller (asistiyle), kartlar, oyuncu değişiklikleri (`[tarih, ev, deplasman, [[dakika, tür, ev mi, oyuncu, öbür oyuncu], ...]]`). Süren sezonunki her çalışmada yazılır |
| `data/archive/teams.csv` | Arşiv dizini: takım -> arşiv sezonları ve oynadığı yarışmalar |

Takım adları önceki veriyle aynı kalır (`apif/teams.csv`: API kimliği -> uygulamadaki ad); yeni takım API adıyla eklenir.
Takım ve yarışma logoları bir kez indirilip `logos/t/<API takım kimliği>.png`, `logos/l/<API lig kimliği>.png`
olarak saklanır; uygulama ve site logoları buradan gösterir. Oyuncu fotoğrafları veri kaynağının görsel sunucusundan
(`media.api-sports.io`) gösterilir ve telefonda / tarayıcıda önbelleğe alınır.

Geçmiş sezon dosyalarının bir kısmı (2023-24 .. 2025-26) önceki kaynaklardan derlenmiştir ve olduğu gibi arşivde durur.

## Arşiv (2010-11 .. 2022-23)

Veri kaynağının en eski sezonlarından (ligine göre 2010-11 ile 2021-22 arası) 2022-23'e kadar bütün maçlar bir kez
indirildi; ham kayıt gizli depoda ayrı daldadır (`mactahmin-apif`, `arsiv` dalı) ve bir daha istenmez. Bu sezonların
maç dosyaları (`data/<sezon>/`, `data/euro|cup/<sezon>/`), olay dosyaları ve takım dizini `apif_archive.py` ile
bir kez yazıldı. Uygulama bu sezonları açılışta okumaz: takım sayfasında eski bir sezon seçilince indirir ve saklar
(tahmin modeli yalnızca son 4 sezonu kullanır).
