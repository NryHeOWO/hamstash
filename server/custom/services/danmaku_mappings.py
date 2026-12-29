"""Persistent memory of user-selected Bilibili / Bahamut danmaku works per anime and season."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

from custom.config import get_custom_settings_path

_LOCK = threading.RLock()


def get_danmaku_mappings_path() -> Path:
    override = os.getenv("DANMAKU_MAPPINGS_PATH")
    if override:
        return Path(override)
    return get_custom_settings_path().with_name("danmaku_mappings.json")


def _read_raw_unlocked(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_atomic_unlocked(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".part",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _mapping_keys(bgm_id: int | None, folder_name: str | None, season: str | None) -> list[str]:
    norm_season = (season or "").strip().lower()
    keys: list[str] = []
    if bgm_id:
        keys.append(f"bgm:{int(bgm_id)}|season:{norm_season}")
    clean_folder = (folder_name or "").strip().lower()
    if clean_folder:
        keys.append(f"folder:{clean_folder}|season:{norm_season}")
    return keys


def get_mapping(
    bgm_id: int | None = None,
    folder_name: str | None = None,
    season: str | None = None,
) -> dict[str, Any] | None:
    keys = _mapping_keys(bgm_id, folder_name, season)
    if not keys:
        return None
    with _LOCK:
        store = _read_raw_unlocked(get_danmaku_mappings_path())
        for key in keys:
            entry = store.get(key)
            if isinstance(entry, dict) and isinstance(entry.get("sources"), dict):
                return entry
    return None


def save_mapping(
    *,
    bgm_id: int | None,
    folder_name: str | None,
    season: str | None,
    source: str,
    work_id: str,
    title: str,
    cover: str | None = None,
    subtitle: str | None = None,
    episode_count: int | None = None,
) -> dict[str, Any]:
    keys = _mapping_keys(bgm_id, folder_name, season)
    if not keys:
        raise ValueError("Either bgm_id or folder_name is required to save a danmaku mapping")
    primary_key = keys[0]
    now_iso = datetime.now(timezone.utc).isoformat()

    with _LOCK:
        path = get_danmaku_mappings_path()
        store = _read_raw_unlocked(path)
        existing = store.get(primary_key)
        if not isinstance(existing, dict):
            existing = {"sources": {}}
        sources = existing.get("sources")
        if not isinstance(sources, dict):
            sources = {}

        sources[source] = {
            "source": source,
            "work_id": str(work_id),
            "title": str(title or work_id),
            "cover": cover,
            "subtitle": subtitle,
            "episode_count": episode_count,
            "updated_at": now_iso,
        }
        entry = {
            "last_source": source,
            "updated_at": now_iso,
            "sources": sources,
        }
        store[primary_key] = entry
        _write_atomic_unlocked(path, store)
        return entry


def delete_mapping(
    bgm_id: int | None = None,
    folder_name: str | None = None,
    season: str | None = None,
    source: str | None = None,
) -> bool:
    keys = _mapping_keys(bgm_id, folder_name, season)
    if not keys:
        return False
    with _LOCK:
        path = get_danmaku_mappings_path()
        store = _read_raw_unlocked(path)
        changed = False
        for key in keys:
            entry = store.get(key)
            if not isinstance(entry, dict):
                continue
            if source is None:
                del store[key]
                changed = True
                continue
            sources = entry.get("sources")
            if isinstance(sources, dict) and source in sources:
                del sources[source]
                if not sources:
                    del store[key]
                elif entry.get("last_source") == source:
                    entry["last_source"] = next(iter(sources))
                changed = True
        if changed:
            _write_atomic_unlocked(path, store)
        return changed
