from __future__ import annotations

import base64
import subprocess
import time
import wave
from pathlib import Path

from google import genai
from google.genai import types


def probe_duration(media_path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


def synthesize_tts(
    client: genai.Client,
    model_name: str,
    voice_name: str,
    style_prompt: str,
    narration: str,
    out_wav: Path,
) -> float:
    """Generate documentary Turkish voiceover using Gemini TTS and normalize loudness."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_wav = out_wav.with_name("audio_raw.wav")

    full_prompt = f"{style_prompt}\n\n{narration}"
    delays = (8, 20, 40)
    response = None
    for attempt in range(4):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=full_prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                        )
                    ),
                ),
            )
            break
        except Exception as exc:
            msg = str(exc).upper()
            is_transient = any(c in msg for c in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL"))
            if not is_transient or attempt >= len(delays):
                raise
            wait_s = delays[attempt]
            print(f"[tts_gemini] Gemini TTS gecici hata (deneme {attempt + 1}/4), {wait_s}s bekleniyor...")
            time.sleep(wait_s)

    audio_bytes: bytes | None = None
    for cand in (response.candidates or []):
        for part in (cand.content.parts or []):
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                data = inline.data
                audio_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                break
        if audio_bytes:
            break

    if not audio_bytes:
        raise RuntimeError("Gemini TTS yanitindan ses verisi alinamadi.")

    if audio_bytes[:4] == b"RIFF":
        raw_wav.write_bytes(audio_bytes)
    else:
        with wave.open(str(raw_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_bytes)

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_wav),
            "-af",
            "silenceremove=start_periods=1:start_silence=0.12:start_threshold=-45dB,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    raw_wav.unlink(missing_ok=True)
    return probe_duration(out_wav)
