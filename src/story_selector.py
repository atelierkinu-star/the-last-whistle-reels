from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import requests
from google import genai
from google.genai import types

from src.db import get_recent_regions, get_recent_titles, is_processed

WIKI_USER_AGENT = "TheLastWhistleBot/1.0 (https://github.com/atelierkinu-star)"


@dataclass
class FootballStory:
    story_id: str
    title: str
    wiki_title: str
    region: str  # "global" or "turkey"
    hook_angle: str


SEED_STORIES: list[FootballStory] = [
    FootballStory("istanbul-2005", "2005 İstanbul Mucizesi: Liverpool 3-0'dan Nasıl Döndü?", "2005 UEFA Champions League final", "global", "Devre arasında 3-0 gerideyken 6 dakikada geri dönen Liverpool'un Atatürk Olimpiyat Stadyumu'ndaki mucizesi"),
    FootballStory("galatasaray-2000", "2000 Kopenhag: Galatasaray'ın Namağlup UEFA Kupası Zaferi", "2000 UEFA Cup final", "turkey", "Türk futbol tarihinin ilk Avrupa kupası, Popescu'nun son penaltısı ve Kopenhag gecesi"),
    FootballStory("leicester-2016", "5000'de 1 İhtimal: Leicester City'nin İmkansız Şampiyonluğu", "2015–16 Leicester City F.C. season", "global", "Küme düşmekten kurtulan takımın 1 yıl sonra Premier League devlerini devirmesi"),
    FootballStory("euro-2008-czech", "Euro 2008 Cenevre Mucizesi: Türkiye 3-2 Çekya", "Turkey at UEFA Euro 2008", "turkey", "Son 15 dakikaya 2-0 geride giren Türkiye'nin Nihat Kahveci ve Arda Turan ile mucizevi dönüşü"),
    FootballStory("maradona-1986", "1986: Tanrı'nın Eli ve Yüzyılın Golü Aynı Maçta", "Argentina v England (1986 FIFA World Cup)", "global", "Diego Maradona'nın 4 dakika arayla attığı hem en tartışmalı hem en büyüleyici iki gol"),
    FootballStory("camp-nou-1999", "1999 Camp Nou: Son 2 Dakikada Çalınan Şampiyonlar Ligi", "1999 UEFA Champions League final", "global", "Bayern Münih kupayı kaldırmaya hazırlanırken uzatmalarda Sheringham ve Solskjaer'in şoku"),
    FootballStory("euro-2008-croatia", "120+2'de Gelen Mucize: Türkiye - Hırvatistan (Euro 2008)", "UEFA Euro 2008 knockout stage", "turkey", "119. dakikada yıkılan Türkiye'nin Semih Şentürk ile son saniyede hayata dönüşü"),
    FootballStory("ronaldinho-bernabeu", "Ronaldinho'nun Santiago Bernabéu'da Ayakta Alkışlandığı Gece", "Ronaldinho", "global", "Real Madrid taraftarlarının ezeli rakip Barcelona yıldızını ayakta alkışladığı tarihi El Clásico"),
    FootballStory("turkey-2002", "2002 Dünya Kupası: Türkiye'nin Dünya Üçüncülüğü Destanı", "Turkey at the 2002 FIFA World Cup", "turkey", "İlhan Mansız'ın altın golü ve Hakan Şükür'ün 11. saniye golüyle gelen tarihi üçüncülük"),
    FootballStory("roberto-carlos-1997", "1997: Fizik Kurallarını Altüst Eden Frikik (Roberto Carlos)", "Le Tournoi de France (1997)", "global", "Topun kale dışına giderken imkansız bir falsoyla ağlara döndüğü an"),
    FootballStory("messi-napkin", "Futbol Tarihini Değiştiren Peçete: Messi'nin İlk Sözleşmesi", "Lionel Messi", "global", "13 yaşındaki Lionel Messi'nin Barcelona ile bir restoran peçetesine imzaladığı tarihi kontrat"),
    FootballStory("pele-ceasefire", "Pelé Futbol Oynasın Diye 48 Saat Durdurulan Savaş", "Pelé", "global", "1969'da Nijerya İç Savaşı'nın Pelé'nin gösteri maçı için 48 saatliğine ateşkes ilan etmesi"),
    FootballStory("aguero-9320", "93:20! Premier League Tarihinin En Dramatik Son Saniyesi", "Manchester City F.C. 3–2 Queens Park Rangers F.C.", "global", "44 yıllık şampiyonluk hasretini uzatmaların son saniyesinde bitiren Agüero golü"),
    FootballStory("brazil-germany-17", "Mineirazo: Brezilya'yı Evinde Yıkan Tarihi 7-1", "Brazil v Germany (2014 FIFA World Cup)", "global", "Dünya Kupası yarı finalinde Almanya'nın 6 dakikada 4 gol atıp Brezilya'yı şoka sokması"),
    FootballStory("zidane-2006", "2006 Berlin Finali: Zidane'ın Kırmızı Kartla Veda Ettiği Gece", "2006 FIFA World Cup final", "global", "Futbol tarihinin en büyük efsanelerinden birinin Dünya Kupası finalinde Materazzi olayıyla vedası"),
    FootballStory("greece-2004", "Euro 2004: Tüm Avrupa'yı Şok Eden Yunanistan Mucizesi", "UEFA Euro 2004", "global", "Turnuva öncesi 150'de 1 şans verilen Yunanistan'ın Portekiz'i iki kez yenip kupayı alması"),
    FootballStory("hagi-kadikoy", "Karpatların Maradonası: Gheorghe Hagi ve Süper Kupa Zaferi", "Gheorghe Hagi", "turkey", "Real Madrid'i deviren Galatasaray'ın ve Türk futbolunu değiştiren Hagi efsanesi"),
    FootballStory("qatar-2022-final", "Tarihin En İyi Finali: Messi vs Mbappé (Arjantin - Fransa 2022)", "2022 FIFA World Cup final", "global", "Mbappé'nin hat-trick'i, 3-3'lük çılgın düello ve Messi'nin kariyerindeki son eksik parça"),
    FootballStory("remontada-61", "La Remontada: Barcelona 4-0'dan Nasıl 6-1 Döndü?", "FC Barcelona 6–1 Paris Saint-Germain FC", "global", "Şampiyonlar Ligi tarihinde ilk kez 4-0'lık ilk maçtan sonra Sergi Roberto'nun 90+5 mucizesi"),
    FootballStory("alex-de-souza", "Heykeli Dikilen Maestro: Alex de Souza'nın Türkiye Hikayesi", "Alex (footballer, born 1977)", "turkey", "Fenerbahçe tarihine altın harflerle kazınan asistleri, golleri ve taraftarla kurduğu eşsiz bağ"),
    FootballStory("metin-oktay", "Taçsız Kral Metin Oktay: 'Bizi Sevenleri Üzmeyelim Baba'", "Metin Oktay", "turkey", "Ağları yırtan golü, efsane sadakati ve Türk futbolunun unutulmaz gol kralı"),
    FootballStory("lefter-kucukandonyadis", "Ordinaryüs Lefter: Türk Futbolunun İlk Büyük İkonu", "Lefter Küçükandonyadis", "turkey", "Büyükada'dan dünya sahalarına uzanan, Fenerbahçe ve Milli Takım tarihinin efsane 10 numarası"),
    FootballStory("mourinho-porto-2004", "2004: José Mourinho ve Porto'nun Şampiyonlar Ligi Şoku", "2004 UEFA Champions League final", "global", "Old Trafford'da taç çizgisine koşan genç Mourinho'nun mütevazı Porto'yu zirveye taşıması"),
    FootballStory("clough-forest", "2. Lig'den Avrupa Şampiyonluğuna: Brian Clough'un Nottingham Forest'ı", "Nottingham Forest F.C.", "global", "İngiltere 2. Ligi'nden aldığı takımı üst üste 2 kez Avrupa şampiyonu yapan dahi teknik direktör"),
    FootballStory("kante-story", "Çöpten Şampiyonlar Ligi Kupasına: N'Golo Kanté'nin Hikayesi", "N'Golo Kanté", "global", "Paris sokaklarında atık toplayan çocukluktan dünyanın en sevilen orta sahasına uzanan yolculuk"),
    FootballStory("vardy-story", "Fabrika İşçisinden Premier League Şampiyonluğuna: Jamie Vardy", "Jamie Vardy", "global", "8. ligde oynarken haftada 30 sterlin kazanan Vardy'nin tarihe geçen gol serisi"),
]


