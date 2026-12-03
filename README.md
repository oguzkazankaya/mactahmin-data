# mactahmin-data

Maç Tahmin Android uygulaması için veri aynası. GitHub Actions 3 saatte bir
[football-data.co.uk](https://www.football-data.co.uk) adresindeki ücretsiz CSV dosyalarını
(Süper Lig, Premier League, La Liga, Bundesliga, Serie A, Ligue 1, bu beş ülkenin 2. ligleri — Championship,
LaLiga 2, 2. Bundesliga, Serie B, Ligue 2 — ve fikstür) `data/` klasörüne kopyalar.

Veri kaynağı: football-data.co.uk

## Avrupa kupaları

`fetch_euro.py` Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi maçlarını (fikstür, sonuç, korner, şut, kart)
ESPN'den alıp `data/euro/<sezon>/{UCL,UEL,UECL}.csv` dosyalarına yazar (son 3 sezon, 120 gün ileriye kadar fikstür).

Ek sütunlar:

| Sütun | Anlamı |
|---|---|
| `Stage` | Tur: `league-phase`, `knockout-round-playoffs`, `round-of-16`, `quarterfinals`, `semifinals`, `final` |
| `Leg` | Eleme turunda 1. maç / rövanş (1 / 2) |
| `AggHome`, `AggAway` | Rövanştan sonraki toplam skor |
| `Advance` | Tur atlayan: `H` ev sahibi, `A` deplasman |
| `Note` | ESPN notu (ör. "2nd Leg - X advance 3-1 on aggregate", penaltılar) |
| `Neutral` | Tarafsız saha (final) |

Yerel kupalar (FA Cup `FAC`, Lig Kupası `EFL`, Kral Kupası `CDR`) aynı biçimde `data/cup/<sezon>/<KOD>.csv`
dosyalarına yazılır. `HomeId`, `AwayId`: ESPN takım kimlikleri (logolar ve takım kütüphanesi için).

Lig aşamasının resmi puan tablosu `data/euro/<sezon>/<KOD>_table.csv` dosyasındadır
(`Rank, Team, P, W, D, L, GF, GA, GD, Pts, Note`). Takım güç reytingleri
[ClubElo](http://clubelo.com)'dan `data/elo/` klasörüne kopyalanır.

## Sezon fikstürü

`fetch_schedule.py` 11 ligin bütün sezon fikstürünü ESPN'den alır (football-data yalnızca birkaç gün sonrasını
yayınlar): `data/schedule/<sezon>/<KOD>.csv` (`Date,Time,HomeTeam,AwayTeam,Status`, İngiltere saati, ESPN adları).

## Takım kütüphanesi

`teams.py` bütün lig ve kupa takımlarını `data/teams.csv` dosyasında toplar: uygulamadaki ad (football-data adı;
ligde yoksa ESPN adı), ESPN tam adı, kısa adı, kimliği, logo adresi, yarışmaları. ESPN ve football-data adları
arasındaki köprü bir kez öğrenilip saklanır (eşleşmeyen takımın ESPN fikstüründeki skorlar football-data maçlarıyla
oylanır); lig takım listeleri günde bir yenilenir. Eşlenemeyen lig takımları `data/teams_unmatched.txt` dosyasındadır.

## Doğrulama

`verify.py` her güncellemede football-data verisini ESPN ile karşılaştırır:

- skoru farklı çıkan maçlar düzeltilir, veri kaynağına henüz girmemiş sonuçlar eklenir,
- ertelenen / saati değişen maçların tarih ve saati güncellenir,
- lig puan silme cezaları resmi tablodan alınır (`data/standings/<sezon>/<KOD>.csv`).

Düzeltmeler `data/corrections.csv` dosyasındadır; uygulama her açılışta indirip uygular. Özet: `data/verify.txt`.
