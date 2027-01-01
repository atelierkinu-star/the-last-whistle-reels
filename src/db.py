from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def _load_records(json_file: Path) -> list[dict]:
    if not json_file.exists():
        return []
    try:
        data = json.loads(json_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_records(json_file: Path, records: list[dict]) -> None:
    json_file.parent.mkdir(parents=True, exist_ok=True)
    json_file.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def init_db(db_path: Path) -> None:
    if not db_path.exists():
        _save_records(db_path, [])


def is_processed(db_path: Path, story_id: str, title: str) -> bool:
    records = _load_records(db_path)
    norm_t = " ".join(title.lower().strip().split())
    return any(
        r.get("story_id") == story_id or " ".join((r.get("title") or "").lower().split()) == norm_t
        for r in records
    )


def get_recent_titles(db_path: Path, limit: int = 30) -> list[str]:
    records = _load_records(db_path)
    return [r["title"] for r in reversed(records[-limit:]) if r.get("title")]


def get_recent_regions(db_path: Path, limit: int = 6) -> list[str]:
    records = _load_records(db_path)
    return [r.get("region", "global") for r in reversed(records[-limit:])]


def record_story(
    db_path: Path,
    story_id: str,
    title: str,
    wiki_title: str,
    region: str,
    slug: str,
    output_dir: Path,
) -> None:
    records = _load_records(db_path)
    if is_processed(db_path, story_id, title):
        return
    records.append(
        {
            "story_id": story_id,
            "title": title,
            "wiki_title": wiki_title,
            "region": region,
            "slug": slug,
            "output_dir": str(output_dir),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    _save_records(db_path, records)