def fetch_wiki_facts(wiki_title: str) -> str:
    """Fetch verified historical summary from Wikipedia API."""
    headers = {"User-Agent": WIKI_USER_AGENT}
    for lang in ("en", "tr"):
        try:
            r = requests.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "titles": wiki_title,
                    "prop": "extracts",
                    "exintro": 0,
                    "explaintext": 1,
                    "exchars": 3800,
                    "redirects": 1,
                    "format": "json",
                },
                headers=headers,
                timeout=12,
            )
            if not r.ok:
                continue
            pages = (r.json().get("query") or {}).get("pages") or {}
            page = next(iter(pages.values()), {})
            extract = (page.get("extract") or "").strip()
            if len(extract) > 200:
                return extract[:3800]
        except Exception:
            continue
    return ""


def pick_next_story(client: genai.Client, model_name: str, db_path: Path, story_id: str | None = None) -> FootballStory:
    """Pick the next unproduced Global/Turkish football history story."""
    if story_id:
        for s in SEED_STORIES:
            if s.story_id == story_id:
                return s
        raise ValueError(f"Bilinmeyen story_id: {story_id}")

    unseen = [s for s in SEED_STORIES if not is_processed(db_path, s.story_id, s.title)]
    if unseen:
        recent_regions = get_recent_regions(db_path, limit=3)
        # Mix Global and Turkish stories (~2 Global, 1 Turkish)
        turkey_recent = sum(1 for r in recent_regions[:2] if r == "turkey")
        preferred_region = "global" if turkey_recent >= 1 else "turkey"
        pool = [s for s in unseen if s.region == preferred_region] or unseen
        return pool[0]

    # Infinite AI-discovered verified stories once seed list is exhausted
    recent_titles = get_recent_titles(db_path, limit=30)
    prompt = (
        "Sen 'The Last Whistle' futbol belgeseli editörüsün.\n"
        "Aşağıdaki listede OLMAYAN, futbol tarihinde yaşanmış tüyler ürperten ve gerçek bir tarihi futbol hikayesi seç.\n"
        f"Daha önce anlatılanlar: {json.dumps(recent_titles, ensure_ascii=False)}\n\n"
        "Sadece geçerli JSON dön:\n"
        '{"story_id": "<kebab-case>", "title": "<Türkçe başlık>", "wiki_title": "<Tam İngilizce Wikipedia makale başlığı>", "region": "global veya turkey", "hook_angle": "<kısa açı>"}'
    )
    resp = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.7),
    )
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip())
    d = json.loads(cleaned)
    return FootballStory(
        story_id=d["story_id"],
        title=d["title"],
        wiki_title=d["wiki_title"],
        region=d.get("region", "global"),
        hook_angle=d.get("hook_angle", ""),
    )
