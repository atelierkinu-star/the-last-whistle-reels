from __future__ import annotations

import math
import struct
import subprocess
import wave
from pathlib import Path


def _synthesize_bed(out_wav: Path, freqs: list[float], pulse_hz: float, duration: float = 65.0) -> None:
    sample_rate = 44100
    n_samples = int(sample_rate * duration)
    tmp_wav = out_wav.with_name(out_wav.stem + "_raw.wav")
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        frames = bytearray()
        chord_len = 8.125
        for i in range(n_samples):
            t = i / sample_rate
            chord_idx = int(t / chord_len) % len(freqs)
            root = freqs[chord_idx]
            # Cinematic minor documentary pad + sub octave + subtle heartbeat pulse
            pad = (
                0.42 * math.sin(2.0 * math.pi * root * t)
                + 0.24 * math.sin(2.0 * math.pi * (root * 1.1892) * t)  # minor third
                + 0.22 * math.sin(2.0 * math.pi * (root * 1.4983) * t)  # fifth
                + 0.14 * math.sin(2.0 * math.pi * (root * 0.5) * t)
            )
            env = 0.70 + 0.30 * (math.sin(2.0 * math.pi * pulse_hz * t) ** 2)
            loop_env = 1.0
            if t < 0.6:
                loop_env = t / 0.6
            elif t > duration - 0.6:
                loop_env = (duration - t) / 0.6

            val = pad * env * loop_env * 0.28
            s_l = max(-32767, min(32767, int(val * 32767)))
            s_r = max(-32767, min(32767, int((val * 0.96) * 32767)))
            frames.extend(struct.pack("<hh", s_l, s_r))
        wf.writeframes(bytes(frames))

    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(tmp_wav),
            "-af", "lowpass=f=620,highpass=f=40,loudnorm=I=-20:TP=-3:LRA=8",
            str(out_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    tmp_wav.unlink(missing_ok=True)
    print(f"Documentary music generated: {out_wav}")


if __name__ == "__main__":
    music_dir = Path(__file__).resolve().parent.parent / "assets" / "music"
    _synthesize_bed(music_dir / "stadium_epic.wav", [110.0, 87.31, 98.0, 82.41], pulse_hz=1.15)
    _synthesize_bed(music_dir / "final_whistle_drama.wav", [98.0, 82.41, 110.0, 73.42], pulse_hz=1.35)
