from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
from dotenv import load_dotenv

from src.tiktok_api import DEFAULT_ENC_PATH, save_refresh_token

ROOT = Path(__file__).resolve().parent.parent
GH_CMD = r"C:\Users\Samotorius\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"
REPO = "atelierkinu-star/the-last-whistle-reels"
REDIRECT_URI = "https://github.com/atelierkinu-star/the-last-whistle-reels"


def _upsert_env(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    out: list[str] = []
    seen: set[str] = set()
    for ln in lines:
        key = ln.split("=", 1)[0].strip() if "=" in ln else ""
        if key in updates:
            out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(ln)
    for k, v in updates.items():
        if k not in seen:
            out.append(f"{k}={v}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="One-time TikTok OAuth setup for The Last Trophy")
    parser.add_argument("--code", type=str, default=None, help="Redirected URL or authorization code")
    parser.add_argument("--push-github", action="store_true", help="Also push TIKTOK_* secrets to GitHub Actions")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env", override=True)
    client_key = (os.getenv("TIKTOK_CLIENT_KEY") or "").strip()
    client_secret = (os.getenv("TIKTOK_CLIENT_SECRET") or "").strip()
    if not (client_key and client_secret):
        raise RuntimeError(".env icinde TIKTOK_CLIENT_KEY ve TIKTOK_CLIENT_SECRET tanimli olmali.")

    params = urllib.parse.urlencode(
        {
            "client_key": client_key,
            "scope": "user.info.basic,video.upload,video.publish",
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "state": "thelasttrophy",
        }
    )
    url = f"https://www.tiktok.com/v2/auth/authorize/?{params}"

    raw_code = (args.code or "").strip()
    if not raw_code:
        print("AUTHORIZE_URL:", url)
        return

    if raw_code.startswith("http"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(raw_code).query)
        code = q["code"][0]
    else:
        code = raw_code

    tok_resp = requests.post(
        "https://open.tiktokapis.com/v2/oauth/token/",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": client_key,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT_URI,
        },
        timeout=20,
    )
    tok_resp.raise_for_status()
    refresh_token = tok_resp.json().get("refresh_token", "")
    if not refresh_token:
        raise RuntimeError(f"TikTok refresh_token alinamadi: {tok_resp.text}")

    updates = {
        "TIKTOK_CLIENT_KEY": client_key,
        "TIKTOK_CLIENT_SECRET": client_secret,
        "TIKTOK_REFRESH_TOKEN": refresh_token,
    }
    _upsert_env(ROOT / ".env", updates)
    save_refresh_token(client_secret, refresh_token, DEFAULT_ENC_PATH)
    print("TikTok credentials saved to .env and data/tiktok_token.enc (hidden).")

    if args.push_github:
        for k, v in updates.items():
            subprocess.run([GH_CMD, "secret", "set", k, "-R", REPO], input=v, text=True, check=True)
            print(f"GitHub secret updated: {k}")
        rel = "data/tiktok_token.enc"
        b64 = base64.b64encode(DEFAULT_ENC_PATH.read_bytes()).decode("ascii")
        chk = subprocess.run([GH_CMD, "api", f"repos/{REPO}/contents/{rel}", "--jq", ".sha"], capture_output=True, text=True)
        payload = {"message": "chore: update encrypted tiktok token", "content": b64}
        if chk.returncode == 0 and chk.stdout.strip():
            payload["sha"] = chk.stdout.strip()
        res = subprocess.run([GH_CMD, "api", "-X", "PUT", f"repos/{REPO}/contents/{rel}", "--input", "-"], input=json.dumps(payload), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Failed {rel}: {res.stderr}")
        print("GitHub encrypted token updated: data/tiktok_token.enc")


if __name__ == "__main__":
    main()
