# mactahmin-data

Maç Tahmin Android uygulaması için veri aynası. GitHub Actions günde iki kez
[football-data.co.uk](https://www.football-data.co.uk) adresindeki ücretsiz CSV dosyalarını
(Süper Lig, Premier League, La Liga, Bundesliga, Serie A, Ligue 1 ve fikstür) `data/` klasörüne kopyalar.

Veri kaynağı: football-data.co.uk

## Avrupa kupaları

`fetch_euro.py` Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi maçlarını (fikstür, sonuç, korner, şut, kart)
ESPN'den alıp `data/euro/<sezon>/{UCL,UEL,UECL}.csv` dosyalarına yazar. Takım güç reytingleri
[ClubElo](http://clubelo.com)'dan `data/elo/` klasörüne kopyalanır.
