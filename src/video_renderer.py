from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont


def _hex_to_rgba(hex_str: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_str.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _tr_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _resolve_font(configured_path: str, linux_fallback: str) -> str:
    p = Path(configured_path)
    if p.exists():
        return str(p)
    fb = Path(linux_fallback)
    if fb.exists():
        return str(fb)
    raise FileNotFoundError(f"Font bulunamadi: {configured_path} veya {linux_fallback}")


def _wrap_headline(text: str, font: ImageFont.FreeTypeFont, draw: ImageDraw.ImageDraw, max_w: int) -> list[str]:
    if "\n" in text:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return lines[:2]
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:2]


def build_overlay_png(
    out_png: Path,
    cfg: dict[str, Any],
    date_location_tag: str = "",
    headline: str = "",
    source_credit: str = "",
) -> Path:
    """Create 1080x1920 transparent documentary overlay with gold accents and @thelastwhistle watermark."""
    w = int(cfg["video"]["width"])
    h = int(cfg["video"]["height"])
    fw = int(cfg["video"]["frame_width"])
    fh = int(cfg["video"]["frame_height"])
    fy = int(cfg["video"]["frame_y"])
    fx = (w - fw) // 2

    colors = cfg["colors"]
    obsidian = _hex_to_rgba(colors["bg_obsidian"], 0)
    gold = _hex_to_rgba(colors["gold"], 255)
    white = _hex_to_rgba(colors["white"], 255)
    muted = _hex_to_rgba(colors["muted_gray"], 220)

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # Top & bottom documentary gradient vignette
    for y in range(0, 480):
        alpha = int(200 * (1.0 - y / 480.0) ** 1.3)
        draw.line([(0, y), (w, y)], fill=(obsidian[0], obsidian[1], obsidian[2], alpha))
    for y in range(h - 620, h):
        prog = (y - (h - 620)) / 620.0
        alpha = int(195 * (prog ** 1.4))
        draw.line([(0, y), (w, y)], fill=(obsidian[0], obsidian[1], obsidian[2], alpha))

    font_bold_path = _resolve_font(cfg["video"]["font_bold"], "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    font_reg_path = _resolve_font(cfg["video"]["font_regular"], "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font_tag = ImageFont.truetype(font_bold_path, 22)
    font_head = ImageFont.truetype(font_bold_path, 52)
    font_credit = ImageFont.truetype(font_reg_path, 21)
    font_handle = ImageFont.truetype(font_bold_path, 21)

    by = 185

    # Subtle documentary date/location badge (top-left)
    if date_location_tag:
        tag_txt = _tr_upper(date_location_tag.strip())
        tb = draw.textbbox((0, 0), tag_txt, font=font_tag)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        draw.rounded_rectangle(
            [fx, by, fx + tw + 30, by + th + 18],
            radius=8,
            fill=(6, 11, 10, 190),
            outline=(gold[0], gold[1], gold[2], 220),
            width=2,
        )
        draw.text((fx + 15, by + 7), tag_txt, font=font_tag, fill=gold)

    # Subtle minimalist whistle watermark + @thelastwhistle (top-right)
    wm_path: Path = cfg["watermark_path_abs"]
    wm_size = int(cfg["brand"].get("watermark_size", 44))
    wm_opacity = float(cfg["brand"].get("watermark_opacity", 0.45))
    handle_txt = cfg["brand"].get("handle", "@thelastwhistle")
    hb = draw.textbbox((0, 0), handle_txt, font=font_handle)
    hw = hb[2] - hb[0]

    right_edge = fx + fw
    handle_x = right_edge - hw
    handle_y = by + 9
    draw.text((handle_x, handle_y), handle_txt, font=font_handle, fill=(248, 250, 252, int(255 * wm_opacity)))

    if wm_path.exists():
        with Image.open(wm_path).convert("RGBA") as wm_img:
            wm_resized = wm_img.resize((wm_size, wm_size), Image.Resampling.LANCZOS)
            r, g, b, a = wm_resized.split()
            a = a.point(lambda p: int(p * wm_opacity))
            wm_faded = Image.merge("RGBA", (r, g, b, a))
            wm_x = handle_x - wm_size - 10
            wm_y = by
            canvas.alpha_composite(wm_faded, (wm_x, wm_y))

    # Centered 2-line documentary headline
    lines = _wrap_headline(_tr_upper(headline), font_head, draw, max_w=fw)
    line_y = 258
    for ln in lines:
        lb = draw.textbbox((0, 0), ln, font=font_head)
        lw = lb[2] - lb[0]
        lx = (w - lw) // 2
        draw.text((lx + 3, line_y + 3), ln, font=font_head, fill=(0, 0, 0, 215))
        draw.text((lx, line_y), ln, font=font_head, fill=white)
        line_y += 66

    # Gold documentary divider bar
    bar_w = 180
    bar_x = (w - bar_w) // 2
    bar_y = max(line_y + 8, 405)
    draw.rounded_rectangle([bar_x, bar_y, bar_x + bar_w, bar_y + 5], radius=3, fill=gold)

    # Crisp 3:2 documentary frame border
    draw.rounded_rectangle(
        [fx - 2, fy - 2, fx + fw + 2, fy + fh + 2],
        radius=8,
        outline=(gold[0], gold[1], gold[2], 200),
        width=3,
    )

    if source_credit:
        draw.text((fx + 4, fy + fh + 12), source_credit, font=font_credit, fill=muted)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, "PNG")
    return out_png


