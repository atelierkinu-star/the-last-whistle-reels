from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path

import requests
from cryptography.fernet import Fernet

DEFAULT_ENC_PATH = Path(__file__).resolve().parent.parent / "data" / "tiktok_token.enc"


def _fernet(client_secret: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(client_secret.encode("utf-8")).digest())
    return Fernet(key)


def load_refresh_token(client_secret: str, enc_path: Path = DEFAULT_ENC_PATH) -> str:
    """Load rotated refresh_token from encrypted store if available, else env."""
    if enc_path.exists():
        try:
            encrypted = enc_path.read_bytes().strip()
            if encrypted:
                return _fernet(client_secret).decrypt(encrypted).decode("utf-8").strip()
        except Exception as exc:
            print(f"[tiktok_api] Sifreli token okunamadi, env kullaniliyor: {exc}")
    return (os.getenv("TIKTOK_REFRESH_TOKEN") or "").strip()


def save_refresh_token(client_secret: str, refresh_token: str, enc_path: Path = DEFAULT_ENC_PATH) -> None:
    """Persist rotated refresh_token encrypted with TIKTOK_CLIENT_SECRET."""
    enc_path.parent.mkdir(parents=True, exist_ok=True)
    token_bytes = _fernet(client_secret).encrypt(refresh_token.strip().encode("utf-8"))
    enc_path.write_bytes(token_bytes)


def _refresh_access_token(client_key: str, client_secret: str, refresh_token: str) -> tuple[str, str]:
    resp = requests.post(
        "https://open.tiktokapis.com/v2/oauth/token/",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=20,
    )
    if not resp.ok:
        raise RuntimeError(f"TikTok token yenileme hatasi ({resp.status_code}): {resp.text}")
    data = resp.json()
    if "access_token" not in data:
        raise RuntimeError(f"TikTok token yaniti gecersiz: {data}")
    return data["access_token"], (data.get("refresh_token") or "").strip()


def upload_tiktok(
    video_path: Path,
    title: str,
    mode: str = "direct",
    privacy_level: str = "PUBLIC_TO_EVERYONE",
    timeout_sec: int = 180,
) -> str:
    """Upload MP4 to TikTok via Content Posting API v2 (direct post or inbox draft)."""
    client_key = (os.getenv("TIKTOK_CLIENT_KEY") or "").strip()
    client_secret = (os.getenv("TIKTOK_CLIENT_SECRET") or "").strip()
    refresh_token = load_refresh_token(client_secret)
    if not (client_key and client_secret and refresh_token):
        raise RuntimeError("TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET veya TIKTOK_REFRESH_TOKEN eksik.")

    access_token, new_refresh = _refresh_access_token(client_key, client_secret, refresh_token)
    if new_refresh:
        save_refresh_token(client_secret, new_refresh)
        print("[tiktok_api] Yeni refresh_token sifreli olarak kaydedildi.")

    file_size = video_path.stat().st_size
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }

    source_info = {
        "source": "FILE_UPLOAD",
        "video_size": file_size,
        "chunk_size": file_size,
        "total_chunk_count": 1,
    }

    if mode == "direct":
        init_url = "https://open.tiktokapis.com/v2/post/publish/video/init/"
        payload = {
            "post_info": {
                "title": " ".join(title.splitlines()).strip()[:150],
                "privacy_level": privacy_level,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": source_info,
        }
    else:
        init_url = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
        payload = {"source_info": source_info}

    init_resp = requests.post(init_url, headers=headers, json=payload, timeout=30)
    if not init_resp.ok and mode == "direct" and privacy_level != "SELF_ONLY":
        if "unaudited_client_can_only_post_to_private_accounts" in init_resp.text:
            print(
                "[tiktok_api] Uygulama henuz TikTok Production denetiminden gecmedigi icin "
                "video profile gizli (SELF_ONLY) olarak yukleniyor."
            )
            payload["post_info"]["privacy_level"] = "SELF_ONLY"
            init_resp = requests.post(init_url, headers=headers, json=payload, timeout=30)

    if not init_resp.ok and mode == "direct" and "unaudited_client_can_only_post_to_private_accounts" in init_resp.text:
        print(
            "[tiktok_api] Hesap herkese acik oldugu icin TikTok onayina kadar "
            "video Gelen Kutusu / Taslaklar (inbox) moduna aktariliyor."
        )
        init_url = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
        payload = {"source_info": source_info}
        init_resp = requests.post(init_url, headers=headers, json=payload, timeout=30)

    if not init_resp.ok:
        raise RuntimeError(f"TikTok upload init hatasi ({init_resp.status_code}): {init_resp.text}")
    init_data = init_resp.json().get("data") or {}
    publish_id = init_data.get("publish_id")
    upload_url = init_data.get("upload_url")
    if not publish_id or not upload_url:
        raise RuntimeError(f"TikTok init yaniti eksik: {init_resp.text}")

    # Single-chunk direct binary upload
    with video_path.open("rb") as f:
        up_resp = requests.put(
            upload_url,
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes 0-{file_size - 1}/{file_size}",
            },
            data=f,
            timeout=120,
        )
    if not up_resp.ok:
        raise RuntimeError(f"TikTok video yukleme hatasi ({up_resp.status_code}): {up_resp.text}")

    # Poll publish status
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        st_resp = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            headers=headers,
            json={"publish_id": publish_id},
            timeout=20,
        )
        if st_resp.ok:
            st = (st_resp.json().get("data") or {}).get("status", "")
            print(f"[tiktok_api] Durum: {st}")
            if st in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
                print(f"[tiktok_api] TIKTOK TAMAMLANDI! publish_id={publish_id} status={st}")
                return publish_id
            if st == "FAILED":
                raise RuntimeError(f"TikTok isleme basarisiz: {st_resp.text}")
        time.sleep(5)
    raise TimeoutError(f"TikTok video isleme {timeout_sec}s icinde tamamlanmadi.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload generated Reel to TikTok")
    parser.add_argument("--meta", type=Path, required=True, help="Path to reel_meta.json")
    args = parser.parse_args()

    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    video_path = Path(meta["reel_mp4"])
    caption = Path(meta["caption_txt"]).read_text(encoding="utf-8")
    mode = (os.getenv("TIKTOK_MODE") or "direct").strip()
    privacy = (os.getenv("TIKTOK_PRIVACY") or "PUBLIC_TO_EVERYONE").strip()
    upload_tiktok(video_path=video_path, title=caption, mode=mode, privacy_level=privacy)


if __name__ == "__main__":
    main()
