# mactahmin-data

Maç Tahmin Android uygulaması için veri aynası. GitHub Actions günde iki kez
[football-data.co.uk](https://www.football-data.co.uk) adresindeki ücretsiz CSV dosyalarını
(Süper Lig, Premier League, La Liga, Bundesliga, Serie A, Ligue 1 ve fikstür) `data/` klasörüne kopyalar.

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

Lig aşamasının resmi puan tablosu `data/euro/<sezon>/<KOD>_table.csv` dosyasındadır
(`Rank, Team, P, W, D, L, GF, GA, GD, Pts, Note`). Takım güç reytingleri
[ClubElo](http://clubelo.com)'dan `data/elo/` klasörüne kopyalanır.