def render_cover_jpg(hero_img: Path | None, overlay_png: Path, out_cover: Path, cfg: dict[str, Any]) -> Path:
    w = int(cfg["video"]["width"])
    h = int(cfg["video"]["height"])
    fw = int(cfg["video"]["frame_width"])
    fh = int(cfg["video"]["frame_height"])
    fy = int(cfg["video"]["frame_y"])
    fx = (w - fw) // 2

    if hero_img and hero_img.exists():
        with Image.open(hero_img).convert("RGB") as src:
            src_ratio = src.width / src.height
            tgt_ratio = w / h
            if src_ratio > tgt_ratio:
                new_w = int(src.height * tgt_ratio)
                left = (src.width - new_w) // 2
                bg = src.crop((left, 0, left + new_w, src.height)).resize((w, h), Image.Resampling.LANCZOS)
            else:
                new_h = int(src.width / tgt_ratio)
                top = (src.height - new_h) // 2
                bg = src.crop((0, top, src.width, top + new_h)).resize((w, h), Image.Resampling.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=22))
            bg = ImageEnhance.Brightness(bg).enhance(0.50)
            bg = bg.convert("RGBA")

            c_ratio = fw / fh
            if src_ratio > c_ratio:
                cw = int(src.height * c_ratio)
                cl = (src.width - cw) // 2
                fg = src.crop((cl, 0, cl + cw, src.height)).resize((fw, fh), Image.Resampling.LANCZOS)
            else:
                ch = int(src.width / c_ratio)
                ct = (src.height - ch) // 2
                fg = src.crop((0, ct, src.width, ct + ch)).resize((fw, fh), Image.Resampling.LANCZOS)
            bg.paste(fg, (fx, fy))
    else:
        bg = Image.new("RGBA", (w, h), _hex_to_rgba(cfg["colors"]["bg_obsidian"], 255))

    with Image.open(overlay_png).convert("RGBA") as ov:
        bg.alpha_composite(ov, (0, 0))

    bg.convert("RGB").save(out_cover, "JPEG", quality=94)
    return out_cover


def render_reel_mp4(
    reel_dir: Path,
    clips: list[Path],
    audio_wav: Path,
    overlay_png: Path,
    ass_path: Path,
    music_wav: Path | None,
    audio_duration: float,
    cfg: dict[str, Any],
) -> Path:
    clips_dir = reel_dir / "clips"
    concat_txt = clips_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{c.resolve().as_posix()}'" for c in clips), encoding="utf-8")

    video_track = clips_dir / "video_track.mp4"
    total_vid_dur = audio_duration + 0.5
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-t", f"{total_vid_dur:.2f}", "-c", "copy", str(video_track),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    w = int(cfg["video"]["width"])
    h = int(cfg["video"]["height"])
    fw = int(cfg["video"]["frame_width"])
    fh = int(cfg["video"]["frame_height"])
    fy = int(cfg["video"]["frame_y"])
    fx = (w - fw) // 2
    music_db = int(cfg["video"].get("music_volume_db", -16))
    out_mp4 = reel_dir / "reel.mp4"

    v_filter = (
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
        f"boxblur=24:3,eq=brightness=-0.24:saturation=0.70[bg];"
        f"[bg][0:v]overlay={fx}:{fy}[mid];"
        f"[mid][2:v]overlay=0:0,ass={ass_path.name}[vout]"
    )

    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_track.relative_to(reel_dir)),
        "-i", str(audio_wav.relative_to(reel_dir)),
        "-i", str(overlay_png.relative_to(reel_dir)),
    ]

    fade_start = max(0.2, total_vid_dur - 0.7)
    if music_wav and music_wav.exists():
        cmd.extend(["-stream_loop", "-1", "-i", str(music_wav)])
        a_filter = (
            f"[1:a]asplit=2[voice][sc];"
            f"[3:a]volume={music_db}dB[mus];"
            f"[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=25:release=250[ducked];"
            f"[voice][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
            f"afade=t=out:st={fade_start:.2f}:d=0.7[aout]"
        )
    else:
        a_filter = f"[1:a]afade=t=out:st={fade_start:.2f}:d=0.7[aout]"

    cmd.extend(
        [
            "-filter_complex", f"{v_filter};{a_filter}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{total_vid_dur:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            out_mp4.name,
        ]
    )
    subprocess.run(cmd, cwd=str(reel_dir), capture_output=True, text=True, check=True)
    return out_mp4
