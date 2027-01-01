from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _build_youtube_client():
    client_id = (os.getenv("YT_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("YT_CLIENT_SECRET") or "").strip()
    refresh_token = (os.getenv("YT_REFRESH_TOKEN") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("YT_CLIENT_ID, YT_CLIENT_SECRET veya YT_REFRESH_TOKEN eksik.")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def upload_short(
    video_path: Path,
    title: str,
    description: str,
    privacy_status: str = "public",
) -> str:
    """Upload a 9:16 vertical MP4 as a YouTube Short (Gaming category)."""
    youtube = _build_youtube_client()

    clean_title = " ".join(title.splitlines()).strip()
    if "#shorts" not in clean_title.lower():
        suffix = " #Shorts"
        if len(clean_title) + len(suffix) <= 100:
            clean_title = clean_title + suffix
    clean_title = clean_title[:100]

    clean_desc = description.strip()
    if "#shorts" not in clean_desc.lower():
        clean_desc = f"{clean_desc}\n#Shorts"

    body = {
        "snippet": {
            "title": clean_title,
            "description": clean_desc[:5000],
            "categoryId": "20",  # Gaming
            "defaultLanguage": "tr",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _status, response = request.next_chunk()

    video_id = response["id"]
    print(f"[youtube_api] SHORTS YUKLENDI! video_id={video_id} url=https://youtube.com/shorts/{video_id}")
    return video_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload generated Reel as YouTube Short")
    parser.add_argument("--meta", type=Path, required=True, help="Path to reel_meta.json")
    args = parser.parse_args()

    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    video_path = Path(meta["reel_mp4"])
    title = meta.get("headline") or "The Last Trophy Oyun Haberi"
    description = Path(meta["caption_txt"]).read_text(encoding="utf-8")
    privacy = (os.getenv("YT_PRIVACY_STATUS") or "public").strip()
    upload_short(video_path=video_path, title=title, description=description, privacy_status=privacy)


if __name__ == "__main__":
    main()
