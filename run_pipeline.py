from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from google import genai

from src.config import get_gemini_api_key, load_config
from src.db import init_db, record_story
from src.media_fetcher import build_documentary_scenes
from src.script_writer import generate_documentary_script
from src.story_selector import fetch_wiki_facts, pick_next_story
from src.subtitle_aligner import align_subtitles
from src.tts_gemini import synthesize_tts
from src.video_renderer import build_overlay_png, render_cover_jpg, render_reel_mp4


def _slugify(text: str) -> str:
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    cleaned = text.translate(tr_map).lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return cleaned[:48] or "football-story"


def _pick_music(music_dir: Path) -> Path | None:
    if not music_dir.exists() or not list(music_dir.glob("*.wav")):
        gen_script = music_dir.parent.parent / "scripts" / "generate_music.py"
        if gen_script.exists():
            print("[pipeline] Belgesel arka plan muzigi uretiliyor...")
            subprocess.run([sys.executable, str(gen_script)], check=True)
    if not music_dir.exists():
        return None
    tracks = sorted(music_dir.glob("*.wav"))
    return tracks[0] if tracks else None


def produce_one(
    cfg: dict,
    client: genai.Client,
    story_id: str | None = None,
    voice_override: str | None = None,
) -> Path:
    db_path: Path = cfg["db_path_abs"]
    init_db(db_path)

    story = pick_next_story(client, cfg["gemini"]["text_model"], db_path, story_id=story_id)
    print(f"[pipeline] Secilen hikaye: {story.title} ({story.region})")
    wiki_facts = fetch_wiki_facts(story.wiki_title)

    script = generate_documentary_script(client, cfg["gemini"]["text_model"], story, wiki_facts)

    date_str = datetime.now().strftime("%Y-%m-%d")
    slug = _slugify(script.get("story_title") or story.story_id)
    reel_dir: Path = cfg["output_dir_abs"] / date_str / slug
    suffix = 1
    while reel_dir.exists():
        suffix += 1
        reel_dir = cfg["output_dir_abs"] / date_str / f"{slug}-{suffix}"
    reel_dir.mkdir(parents=True, exist_ok=True)

    (reel_dir / "script.json").write_text(
        json.dumps(
            {
                "story": {"id": story.story_id, "title": story.title, "wiki_title": story.wiki_title, "region": story.region},
                "script": script,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (reel_dir / "caption.txt").write_text(script["caption"], encoding="utf-8")

    audio_wav = reel_dir / "audio.wav"
    voice_name = voice_override or cfg["gemini"]["tts_voice"]
    audio_dur = synthesize_tts(
        client=client,
        model_name=cfg["gemini"]["tts_model"],
        voice_name=voice_name,
        style_prompt=cfg["gemini"]["tts_style_prompt"],
        narration=script["narration"],
        out_wav=audio_wav,
    )

    video_queries = script.get("video_search_queries") or [story.wiki_title, story.title]
    clips, hero_img = build_documentary_scenes(
        video_queries=video_queries,
        clips_dir=reel_dir / "clips",
        audio_duration=audio_dur,
        scene_count=int(cfg["video"].get("scene_count", 6)),
        frame_w=int(cfg["video"]["frame_width"]),
        frame_h=int(cfg["video"]["frame_height"]),
        fps=int(cfg["video"]["fps"]),
    )

    out_srt = reel_dir / "subtitles.srt"
    out_ass = reel_dir / "subtitles.ass"
    align_subtitles(
        audio_wav=audio_wav,
        narration=script["narration"],
        audio_duration=audio_dur,
        out_srt=out_srt,
        out_ass=out_ass,
        model_size=cfg["whisper"]["model_size"],
        compute_type=cfg["whisper"]["compute_type"],
        language=cfg["whisper"]["language"],
        ass_font_name=cfg["video"]["ass_font_name"],
    )

    overlay_png = build_overlay_png(
        out_png=reel_dir / "overlay.png",
        cfg=cfg,
        date_location_tag=script.get("date_location_tag", ""),
        headline=script["headline"],
        source_credit=script.get("source_credit") or "Arşiv Görüntüleri",
    )

    music_wav = _pick_music(cfg["music_dir_abs"])
    out_mp4 = render_reel_mp4(
        reel_dir=reel_dir,
        clips=clips,
        audio_wav=audio_wav,
        overlay_png=overlay_png,
        ass_path=out_ass,
        music_wav=music_wav,
        audio_duration=audio_dur,
        cfg=cfg,
    )
    render_cover_jpg(hero_img=hero_img, overlay_png=overlay_png, out_cover=reel_dir / "cover.jpg", cfg=cfg)

    record_story(
        db_path=db_path,
        story_id=story.story_id,
        title=story.title,
        wiki_title=story.wiki_title,
        region=story.region,
        slug=reel_dir.name,
        output_dir=reel_dir,
    )

    print(f"[pipeline] TAMAMLANDI -> {out_mp4}")
    return reel_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="The Last Whistle Football Documentary Reels Pipeline")
    parser.add_argument("--count", type=int, default=1, help="Uretilecek Reels adedi")
    parser.add_argument("--story-id", type=str, default=None, help="Belirli bir hikaye ID")
    parser.add_argument("--voice", type=str, default=None, help="Gemini TTS ses adi")
    parser.add_argument("--output-meta", type=str, default=None, help="Metadata JSON yolu")
    args = parser.parse_args()

    cfg = load_config()
    client = genai.Client(api_key=get_gemini_api_key(required=True), http_options={"api_version": "v1beta"})

    last_dir: Path | None = None
    for idx in range(args.count):
        print(f"\n=== The Last Whistle Belgesel {idx + 1}/{args.count} ===")
        last_dir = produce_one(
            cfg=cfg,
            client=client,
            story_id=args.story_id if idx == 0 else None,
            voice_override=args.voice,
        )

    if args.output_meta and last_dir is not None:
        script_data = json.loads((last_dir / "script.json").read_text(encoding="utf-8"))
        meta = {
            "reel_dir": str(last_dir),
            "reel_mp4": str(last_dir / "reel.mp4"),
            "cover_jpg": str(last_dir / "cover.jpg"),
            "caption_txt": str(last_dir / "caption.txt"),
            "headline": script_data["script"]["headline"],
            "story_id": script_data["story"]["id"],
        }
        Path(args.output_meta).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
