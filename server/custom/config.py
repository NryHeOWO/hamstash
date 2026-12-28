"""Independent JSON configuration store for HamStash Fork custom settings.

Stored separately from settings.ini because config_store.write_ini() rewrites the
entire [settings] section and would drop unknown custom keys.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from paths import IS_FROZEN, get_data_dir

DEFAULTS: dict[str, Any] = {
    "tmdb_api_key": "",
    "changelog_url": "",
    "bilibili_cookie": "",
    "danmaku_font": "Microsoft YaHei",
    "danmaku_font_size": 36,
    "danmaku_opacity": 0.8,
    "danmaku_area": 0.75,
    "danmaku_speed_sec": 10.0,
    "danmaku_max_density": 0,
}

_LOCK = threading.RLock()


def get_custom_settings_path() -> Path:
    override = os.getenv("CUSTOM_SETTINGS_PATH")
    if override:
        return Path(override)
    data_dir = get_data_dir()
    return data_dir / "custom_settings.json" if IS_FROZEN else data_dir / "data" / "custom_settings.json"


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
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_custom_settings() -> dict[str, Any]:
    with _LOCK:
        stored = _read_raw_unlocked(get_custom_settings_path())
        return {**DEFAULTS, **stored}


def save_custom_settings(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise TypeError("patch must be a dict")
    with _LOCK:
        path = get_custom_settings_path()
        merged = {**DEFAULTS, **_read_raw_unlocked(path), **patch}
        _write_atomic_unlocked(path, merged)
        return merged


def get_custom_setting(key: str, default: Any = None) -> Any:
    return load_custom_settings().get(key, default)
