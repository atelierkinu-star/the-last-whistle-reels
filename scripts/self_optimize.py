from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import yt_dlp
from dotenv import load_dotenv
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "data" / "growth_rules.json"
BRAND_NAME = "The Last Whistle (Türkçe tarihi futbol belgeselleri)"
YT_CHANNEL_URL = "https://www.youtube.com/channel/UCPnFmZlsFrvnGsBn8U56FHQ"
TIKTOK_HANDLE = "tlwhistle"


def _collect_ig(ig_tok: str, ig_uid: str) -> list[dict[str, Any]]:
    if not (ig_tok and ig_uid):
        return []
    try:
        rm = requests.get(
            f"https://graph.facebook.com/v22.0/{ig_uid}/media",
            params={"fields": "id,caption,timestamp,like_count,comments_count", "limit": 20, "access_token": ig_tok},
            timeout=15,
        )
        if not rm.ok:
            return []
        rows = []
        for item in rm.json().get("data") or []:
            mid = item["id"]
            views, reach, saved, shares = 0, 0, 0, 0
            try:
                ri = requests.get(
                    f"https://graph.facebook.com/v22.0/{mid}/insights",
                    params={"metric": "views,reach,saved,shares", "access_token": ig_tok},
                    timeout=10,
                )
                if ri.ok:
                    vals = {m["name"]: (m.get("values") or [{}])[0].get("value", 0) for m in ri.json().get("data") or []}
                    views = int(vals.get("views") or 0)
                    reach = int(vals.get("reach") or 0)
                    saved = int(vals.get("saved") or 0)
                    shares = int(vals.get("shares") or 0)
            except Exception:
                pass
            title = next((ln.strip() for ln in (item.get("caption") or "").splitlines() if ln.strip()), "Instagram Reels")[:90]
            rows.append({
                "platform": "instagram",
                "title": title,
                "views": views,
                "reach": reach,
                "likes": int(item.get("like_count") or 0),
                "comments": int(item.get("comments_count") or 0),
                "saved": saved,
                "shares": shares,
            })
        return rows
    except Exception as exc:
        print(f"[self_optimize] IG uyarisi: {exc}")
        return []


def _collect_yt(channel_url: str) -> list[dict[str, Any]]:
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": True}) as ydl:
            ch = ydl.extract_info(f"{channel_url.rstrip('/')}/shorts", download=False)
        return [
            {
                "platform": "youtube",
                "title": (e.get("title") or "YouTube Short")[:90],
                "views": int(e.get("view_count") or 0),
            }
            for e in ((ch or {}).get("entries") or [])[:20]
        ]
    except Exception as exc:
        print(f"[self_optimize] YT uyarisi: {exc}")
        return []


def _collect_tiktok(handle: str) -> list[dict[str, Any]]:
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": True}) as ydl:
            tt = ydl.extract_info(f"https://www.tiktok.com/@{handle}", download=False)
        return [
            {
                "platform": "tiktok",
                "title": (e.get("title") or "TikTok Video")[:90],
                "views": int(e.get("view_count") or 0),
                "likes": int(e.get("like_count") or 0),
                "comments": int(e.get("comment_count") or 0),
            }
            for e in ((tt or {}).get("entries") or [])[:20]
        ]
    except Exception as exc:
        print(f"[self_optimize] TikTok uyarisi: {exc}")
        return []


def main() -> None:
    load_dotenv(ROOT / ".env", override=False)
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY bulunamadi.")

    ig_rows = _collect_ig((os.getenv("IG_ACCESS_TOKEN") or "").strip(), (os.getenv("IG_USER_ID") or "").strip())
    yt_rows = _collect_yt(YT_CHANNEL_URL)
    tt_rows = _collect_tiktok(TIKTOK_HANDLE)
    all_rows = ig_rows + yt_rows + tt_rows
    if not all_rows:
        print("[self_optimize] Hicbir platformdan veri alinamadi, mevcut kurallar korunuyor.")
        return

    prev_rules = {}
    if RULES_PATH.exists():
        try:
            prev_rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev_rules = {}

    summary = {
        "brand": BRAND_NAME,
        "counts": {"instagram": len(ig_rows), "youtube": len(yt_rows), "tiktok": len(tt_rows)},
        "total_views": sum(r.get("views", 0) for r in all_rows),
        "top_videos": sorted(all_rows, key=lambda x: x.get("views", 0), reverse=True)[:10],
        "weak_videos": sorted(all_rows, key=lambda x: x.get("views", 0))[:5],
        "previous_rules": prev_rules,
    }

    prompt = (
        "Sen dikey video büyüme stratejistisin. Aşağıdaki canlı izlenme ve etkileşim verilerini incele "
        "ve bir sonraki gün üretilecek futbol belgeseli videolarının izlenme, kaydetme ve yorum oranını artırmak için "
        "senaryo kurallarını kendi kendine güncelle.\n\n"
        f"VERİLER:\n{json.dumps(summary, ensure_ascii=False, indent=2)}\n\n"
        "ÖNEMLİ: Tarihsel gerçeklik kurallarını veya Türkçe karakter kuralını ASLA gevşetme. "
        "Sadece hikaye açısı, ilk 2 saniye kancası (hook), başlık vurgusu ve yorum çağrısı (CTA) stratejisini optimize et.\n"
        "Sadece geçerli JSON döndür:\n"
        "{\n"
        '  "score_out_of_100": <0-100 tam sayı>,\n'
        '  "prompt_tuning_rule": "<script_writer promptuna eklenecek 1 net kural>",\n'
        '  "winning_patterns": ["<kalıp 1>", "<kalıp 2>", "<kalıp 3>"],\n'
        '  "weak_points": ["<zayıf nokta 1>", "<zayıf nokta 2>"],\n'
        '  "top_improvements": ["<[Yüksek/Orta] somut iyileştirme 1>", "<iyileştirme 2>", "<iyileştirme 3>"],\n'
        '  "next_video_ideas": [{"title": "<konu>", "hook": "<açılış cümlesi>", "reason": "<neden>"}]\n'
        "}"
    )

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 45000})
    for m in ("gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash"):
        try:
            resp = client.models.generate_content(
                model=m,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.4),
            )
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip())
            out = json.loads(cleaned)
            out["updated_at"] = datetime.now(timezone.utc).isoformat()
            RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
            RULES_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[self_optimize] Kurallar guncellendi ({m}, skor={out.get('score_out_of_100')}/100)")
            return
        except Exception as exc:
            print(f"[self_optimize] {m} hata: {str(exc)[:120]}")
            time.sleep(3)

    raise RuntimeError("Tum Gemini modelleri basarisiz oldu.")


if __name__ == "__main__":
    main()
