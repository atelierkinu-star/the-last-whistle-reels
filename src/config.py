from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_envs() -> None:
    parent_env = PROJECT_ROOT.parent / ".env"
    if parent_env.exists():
        load_dotenv(parent_env, override=False)
    local_env = PROJECT_ROOT / ".env"
    if local_env.exists():
        load_dotenv(local_env, override=True)


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load config.yaml and .env, resolving project-relative paths."""
    _load_envs()
    cfg_file = config_path or (PROJECT_ROOT / "config.yaml")
    with cfg_file.open("r", encoding="utf-8") as f:
        cfg: dict[str, Any] = yaml.safe_load(f)

    cfg["project_root"] = PROJECT_ROOT
    cfg["output_dir_abs"] = PROJECT_ROOT / cfg["output_dir"]
    cfg["db_path_abs"] = PROJECT_ROOT / cfg["db_path"]
    cfg["watermark_path_abs"] = PROJECT_ROOT / cfg["brand"]["watermark_path"]
    cfg["music_dir_abs"] = PROJECT_ROOT / "assets" / "music"
    return cfg


def get_gemini_api_key(required: bool = True) -> str:
    """Return GEMINI_API_KEY from .env/environment."""
    _load_envs()
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip().strip('"').strip("'")
    if not key or key == "BURAYA_API_ANAHTARINI_YAPISTIR":
        if required:
            raise RuntimeError("GEMINI_API_KEY bulunamadi.")
        return ""
    return key
