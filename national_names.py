"""Milli takımların Türkçe adları (API-Football'daki ad -> uygulamada görünen ad).

Sözlükte olmayan ad milli takım sayılmaz: hazırlık maçları listesindeki kulüp takımları (ör. "Alanyaspor"),
B takımları ve FIFA üyesi olmayan karmalar (ör. "Basque Country") böylece dışarıda kalır (fetch_apif.friendly_ok).
"""

TR = {
    # Avrupa (UEFA)
    "Albania": "Arnavutluk", "Andorra": "Andorra", "Armenia": "Ermenistan", "Austria": "Avusturya",
    "Azerbaijan": "Azerbaycan", "Belarus": "Belarus", "Belgium": "Belçika", "Bosnia & Herzegovina": "Bosna-Hersek",
    "Bosnia and Herzegovina": "Bosna-Hersek", "Bulgaria": "Bulgaristan", "Croatia": "Hırvatistan", "Cyprus": "Güney Kıbrıs",
    "Czech Republic": "Çekya", "Czechia": "Çekya", "Denmark": "Danimarka", "England": "İngiltere", "Estonia": "Estonya",
    "Faroe Islands": "Faroe Adaları", "Finland": "Finlandiya", "France": "Fransa", "Georgia": "Gürcistan",
    "Germany": "Almanya", "Gibraltar": "Cebelitarık", "Greece": "Yunanistan", "Hungary": "Macaristan",
    "Iceland": "İzlanda", "Israel": "İsrail", "Italy": "İtalya", "Kazakhstan": "Kazakistan", "Kosovo": "Kosova",
    "Latvia": "Letonya", "Liechtenstein": "Lihtenştayn", "Lithuania": "Litvanya", "Luxembourg": "Lüksemburg",
    "Malta": "Malta", "Moldova": "Moldova", "Montenegro": "Karadağ", "Netherlands": "Hollanda",
    "FYR Macedonia": "Kuzey Makedonya", "North Macedonia": "Kuzey Makedonya", "Northern Ireland": "Kuzey İrlanda",
    "Norway": "Norveç", "Poland": "Polonya", "Portugal": "Portekiz", "Rep. Of Ireland": "İrlanda",
    "Republic of Ireland": "İrlanda", "Ireland": "İrlanda", "Romania": "Romanya", "Russia": "Rusya",
    "San Marino": "San Marino", "Scotland": "İskoçya", "Serbia": "Sırbistan", "Slovakia": "Slovakya",
    "Slovenia": "Slovenya", "Spain": "İspanya", "Sweden": "İsveç", "Switzerland": "İsviçre", "Türkiye": "Türkiye",
    "Turkey": "Türkiye", "Ukraine": "Ukrayna", "Wales": "Galler",
    # Güney Amerika (CONMEBOL)
    "Argentina": "Arjantin", "Bolivia": "Bolivya", "Brazil": "Brezilya", "Chile": "Şili", "Colombia": "Kolombiya",
    "Ecuador": "Ekvador", "Paraguay": "Paraguay", "Peru": "Peru", "Uruguay": "Uruguay", "Venezuela": "Venezuela",
    # Kuzey / Orta Amerika ve Karayipler (CONCACAF)
    "Anguilla": "Anguilla", "Antigua and Barbuda": "Antigua ve Barbuda", "Antigua & Barbuda": "Antigua ve Barbuda",
    "Aruba": "Aruba", "Bahamas": "Bahamalar", "Barbados": "Barbados", "Belize": "Belize", "Bermuda": "Bermuda",
    "British Virgin Islands": "Britanya Virjin Adaları", "Canada": "Kanada", "Cayman Islands": "Cayman Adaları",
    "Costa Rica": "Kosta Rika", "Cuba": "Küba", "Curaçao": "Curaçao", "Curacao": "Curaçao", "Dominica": "Dominika",
    "Dominican Republic": "Dominik Cumhuriyeti", "El Salvador": "El Salvador", "Grenada": "Grenada",
    "Guatemala": "Guatemala", "Guyana": "Guyana", "Haiti": "Haiti", "Honduras": "Honduras", "Jamaica": "Jamaika",
    "Mexico": "Meksika", "Montserrat": "Montserrat", "Nicaragua": "Nikaragua", "Panama": "Panama",
    "Puerto Rico": "Porto Riko", "St. Kitts and Nevis": "Saint Kitts ve Nevis", "Saint Kitts and Nevis": "Saint Kitts ve Nevis",
    "St. Lucia": "Saint Lucia", "Saint Lucia": "Saint Lucia", "St. Vincent / Grenadines": "Saint Vincent ve Grenadinler",
    "Saint Vincent and the Grenadines": "Saint Vincent ve Grenadinler", "Suriname": "Surinam",
    "Trinidad and Tobago": "Trinidad ve Tobago", "Turks and Caicos": "Turks ve Caicos Adaları",
    "US Virgin Islands": "ABD Virjin Adaları", "USA": "ABD", "United States": "ABD",
    # Afrika (CAF)
    "Algeria": "Cezayir", "Angola": "Angola", "Benin": "Benin", "Botswana": "Botsvana", "Burkina Faso": "Burkina Faso",
    "Burundi": "Burundi", "Cameroon": "Kamerun", "Cape Verde Islands": "Yeşil Burun Adaları", "Cape Verde": "Yeşil Burun Adaları",
    "Central African Republic": "Orta Afrika Cumhuriyeti", "Chad": "Çad", "Comoros": "Komorlar", "Congo": "Kongo",
    "Congo DR": "Demokratik Kongo", "Djibouti": "Cibuti", "Egypt": "Mısır", "Equatorial Guinea": "Ekvator Ginesi",
    "Eritrea": "Eritre", "Eswatini": "Esvatini", "Ethiopia": "Etiyopya", "Gabon": "Gabon", "Gambia": "Gambiya",
    "Ghana": "Gana", "Guinea": "Gine", "Guinea-Bissau": "Gine-Bissau", "Ivory Coast": "Fildişi Sahili",
    "Kenya": "Kenya", "Lesotho": "Lesotho", "Liberia": "Liberya", "Libya": "Libya", "Madagascar": "Madagaskar",
    "Malawi": "Malavi", "Mali": "Mali", "Mauritania": "Moritanya", "Mauritius": "Mauritius", "Morocco": "Fas",
    "Mozambique": "Mozambik", "Namibia": "Namibya", "Niger": "Nijer", "Nigeria": "Nijerya", "Rwanda": "Ruanda",
    "Sao Tome and Principe": "São Tomé ve Príncipe", "Senegal": "Senegal", "Seychelles": "Seyşeller",
    "Sierra Leone": "Sierra Leone", "Somalia": "Somali", "South Africa": "Güney Afrika", "South Sudan": "Güney Sudan",
    "Sudan": "Sudan", "Tanzania": "Tanzanya", "Togo": "Togo", "Tunisia": "Tunus", "Uganda": "Uganda",
    "Zambia": "Zambiya", "Zimbabwe": "Zimbabve",
    # Asya (AFC)
    "Afghanistan": "Afganistan", "Australia": "Avustralya", "Bahrain": "Bahreyn", "Bangladesh": "Bangladeş",
    "Bhutan": "Butan", "Brunei": "Brunei", "Cambodia": "Kamboçya", "China": "Çin", "Chinese Taipei": "Çin Taipei",
    "Guam": "Guam", "Hong Kong": "Hong Kong", "India": "Hindistan", "Indonesia": "Endonezya", "Iran": "İran",
    "Iraq": "Irak", "Japan": "Japonya", "Jordan": "Ürdün", "Kuwait": "Kuveyt", "Kyrgyzstan": "Kırgızistan",
    "Laos": "Laos", "Lebanon": "Lübnan", "Macao": "Makao", "Malaysia": "Malezya", "Maldives": "Maldivler",
    "Mongolia": "Moğolistan", "Myanmar": "Myanmar", "Nepal": "Nepal", "North Korea": "Kuzey Kore", "Oman": "Umman",
    "Pakistan": "Pakistan", "Palestine": "Filistin", "Philippines": "Filipinler", "Qatar": "Katar",
    "Saudi Arabia": "Suudi Arabistan", "Singapore": "Singapur", "South Korea": "Güney Kore", "Sri Lanka": "Sri Lanka",
    "Syria": "Suriye", "Tajikistan": "Tacikistan", "Thailand": "Tayland", "Timor-Leste": "Doğu Timor",
    "Turkmenistan": "Türkmenistan", "United Arab Emirates": "Birleşik Arap Emirlikleri", "Uzbekistan": "Özbekistan",
    "Vietnam": "Vietnam", "Yemen": "Yemen",
    # Okyanusya (OFC)
    "Fiji": "Fiji", "New Caledonia": "Yeni Kaledonya", "New Zealand": "Yeni Zelanda", "Papua New Guinea": "Papua Yeni Gine",
    "Samoa": "Samoa", "Solomon Islands": "Solomon Adaları", "Tahiti": "Tahiti", "Tonga": "Tonga", "Vanuatu": "Vanuatu",
}


def tr(api_name):
    """Türkçe ad; sözlükte yoksa API adı"""
    return TR.get(api_name, api_name)


def is_national(api_name):
    return api_name in TR
