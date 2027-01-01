from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from src.story_selector import FootballStory


def _load_growth_block() -> str:
    """Load latest data-driven growth rules from data/growth_rules.json if available."""
    try:
        rules_path = Path(__file__).resolve().parent.parent / "data" / "growth_rules.json"
        if not rules_path.exists():
            return ""
        data = json.loads(rules_path.read_text(encoding="utf-8"))
        lines = []
        if data.get("prompt_tuning_rule"):
            lines.append(f"- Ana Strateji Kuralı: {data['prompt_tuning_rule']}")
        for pat in (data.get("winning_patterns") or [])[:2]:
            lines.append(f"- Kazanan Kalıp: {pat}")
        for imp in (data.get("top_improvements") or [])[:3]:
            lines.append(f"- İyileştirme: {imp}")
        if not lines:
            return ""
        return "\nVERİYE DAYALI OTOMATİK BÜYÜME KURALLARI (son performans analizinden):\n" + "\n".join(lines) + "\n"
    except Exception:
        return ""


def _parse_json_response(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _is_transient_gemini_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL"))


def _generate_with_retry(
    client: genai.Client,
    model_name: str,
    contents: str,
    config: types.GenerateContentConfig,
    fallback_models: tuple[str, ...] = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
):
    models_to_try = [model_name] + [m for m in fallback_models if m != model_name]
    delays = (6, 15)
    last_exc: Exception | None = None

    for m in models_to_try:
        for attempt in range(3):
            try:
                return client.models.generate_content(model=m, contents=contents, config=config)
            except Exception as exc:
                last_exc = exc
                if not _is_transient_gemini_error(exc):
                    raise
                if attempt < len(delays):
                    wait_s = delays[attempt]
                    print(f"[script_writer] Gemini gecici hata ({m}, deneme {attempt + 1}/3), {wait_s}s bekleniyor...")
                    time.sleep(wait_s)
                else:
                    print(f"[script_writer] {m} yanit vermedi, sonraki yedek modele geciliyor...")

    assert last_exc is not None
    raise last_exc


def generate_documentary_script(
    client: genai.Client,
    model_name: str,
    story: FootballStory,
    wiki_facts: str,
) -> dict[str, Any]:
    """Generate a dramatic, historically accurate 40-52s Turkish football documentary script."""
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prompt = (
        f"BUGÜNÜN TARİHİ: {today_str}.\n"
        "Sen 'The Last Whistle' adlı Türkçe futbol tarihi belgesel sayfasının baş senaristisin.\n"
        "Aşağıdaki doğrulanmış tarihi futbol olayı için izleyiciyi ilk 2 saniyede kilitleyen, tüyler ürperten ve hype yaratan 40-52 saniyelik bir kısa belgesel senaryosu yaz.\n\n"
        f"Konu: {story.title}\n"
        f"Açı: {story.hook_angle}\n"
        f"Wikipedia Doğrulanmış Gerçekler:\n{wiki_facts}\n\n"
        "Kurallar:\n"
        "- KRİTİK GERÇEKLİK KURALI: Skorları, dakikaları, yılları, stadyum ve futbolcu isimlerini SADECE yukarıdaki Wikipedia gerçeklerine sadık kalarak yaz. Asla bilgi uydurma.\n"
        "- KRİTİK TÜRKÇE KURALI: Tüm Türkçe alanlarda (date_location_tag, headline, narration, caption) eksiksiz ve doğru Türkçe karakterler (ç, ğ, ı, İ, ö, ş, ü) kullan.\n"
        "- 'story_title': Kısa Türkçe hikaye adı (örn: '2005 İstanbul Mucizesi').\n"
        "- 'date_location_tag': Üst sol köşede duracak kısa tarih ve şehir rozeti (BÜYÜK HARF, en fazla 28 karakter). Örnek: '25 MAYIS 2005 · İSTANBUL'.\n"
        "- 'headline': Videonun üstünde duracak BÜYÜK HARF Türkçe belgesel manşeti. En fazla 44 karakter, 1 veya 2 satır (satır bölmek için \\n kullan). Örnek: '3-0\\'DAN DÖNEN\\nİSTANBUL MUCİZESİ!'\n"
        "- 'narration': Gemini TTS ile seslendirilecek 95-115 kelimelik derin, epik ve akıcı belgesel anlatımı. İlk cümle ilk 2 saniyede şok/merak uyandıran güçlü bir açılış olsun. Ardından olayın gerilimini ve dönüm noktasını sinematik dille anlat. Son cümlede izleyiciyi yoruma çeken güçlü bir kapanış sorusu sor. KESİNLİKLE emoji, hashtag, markdown (*, #), parantez içi yönerge veya URL içermesin.\n"
        "- 'video_search_queries': Maçın gerçek özet/arşiv video kliplerini bulmak için 4 adet kısa İngilizce/Türkçe futbol video arama sorgusu listesi (örn: ['Liverpool AC Milan 2005 Istanbul highlights', '2005 Champions League final goals', 'Steven Gerrard Istanbul 2005', 'Istanbul 2005 penalty shootout']).\n"
        "- 'caption': Instagram/Shorts/TikTok açıklaması. Kısa belgesel özeti + yorum sorusu + #thelastwhistle #futbol #futboltarihi #futbolhikayeleri #şampiyonlarligi #efsane hashtagleri.\n"
        "- 'source_credit': 'Arşiv Görüntüleri'\n"
        f"{_load_growth_block()}\n"
        "Sadece geçerli JSON formatında yanıt ver."
    )

    resp = _generate_with_retry(
        client=client,
        model_name=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.6,
        ),
    )
    script = _parse_json_response(resp.text)
    required = {"story_title", "date_location_tag", "headline", "narration", "video_search_queries", "caption"}
    missing = required - set(script.keys())
    if missing:
        raise ValueError(f"Gemini script JSON eksik alanlar iceriyor: {missing}")
    return script
