"""Independent JSON configuration store for HamStash Fork custom settings.

Stored separately from settings.ini because config_store.write_ini() rewrites the
entire [settings] section and would drop unknown custom keys.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from paths import IS_FROZEN, get_data_dir

DANMAKU_STYLE_DEFAULTS: dict[str, Any] = {
    "font_name": "Microsoft JhengHei",
    "bold": True,
    "font_size": 34,
    "outline": 1.5,
    "shadow": 0.0,
    "opacity": 80,
    "scroll_duration": 14.0,
    "fixed_duration": 4.0,
    "screen_area": 45,
    "line_height_scale": 1.25,
    "horizontal_gap": 60,
    "margin_top": 12,
    "density_percent": 100,
    "overflow_mode": "drop",
    "top_mode": "keep",
    "bottom_mode": "hide",
    "allow_color": True,
    "dedup_window_sec": 3.0,
    "blocked_keywords": [],
}

DEFAULTS: dict[str, Any] = {
    "tmdb_api_key": "",
    "changelog_url": "",
    "bilibili_cookie": "",
    "danmaku_font": "Microsoft JhengHei",
    "danmaku_font_size": 34,
    "danmaku_opacity": 0.8,
    "danmaku_area": 0.45,
    "danmaku_speed_sec": 14.0,
    "danmaku_max_density": 0,
    "preferred_sub_lang": "cht",
    "danmaku_style": {**DANMAKU_STYLE_DEFAULTS, "blocked_keywords": []},
}

_VALID_PREFERRED_SUB_LANGS = ("cht", "chs", "default")
_VALID_OVERFLOW_MODES = ("drop", "overlap")
_VALID_TOP_MODES = ("keep", "scroll", "hide")
_VALID_BOTTOM_MODES = ("hide", "scroll", "keep")
_LEGACY_DANMAKU_KEYS = (
    "danmaku_font",
    "danmaku_font_size",
    "danmaku_opacity",
    "danmaku_area",
    "danmaku_speed_sec",
    "danmaku_max_density",
)
_KEYWORD_SPLIT_RE = re.compile(r"[\r\n,，]+")

_LOCK = threading.RLock()


def _copy_style_defaults() -> dict[str, Any]:
    return {**DANMAKU_STYLE_DEFAULTS, "blocked_keywords": []}


def _copy_defaults() -> dict[str, Any]:
    return {**DEFAULTS, "danmaku_style": _copy_style_defaults()}


def _clamp_float(value: Any, low: float, high: float, fallback: float, decimals: int = 2) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(num):
        return fallback
    clamped = min(high, max(low, num))
    return round(clamped, decimals)


def _clamp_int(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(num):
        return fallback
    return min(high, max(low, int(round(num))))


def _to_percent(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(num):
        return fallback
    if 0.0 < num <= 1.0:
        num *= 100.0
    return min(high, max(low, int(round(num))))


def _normalize_keywords(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        tokens = _KEYWORD_SPLIT_RE.split(raw)
    elif isinstance(raw, (list, tuple, set)):
        tokens = [str(item) for item in raw if item is not None]
    else:
        return []

    seen: set[str] = set()
    out: list[str] = []
    for tok in tokens:
        cleaned = tok.strip()
        if not cleaned:
            continue
        cf = cleaned.casefold()
        if cf in seen:
            continue
        seen.add(cf)
        out.append(cleaned)
        if len(out) >= 200:
            break
    return out


def _apply_style_dict(target: dict[str, Any], src: dict[str, Any]) -> None:
    if "font_name" in src and src["font_name"] is not None:
        name = str(src["font_name"]).replace(",", " ").strip()
        if name:
            target["font_name"] = name[:120]
    if "bold" in src and isinstance(src["bold"], bool):
        target["bold"] = src["bold"]
    if "font_size" in src and src["font_size"] is not None:
        target["font_size"] = _clamp_int(src["font_size"], 18, 60, int(target["font_size"]))
    if "outline" in src and src["outline"] is not None:
        target["outline"] = _clamp_float(src["outline"], 0.0, 4.0, float(target["outline"]), 2)
    if "shadow" in src and src["shadow"] is not None:
        target["shadow"] = _clamp_float(src["shadow"], 0.0, 3.0, float(target["shadow"]), 2)
    if "opacity" in src and src["opacity"] is not None:
        target["opacity"] = _to_percent(src["opacity"], 10, 100, int(target["opacity"]))
    if "scroll_duration" in src and src["scroll_duration"] is not None:
        target["scroll_duration"] = _clamp_float(src["scroll_duration"], 6.0, 24.0, float(target["scroll_duration"]), 1)
    if "fixed_duration" in src and src["fixed_duration"] is not None:
        target["fixed_duration"] = _clamp_float(src["fixed_duration"], 2.0, 8.0, float(target["fixed_duration"]), 1)
    if "screen_area" in src and src["screen_area"] is not None:
        target["screen_area"] = _to_percent(src["screen_area"], 20, 100, int(target["screen_area"]))
    if "line_height_scale" in src and src["line_height_scale"] is not None:
        target["line_height_scale"] = _clamp_float(
            src["line_height_scale"], 1.0, 1.6, float(target["line_height_scale"]), 2
        )
    if "horizontal_gap" in src and src["horizontal_gap"] is not None:
        target["horizontal_gap"] = _clamp_int(src["horizontal_gap"], 20, 140, int(target["horizontal_gap"]))
    if "margin_top" in src and src["margin_top"] is not None:
        target["margin_top"] = _clamp_int(src["margin_top"], 0, 100, int(target["margin_top"]))
    if "density_percent" in src and src["density_percent"] is not None:
        target["density_percent"] = _clamp_int(src["density_percent"], 10, 100, int(target["density_percent"]))
    if "overflow_mode" in src and isinstance(src["overflow_mode"], str):
        mode = src["overflow_mode"].strip().lower()
        if mode in _VALID_OVERFLOW_MODES:
            target["overflow_mode"] = mode
    if "top_mode" in src and isinstance(src["top_mode"], str):
        mode = src["top_mode"].strip().lower()
        if mode in _VALID_TOP_MODES:
            target["top_mode"] = mode
    if "bottom_mode" in src and isinstance(src["bottom_mode"], str):
        mode = src["bottom_mode"].strip().lower()
        if mode in _VALID_BOTTOM_MODES:
            target["bottom_mode"] = mode
    if "allow_color" in src and isinstance(src["allow_color"], bool):
        target["allow_color"] = src["allow_color"]
    if "dedup_window_sec" in src and src["dedup_window_sec"] is not None:
        target["dedup_window_sec"] = _clamp_float(
            src["dedup_window_sec"], 0.0, 10.0, float(target["dedup_window_sec"]), 1
        )
    if "blocked_keywords" in src and src["blocked_keywords"] is not None:
        target["blocked_keywords"] = _normalize_keywords(src["blocked_keywords"])
    # Legacy keys (max_density_per_sec / max_density) are silently ignored.


def _apply_legacy_danmaku_keys(target: dict[str, Any], src: dict[str, Any]) -> None:
    if "danmaku_font" in src and src["danmaku_font"] is not None:
        name = str(src["danmaku_font"]).replace(",", " ").strip()
        if name:
            target["font_name"] = name[:120]
    if "danmaku_font_size" in src and src["danmaku_font_size"] is not None:
        target["font_size"] = _clamp_int(src["danmaku_font_size"], 18, 60, int(target["font_size"]))
    if "danmaku_opacity" in src and src["danmaku_opacity"] is not None:
        target["opacity"] = _to_percent(src["danmaku_opacity"], 10, 100, int(target["opacity"]))
    if "danmaku_area" in src and src["danmaku_area"] is not None:
        target["screen_area"] = _to_percent(src["danmaku_area"], 20, 100, int(target["screen_area"]))
    if "danmaku_speed_sec" in src and src["danmaku_speed_sec"] is not None:
        target["scroll_duration"] = _clamp_float(
            src["danmaku_speed_sec"], 6.0, 24.0, float(target["scroll_duration"]), 1
        )


def normalize_preferred_sub_lang(value: Any, fallback: str = "cht") -> str:
    """Normalize preferred embedded MKV subtitle language mode."""
    safe_fallback = fallback if fallback in _VALID_PREFERRED_SUB_LANGS else "cht"
    if not isinstance(value, str):
        return safe_fallback
    cleaned = value.strip().lower()
    return cleaned if cleaned in _VALID_PREFERRED_SUB_LANGS else safe_fallback


def normalize_danmaku_style(raw_settings: dict[str, Any] | None) -> dict[str, Any]:
    """Build a normalized 19-field danmaku_style dict from stored or legacy settings."""
    style = _copy_style_defaults()
    if not isinstance(raw_settings, dict):
        return style
    _apply_legacy_danmaku_keys(style, raw_settings)
    nested = raw_settings.get("danmaku_style")
    if isinstance(nested, dict):
        _apply_style_dict(style, nested)
    return style


def _sync_legacy_from_style(merged: dict[str, Any], style: dict[str, Any]) -> None:
    merged["danmaku_font"] = style["font_name"]
    merged["danmaku_font_size"] = style["font_size"]
    merged["danmaku_opacity"] = round(float(style["opacity"]) / 100.0, 2)
    merged["danmaku_area"] = round(float(style["screen_area"]) / 100.0, 2)
    merged["danmaku_speed_sec"] = float(style["scroll_duration"])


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
        merged = {**_copy_defaults(), **stored}
        merged["preferred_sub_lang"] = normalize_preferred_sub_lang(merged.get("preferred_sub_lang"))
        merged["danmaku_style"] = normalize_danmaku_style(stored)
        return merged


def save_custom_settings(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise TypeError("patch must be a dict")
    with _LOCK:
        path = get_custom_settings_path()
        stored = _read_raw_unlocked(path)
        current_lang = normalize_preferred_sub_lang(stored.get("preferred_sub_lang"))
        current_style = normalize_danmaku_style(stored)
        merged = {**_copy_defaults(), **stored, **patch}
        if "preferred_sub_lang" in patch:
            merged["preferred_sub_lang"] = normalize_preferred_sub_lang(
                patch.get("preferred_sub_lang"),
                current_lang,
            )
        else:
            merged["preferred_sub_lang"] = current_lang

        style_patch = patch.get("danmaku_style")
        if isinstance(style_patch, dict):
            next_style = {**current_style, "blocked_keywords": list(current_style["blocked_keywords"])}
            _apply_style_dict(next_style, style_patch)
            merged["danmaku_style"] = next_style
            _sync_legacy_from_style(merged, next_style)
        elif any(key in patch for key in _LEGACY_DANMAKU_KEYS):
            next_style = {**current_style, "blocked_keywords": list(current_style["blocked_keywords"])}
            _apply_legacy_danmaku_keys(next_style, patch)
            merged["danmaku_style"] = next_style
        else:
            merged["danmaku_style"] = current_style

        _write_atomic_unlocked(path, merged)
        return merged


def get_custom_setting(key: str, default: Any = None) -> Any:
    return load_custom_settings().get(key, default)
