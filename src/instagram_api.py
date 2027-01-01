from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import requests


def _api_base_and_target(token: str, ig_user_id: str | None) -> tuple[str, str]:
    """Select Instagram Login Graph API (IG...) or Facebook-linked Graph API (EAA...)."""
    if token.startswith("IG"):
        return "https://graph.instagram.com/v22.0", "me"
    if not ig_user_id:
        raise RuntimeError("Facebook (EAA...) tokeni kullaniliyorsa IG_USER_ID de gereklidir.")
    return "https://graph.facebook.com/v22.0", ig_user_id


def publish_reel(
    video_url: str,
    caption: str,
    access_token: str | None = None,
    ig_user_id: str | None = None,
    timeout_sec: int = 240,
) -> str:
    """Upload, wait for processing, and publish a Reel via official Instagram Graph API."""
    token = (access_token or os.getenv("IG_ACCESS_TOKEN") or "").strip()
    if not token or token == "BURAYA_INSTAGRAM_TOKENINI_YAPISTIR":
        raise RuntimeError("Gecerli bir IG_ACCESS_TOKEN bulunamadi.")
    uid = (ig_user_id or os.getenv("IG_USER_ID") or "").strip() or None

    base, target = _api_base_and_target(token, uid)

    # 1. Create media container
    create_resp = requests.post(
        f"{base}/{target}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=30,
    )
    if not create_resp.ok:
        raise RuntimeError(f"Instagram container olusturulamadi ({create_resp.status_code}): {create_resp.text}")
    container_id = create_resp.json()["id"]
    print(f"[instagram_api] Container olusturuldu: {container_id}")

    # 2. Poll container status until FINISHED
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        st_resp = requests.get(
            f"{base}/{container_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=20,
        )
        if not st_resp.ok:
            raise RuntimeError(f"Instagram durum sorgusu hatasi ({st_resp.status_code}): {st_resp.text}")
        st_data = st_resp.json()
        code = st_data.get("status_code", "")
        print(f"[instagram_api] Container durumu: {code}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram video isleme hatasi: {st_data}")
        time.sleep(6)
    else:
        raise TimeoutError(f"Instagram video isleme {timeout_sec}s icinde tamamlanmadi.")

    # 3. Publish container
    pub_resp = requests.post(
        f"{base}/{target}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=30,
    )
    if not pub_resp.ok:
        raise RuntimeError(f"Instagram yayinlama hatasi ({pub_resp.status_code}): {pub_resp.text}")
    media_id = pub_resp.json()["id"]
    print(f"[instagram_api] REELS YAYINLANDI! media_id={media_id}")
    return media_id


def refresh_long_lived_token(token: str) -> str:
    """Refresh an IG... long-lived Instagram Login token."""
    resp = requests.get(
        "https://graph.instagram.com/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish generated Reel via Instagram Graph API")
    parser.add_argument("--meta", type=Path, required=True, help="Path to reel_meta.json from run_pipeline.py")
    parser.add_argument("--video-url", type=str, required=True, help="Public HTTPS URL to reel.mp4")
    args = parser.parse_args()

    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    caption = Path(meta["caption_txt"]).read_text(encoding="utf-8")
    publish_reel(video_url=args.video_url, caption=caption)


if __name__ == "__main__":
    main()
