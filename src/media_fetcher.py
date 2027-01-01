from __future__ import annotations

import math
import subprocess
from pathlib import Path

import requests
from PIL import Image

WIKI_USER_AGENT = "TheLastWhistleBot/1.0 (https://github.com/atelierkinu-star)"
FALLBACK_SUBJECTS = [
    "Atatürk Olympic Stadium",
    "San Siro",
    "Camp Nou",
    "Wembley Stadium",
    "Maracanã Stadium",
    "Santiago Bernabéu Stadium",
]


def _fetch_wiki_image_urls(subjects: list[str]) -> list[str]:
    """Fetch real high-resolution historical/archival photo URLs from Wikipedia pageimages API."""
    headers = {"User-Agent": WIKI_USER_AGENT}
    all_titles = [s.strip() for s in subjects if s and s.strip()]
    for fb in FALLBACK_SUBJECTS:
        if fb not in all_titles:
            all_titles.append(fb)

    urls: list[str] = []
    # Query in batches of 8 titles
    for i in range(0, len(all_titles), 8):
        batch = "|".join(all_titles[i : i + 8])
        try:
            r = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "titles": batch,
                    "prop": "pageimages",
                    "piprop": "thumbnail|original",
                    "pithumbsize": 1400,
                    "redirects": 1,
                    "format": "json",
                },
                headers=headers,
                timeout=12,
            )
            if not r.ok:
                continue
            pages = (r.json().get("query") or {}).get("pages") or {}
            for page in pages.values():
                thumb = (page.get("thumbnail") or {}).get("source")
                orig = (page.get("original") or {}).get("source")
                candidate = thumb or orig
                if not candidate:
                    continue
                lower = candidate.lower().split("?")[0]
                if lower.endswith((".svg", ".gif")):
                    continue
                if candidate not in urls:
                    urls.append(candidate)
        except Exception as exc:
            print(f"[media_fetcher] Wikipedia gorsel uyarisi: {exc}")
    return urls


def _download_archival_photos(urls: list[str], clips_dir: Path, max_photos: int = 6) -> list[Path]:
    clips_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": WIKI_USER_AGENT}
    saved: list[Path] = []
    for idx, u in enumerate(urls):
        try:
            resp = requests.get(u, headers=headers, timeout=15)
            resp.raise_for_status()
            tmp = clips_dir / f"raw_{idx:02d}"
            tmp.write_bytes(resp.content)
            with Image.open(tmp) as im:
                if im.width < 450 or im.height < 350:
                    tmp.unlink(missing_ok=True)
                    continue
                out_jpg = clips_dir / (f"hero.jpg" if not saved else f"scene_{len(saved):02d}.jpg")
                im.convert("RGB").save(out_jpg, "JPEG", quality=93)
            tmp.unlink(missing_ok=True)
            saved.append(out_jpg)
            if len(saved) >= max_photos:
                break
        except Exception:
            continue
    return saved


def build_documentary_scenes(
    wiki_subjects: list[str],
    clips_dir: Path,
    audio_duration: float,
    scene_count: int = 6,
    frame_w: int = 1080,
    frame_h: int = 1920,
    fps: int = 30,
) -> tuple[list[Path], Path]:
    """Download real historical football photos and render smooth Ken Burns documentary scenes."""
    urls = _fetch_wiki_image_urls(wiki_subjects)
    photos = _download_archival_photos(urls, clips_dir, max_photos=scene_count)
    if not photos:
        raise RuntimeError("Wikipedia arsivinden uygun futbol fotografi alinamadi.")

    hero_img = photos[0]
    total_dur = audio_duration + 0.5
    clip_dur = max(total_dur / scene_count, 3.5)
    frames = max(int(math.ceil(clip_dur * fps)), fps * 4)

    clips: list[Path] = []
    for i in range(scene_count):
        img = photos[i % len(photos)]
        out_clip = clips_dir / f"scene_{i + 1:02d}.mp4"
        fade_out_start = max(0.3, clip_dur - 0.35)

        # Alternate gentle zoom-in, zoom-out, and subtle pan for documentary feel
        if i % 3 == 0:
            z_expr = "min(zoom+0.0010,1.14)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif i % 3 == 1:
            z_expr = "if(lte(zoom,1.0),1.14,max(1.0,zoom-0.0010))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/3-(ih/zoom/3)"
        else:
            z_expr = "1.10"
            x_expr = f"(iw-iw/zoom)*on/{frames}"
            y_expr = "ih/3-(ih/zoom/3)"

        vf = (
            f"scale=1500:2666:force_original_aspect_ratio=increase,"
            f"crop=1500:2666:(iw-1500)/2:(ih-2666)/4,"
            f"zoompan=z='{z_expr}':d={frames}:x='{x_expr}':y='{y_expr}':s={frame_w}x{frame_h}:fps={fps},"
            f"eq=contrast=1.09:saturation=0.88:brightness=-0.03,"
            f"fade=t=in:st=0:d=0.35,fade=t=out:st={fade_out_start:.2f}:d=0.35,"
            f"format=yuv420p"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(img),
                "-t", f"{clip_dur:.2f}",
                "-vf", vf,
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                str(out_clip),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        clips.append(out_clip)
    return clips, hero_img
