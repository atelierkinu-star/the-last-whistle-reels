from __future__ import annotations

import re
import subprocess
from pathlib import Path

import requests

from src.tts_gemini import probe_duration

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FALLBACK_VIDEO_QUERIES = [
    "UEFA Champions League iconic goals highlights",
    "FIFA World Cup classic match highlights",
]


def _video_filter(frame_w: int, frame_h: int, fps: int, clip_dur: float) -> str:
    fade_out_start = max(0.3, clip_dur - 0.30)
    return (
        f"scale={frame_w}:{frame_h}:force_original_aspect_ratio=increase,"
        f"crop={frame_w}:{frame_h},setsar=1,fps={fps},"
        f"eq=contrast=1.08:saturation=0.92:brightness=-0.02,"
        f"fade=t=in:st=0:d=0.30,fade=t=out:st={fade_out_start:.2f}:d=0.30,"
        f"format=yuv420p"
    )


def _cleanup_partial(paths: list[Path]) -> None:
    for p in paths:
        p.unlink(missing_ok=True)


def _is_valid_clip(clip_path: Path, clip_dur: float) -> bool:
    if not clip_path.exists() or clip_path.stat().st_size <= 80_000:
        return False
    try:
        return probe_duration(clip_path) >= clip_dur * 0.7
    except Exception:
        return False


def _pick_best_hls_variant(m3u8_text: str) -> tuple[str | None, bool]:
    """Parse master m3u8 and return (highest-bandwidth variant URL, is_landscape)."""
    lines = [ln.strip() for ln in m3u8_text.splitlines() if ln.strip()]
    best_bw = -1
    best_url: str | None = None
    best_landscape = True
    for idx, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF") and idx + 1 < len(lines):
            next_line = lines[idx + 1]
            if not next_line.startswith("http"):
                continue
            m = re.search(r"BANDWIDTH=(\d+)", line)
            bw = int(m.group(1)) if m else 0
            rm = re.search(r"RESOLUTION=(\d+)x(\d+)", line)
            is_land = (int(rm.group(1)) >= int(rm.group(2)) and int(rm.group(2)) >= 360) if rm else True
            if bw > best_bw:
                best_bw = bw
                best_url = next_line
                best_landscape = is_land
    if best_url:
        return best_url, best_landscape
    for ln in lines:
        if ln.startswith("http"):
            return ln, True
    return None, True


