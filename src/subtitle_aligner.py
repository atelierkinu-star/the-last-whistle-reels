from __future__ import annotations

import difflib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


def _norm_token(w: str) -> str:
    return re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", w.lower())


def _fmt_srt_time(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_ass_time(sec: float) -> str:
    cs_total = max(0, int(round(sec * 100)))
    h, rem = divmod(cs_total, 360_000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _proportional_timings(words: list[str], total_dur: float, start_offset: float = 0.05) -> list[WordTiming]:
    usable = max(total_dur - start_offset - 0.1, 0.5)
    weights = [max(len(w), 2) for w in words]
    total_w = sum(weights) or 1
    timings: list[WordTiming] = []
    cur = start_offset
    for w, wt in zip(words, weights):
        dur = usable * (wt / total_w)
        timings.append(WordTiming(word=w, start=cur, end=cur + dur))
        cur += dur
    return timings


def align_subtitles(
    audio_wav: Path,
    narration: str,
    audio_duration: float,
    out_srt: Path,
    out_ass: Path,
    model_size: str = "small",
    compute_type: str = "int8",
    language: str = "tr",
    ass_font_name: str = "Segoe UI",
) -> list[WordTiming]:
    """Extract word timings via faster-whisper, align to exact narration words, write SRT & ASS."""
    script_words = narration.split()
    if not script_words:
        raise ValueError("Altyazi olusturmak icin senaryo metni bos.")

    whisper_words: list[WordTiming] = []
    try:
        pcm_proc = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", str(audio_wav),
                "-f", "s16le", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", "-",
            ],
            capture_output=True,
            check=True,
        )
        audio_np = np.frombuffer(pcm_proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        model = WhisperModel(model_size, device="cpu", compute_type=compute_type)
        segments, _ = model.transcribe(audio_np, language=language, word_timestamps=True, vad_filter=True)
        for seg in segments:
            for w in seg.words or []:
                txt = (w.word or "").strip()
                if txt:
                    whisper_words.append(WordTiming(word=txt, start=float(w.start), end=float(w.end)))
    except Exception as exc:
        print(f"[subtitle_aligner] Whisper uyarisi, orantili zamanlamaya geciliyor: {exc}")

    aligned: list[WordTiming] = []
    if len(whisper_words) >= max(3, len(script_words) // 3):
        s_norms = [_norm_token(w) for w in script_words]
        w_norms = [_norm_token(w.word) for w in whisper_words]
        sm = difflib.SequenceMatcher(None, s_norms, w_norms)
        mapped: list[WordTiming | None] = [None] * len(script_words)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    ww = whisper_words[j1 + k]
                    mapped[i1 + k] = WordTiming(word=script_words[i1 + k], start=ww.start, end=ww.end)

        i = 0
        while i < len(script_words):
            if mapped[i] is not None:
                aligned.append(mapped[i])  # type: ignore[arg-type]
                i += 1
                continue
            j = i
            while j < len(script_words) and mapped[j] is None:
                j += 1
            t_start = aligned[-1].end if aligned else 0.05
            t_end = mapped[j].start if j < len(script_words) and mapped[j] is not None else max(audio_duration - 0.1, t_start + 0.3)
            if t_end <= t_start:
                t_end = t_start + 0.25 * (j - i)
            span_timings = _proportional_timings(script_words[i:j], t_end - t_start, start_offset=0.0)
            for st in span_timings:
                aligned.append(WordTiming(word=st.word, start=t_start + st.start, end=t_start + st.end))
            i = j
    else:
        aligned = _proportional_timings(script_words, audio_duration)

    chunks: list[list[WordTiming]] = []
    cur_chunk: list[WordTiming] = []
    cur_chars = 0
    for wt in aligned:
        w_len = len(wt.word)
        if cur_chunk and (len(cur_chunk) >= 3 or cur_chars + 1 + w_len > 22):
            chunks.append(cur_chunk)
            cur_chunk = [wt]
            cur_chars = w_len
        else:
            cur_chunk.append(wt)
            cur_chars += (1 if cur_chars else 0) + w_len
    if cur_chunk:
        chunks.append(cur_chunk)

    srt_lines: list[str] = []
    for idx, ch in enumerate(chunks, 1):
        srt_lines.append(
            f"{idx}\n{_fmt_srt_time(ch[0].start)} --> {_fmt_srt_time(ch[-1].end)}\n"
            + " ".join(w.word for w in ch)
            + "\n"
        )
    out_srt.write_text("\n".join(srt_lines), encoding="utf-8")

    if not Path("C:/Windows/Fonts/segoeuib.ttf").exists() and ass_font_name == "Segoe UI":
        ass_font_name = "DejaVu Sans"

    # Championship Gold (#F5B700 -> BGR &H0000B7F5&) active-word highlight
    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{ass_font_name},64,&H00FFFFFF,&H0000B7F5,&H00060B0A,&H80000000,-1,0,0,0,100,100,0,0,1,5,3,2,60,60,340,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ass_events: list[str] = []
    for ch in chunks:
        for active_idx, active_w in enumerate(ch):
            ev_start = active_w.start
            ev_end = ch[active_idx + 1].start if active_idx + 1 < len(ch) else active_w.end
            if ev_end <= ev_start:
                ev_end = ev_start + 0.12
            parts: list[str] = []
            for idx_w, w in enumerate(ch):
                safe_w = w.word.replace("{", "(").replace("}", ")")
                if idx_w == active_idx:
                    parts.append(r"{\c&H0000B7F5&\fscx108\fscy108}" + safe_w + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    parts.append(safe_w)
            ass_events.append(
                f"Dialogue: 0,{_fmt_ass_time(ev_start)},{_fmt_ass_time(ev_end)},Default,,0,0,0,,{' '.join(parts)}"
            )

    out_ass.write_text(ass_header + "\n".join(ass_events) + "\n", encoding="utf-8")
    return aligned
