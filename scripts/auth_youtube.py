from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
ROOT = Path(__file__).resolve().parent.parent
GH_CMD = r"C:\Users\Samotorius\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"
REPO = "atelierkinu-star/the-last-whistle-reels"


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
    parser = argparse.ArgumentParser(description="One-time YouTube OAuth setup for The Last Trophy")
    parser.add_argument("--client-secret-json", type=Path, default=None, help="Google Cloud OAuth Desktop JSON file")
    parser.add_argument("--push-github", action="store_true", help="Also push YT_* secrets to GitHub Actions")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env", override=True)

    if args.client_secret_json and args.client_secret_json.exists():
        flow = InstalledAppFlow.from_client_secrets_file(str(args.client_secret_json), SCOPES)
        raw = json.loads(args.client_secret_json.read_text(encoding="utf-8"))
        cfg_block = raw.get("installed") or raw.get("web") or {}
        client_id = cfg_block["client_id"]
        client_secret = cfg_block["client_secret"]
    else:
        client_id = (os.getenv("YT_CLIENT_ID") or "").strip()
        client_secret = (os.getenv("YT_CLIENT_SECRET") or "").strip()
        if not (client_id and client_secret):
            raise RuntimeError("YT_CLIENT_ID / YT_CLIENT_SECRET veya --client-secret-json gerekli.")
        client_config = {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }
        }
        flow = InstalledAppFlow.from_client_config(client_config, SCOPES)

    creds = flow.run_local_server(port=8765, prompt="consent", access_type="offline")
    if not creds.refresh_token:
        raise RuntimeError("Google refresh_token donmedi. Lutfen Google hesabindan uygulama iznini kaldirip tekrar deneyin.")

    updates = {
        "YT_CLIENT_ID": client_id,
        "YT_CLIENT_SECRET": client_secret,
        "YT_REFRESH_TOKEN": creds.refresh_token,
    }
    _upsert_env(ROOT / ".env", updates)
    print("YT credentials saved to .env (hidden).")

    if args.push_github:
        for k, v in updates.items():
            subprocess.run([GH_CMD, "secret", "set", k, "-R", REPO], input=v, text=True, check=True)
            print(f"GitHub secret updated: {k}")


if __name__ == "__main__":
    main()