def _fetch_dailymotion_clips(
    video_queries: list[str],
    clips_dir: Path,
    clip_dur: float,
    scene_count: int,
    frame_w: int,
    frame_h: int,
    fps: int,
) -> list[Path]:
    """Tier 1: Search Dailymotion API and slice short HD/SD match clips via resolved HLS variant."""
    sess = requests.Session()
    sess.headers.update({"User-Agent": CHROME_UA})

    candidates_by_id: dict[str, dict] = {}
    for q in video_queries:
        try:
            r = sess.get(
                "https://api.dailymotion.com/videos",
                params={
                    "search": q,
                    "fields": "id,title,duration,views_total,private",
                    "sort": "relevance",
                    "limit": 8,
                },
                timeout=12,
            )
            if not r.ok:
                continue
            for v in (r.json().get("list") or []):
                vid_id = v.get("id")
                dur = v.get("duration") or 0
                if not vid_id or v.get("private") or dur < 60 or dur > 1200:
                    continue
                if vid_id not in candidates_by_id:
                    candidates_by_id[vid_id] = v
        except Exception as exc:
            print(f"[media_fetcher] Dailymotion arama uyarisi ({q}): {exc}")

    generic_tokens = {
        "uefa", "fifa", "champions", "league", "world", "cup", "final",
        "highlights", "highlight", "goals", "goal", "match", "euro",
        "football", "soccer", "iconic", "classic", "full",
    }
    query_tokens = {
        tok
        for q in video_queries
        for tok in re.findall(r"[a-z0-9]{3,}", q.lower())
    }
    specific_tokens = query_tokens - generic_tokens
    noise_words = ("women", "womens", "futsal", "fifa", "efootball", "pes ", "fc 24", "fc 25", "roblox", "gameplay")
    query_blob = " ".join(video_queries).lower()

    def _score_candidate(v: dict) -> tuple[int, int, int, int]:
        title_l = (v.get("title") or "").lower()
        title_tokens = set(re.findall(r"[a-z0-9]{3,}", title_l))
        spec_hits = len(specific_tokens & title_tokens)
        gen_hits = len((query_tokens & generic_tokens) & title_tokens)
        score = spec_hits * 3 + gen_hits
        has_noise = any(nw in title_l and nw not in query_blob for nw in noise_words)
        dur_pref = 0 if 180 <= (v.get("duration") or 0) <= 700 else 1
        return (1 if has_noise else 0, -score, dur_pref, -(v.get("views_total") or 0))

    candidates = sorted(candidates_by_id.values(), key=_score_candidate)

    vf = _video_filter(frame_w, frame_h, fps, clip_dur)
    for v in candidates[:8]:
        vid_id = v["id"]
        dur = float(v["duration"])
        try:
            meta_r = sess.get(f"https://www.dailymotion.com/player/metadata/video/{vid_id}", timeout=12)
            if not meta_r.ok:
                continue
            meta = meta_r.json()
            if "error" in meta:
                continue
            auto_list = (meta.get("qualities") or {}).get("auto") or []
            if not auto_list or not auto_list[0].get("url"):
                continue
            master_url = auto_list[0]["url"]
            m3_r = sess.get(master_url, timeout=12)
            if not m3_r.ok:
                continue
            variant_url, is_landscape = _pick_best_hls_variant(m3_r.text)
            if not variant_url or not is_landscape:
                continue

            start_w = dur * 0.10
            end_w = dur * 0.82
            usable = max(end_w - start_w, 1.0)
            clips: list[Path] = []
            ok = True

            for i in range(scene_count):
                offset = start_w + (usable * i / scene_count)
                if offset + clip_dur > dur:
                    offset = max(0.0, dur - clip_dur - 0.5)
                out_clip = clips_dir / f"scene_{i + 1:02d}.mp4"
                out_clip.unlink(missing_ok=True)
                proc = subprocess.run(
                    [
                        "ffmpeg", "-y",
                        "-user_agent", CHROME_UA,
                        "-ss", f"{offset:.2f}",
                        "-i", variant_url,
                        "-t", f"{clip_dur:.2f}",
                        "-vf", vf,
                        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        str(out_clip),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if proc.returncode != 0 or not _is_valid_clip(out_clip, clip_dur):
                    ok = False
                    break
                clips.append(out_clip)

            if ok and len(clips) == scene_count:
                print(f"[media_fetcher] Tier 1 (Dailymotion) video klipleri hazir: {vid_id} ({v.get('title', '')[:50]})")
                return clips
            _cleanup_partial(clips)
        except Exception as exc:
            print(f"[media_fetcher] Dailymotion klip uyarisi ({vid_id}): {exc}")
            continue
    return []


def _fetch_youtube_clips(
    video_queries: list[str],
    clips_dir: Path,
    clip_dur: float,
    scene_count: int,
    frame_w: int,
    frame_h: int,
    fps: int,
) -> list[Path]:
    """Tier 2: Search and slice football match highlights via yt-dlp."""
    try:
        import yt_dlp
    except ImportError:
        return []

    ydl_info = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
    raw_mp4 = clips_dir / "yt_raw.mp4"
    ydl_dl = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": "bestvideo[height<=1080][ext=mp4]/best[height<=1080][ext=mp4]/best[height<=1080]",
        "outtmpl": str(raw_mp4),
    }

    cand_urls: list[str] = []
    for q in video_queries:
        try:
            with yt_dlp.YoutubeDL(ydl_info) as ydl:
                res = ydl.extract_info(f"ytsearch4:{q}", download=False)
                for entry in (res or {}).get("entries") or []:
                    dur = entry.get("duration") or 0
                    u = entry.get("webpage_url") or entry.get("url")
                    if u and 45 <= dur <= 900 and u not in cand_urls:
                        cand_urls.append(u)
        except Exception as exc:
            print(f"[media_fetcher] YouTube arama uyarisi ({q}): {exc}")

    vf = _video_filter(frame_w, frame_h, fps, clip_dur)
    for vid_url in cand_urls[:5]:
        try:
            raw_mp4.unlink(missing_ok=True)
            with yt_dlp.YoutubeDL(ydl_dl) as ydl:
                ydl.download([vid_url])
            if not raw_mp4.exists() or raw_mp4.stat().st_size < 100_000:
                continue
            dur = probe_duration(raw_mp4)
            start_w = dur * 0.10
            end_w = dur * 0.82
            usable = max(end_w - start_w, 1.0)
            clips: list[Path] = []
            ok = True

            for i in range(scene_count):
                offset = start_w + (usable * i / scene_count)
                if offset + clip_dur > dur:
                    offset = max(0.0, dur - clip_dur - 0.5)
                out_clip = clips_dir / f"scene_{i + 1:02d}.mp4"
                out_clip.unlink(missing_ok=True)
                proc = subprocess.run(
                    [
                        "ffmpeg", "-y",
                        "-ss", f"{offset:.2f}",
                        "-i", str(raw_mp4),
                        "-t", f"{clip_dur:.2f}",
                        "-vf", vf,
                        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        str(out_clip),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if proc.returncode != 0 or not _is_valid_clip(out_clip, clip_dur):
                    ok = False
                    break
                clips.append(out_clip)

            raw_mp4.unlink(missing_ok=True)
            if ok and len(clips) == scene_count:
                print(f"[media_fetcher] Tier 2 (YouTube) video klipleri hazir: {vid_url}")
                return clips
            _cleanup_partial(clips)
        except Exception as exc:
            print(f"[media_fetcher] YouTube indirme uyarisi ({vid_url}): {exc}")
            raw_mp4.unlink(missing_ok=True)
    return []


def _fetch_mixkit_clips(
    clips_dir: Path,
    clip_dur: float,
    scene_count: int,
    frame_w: int,
    frame_h: int,
    fps: int,
) -> list[Path]:
    """Tier 3: Guaranteed HD football/soccer stock video clips from Mixkit (never static photos)."""
    sess = requests.Session()
    sess.headers.update({"User-Agent": CHROME_UA})
    urls_1080: list[str] = []
    urls_720: list[str] = []

    for page_url in ("https://mixkit.co/free-stock-video/football/", "https://mixkit.co/free-stock-video/soccer/"):
        try:
            r = sess.get(page_url, timeout=15)
            if not r.ok:
                continue
            found = re.findall(r'https://assets\.mixkit\.co/videos/[^"\']+\.mp4', r.text)
            for u in found:
                if u.endswith("-1080.mp4") and u not in urls_1080:
                    urls_1080.append(u)
                elif u.endswith("-720.mp4") and u not in urls_720:
                    urls_720.append(u)
        except Exception as exc:
            print(f"[media_fetcher] Mixkit tarama uyarisi ({page_url}): {exc}")

    pool = urls_1080 + [u for u in urls_720 if u.replace("-720.mp4", "-1080.mp4") not in urls_1080]
    if not pool:
        return []

    vf = _video_filter(frame_w, frame_h, fps, clip_dur)
    clips: list[Path] = []
    for idx, mp4_url in enumerate(pool):
        if len(clips) >= scene_count:
            break
        raw_path = clips_dir / f"mixkit_raw_{idx:02d}.mp4"
        out_clip = clips_dir / f"scene_{len(clips) + 1:02d}.mp4"
        try:
            resp = sess.get(mp4_url, timeout=30)
            resp.raise_for_status()
            raw_path.write_bytes(resp.content)
            proc = subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-stream_loop", "-1",
                    "-i", str(raw_path),
                    "-t", f"{clip_dur:.2f}",
                    "-vf", vf,
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    str(out_clip),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            raw_path.unlink(missing_ok=True)
            if proc.returncode == 0 and _is_valid_clip(out_clip, clip_dur):
                clips.append(out_clip)
            else:
                out_clip.unlink(missing_ok=True)
        except Exception:
            raw_path.unlink(missing_ok=True)
            out_clip.unlink(missing_ok=True)

    if clips:
        print(f"[media_fetcher] Tier 3 (Mixkit HD) {len(clips)} futbol video klibi hazir.")
    return clips


def build_documentary_scenes(
    video_queries: list[str],
    clips_dir: Path,
    audio_duration: float,
    scene_count: int = 6,
    frame_w: int = 1080,
    frame_h: int = 1920,
    fps: int = 30,
) -> tuple[list[Path], Path]:
    """Fetch real short football videos (Dailymotion -> YouTube -> Mixkit) and render 9:16 scenes."""
    clips_dir.mkdir(parents=True, exist_ok=True)
    queries = [q.strip() for q in (video_queries or []) if q and q.strip()]
    if not queries:
        queries = list(FALLBACK_VIDEO_QUERIES)

    total_dur = audio_duration + 0.6
    clip_dur = max(total_dur / scene_count, 3.5)

    clips = _fetch_dailymotion_clips(queries, clips_dir, clip_dur, scene_count, frame_w, frame_h, fps)
    if not clips:
        clips = _fetch_youtube_clips(queries, clips_dir, clip_dur, scene_count, frame_w, frame_h, fps)
    if not clips:
        clips = _fetch_dailymotion_clips(FALLBACK_VIDEO_QUERIES, clips_dir, clip_dur, scene_count, frame_w, frame_h, fps)
    if not clips:
        clips = _fetch_mixkit_clips(clips_dir, clip_dur, scene_count, frame_w, frame_h, fps)

    if not clips:
        raise RuntimeError("Hicbir video kaynagindan (Dailymotion/YouTube/Mixkit) uygun futbol videosu alinamadi.")

    hero_img = clips_dir / "hero.jpg"
    hero_clip = clips[min(1, len(clips) - 1)]
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-ss", "2.0",
            "-i", str(hero_clip),
            "-frames:v", "1",
            "-q:v", "2",
            str(hero_img),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return clips, hero_img
