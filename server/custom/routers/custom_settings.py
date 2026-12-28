"""Custom settings REST router for HamStash Fork."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from custom.config import load_custom_settings, save_custom_settings

router = APIRouter(prefix="/custom", tags=["custom"])


class CustomSettingsPatch(BaseModel):
    tmdb_api_key: str | None = None
    clear_tmdb_api_key: bool = False
    changelog_url: str | None = None
    bilibili_cookie: str | None = None
    clear_bilibili_cookie: bool = False
    danmaku_font: str | None = Field(default=None, min_length=1, max_length=120)
    danmaku_font_size: int | None = Field(default=None, ge=12, le=120)
    danmaku_opacity: float | None = Field(default=None, ge=0.05, le=1.0)
    danmaku_area: float | None = Field(default=None, ge=0.1, le=1.0)
    danmaku_speed_sec: float | None = Field(default=None, ge=2.0, le=30.0)
    danmaku_max_density: int | None = Field(default=None, ge=0, le=200)


def _mask_secret(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"****{s[-4:]}"


def _public_view(data: dict[str, Any]) -> dict[str, Any]:
    tmdb_key = str(data.get("tmdb_api_key") or "").strip()
    bili_cookie = str(data.get("bilibili_cookie") or "").strip()
    return {
        "has_tmdb_api_key": bool(tmdb_key),
        "tmdb_api_key_preview": _mask_secret(tmdb_key),
        "has_bilibili_cookie": bool(bili_cookie),
        "bilibili_cookie_preview": _mask_secret(bili_cookie),
        "changelog_url": str(data.get("changelog_url") or ""),
        "danmaku_font": data.get("danmaku_font", "Microsoft YaHei"),
        "danmaku_font_size": data.get("danmaku_font_size", 36),
        "danmaku_opacity": data.get("danmaku_opacity", 0.8),
        "danmaku_area": data.get("danmaku_area", 0.75),
        "danmaku_speed_sec": data.get("danmaku_speed_sec", 10.0),
        "danmaku_max_density": data.get("danmaku_max_density", 0),
    }


def _validate_changelog_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="changelog_url must be an http(s) URL or empty")
    return cleaned


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    return _public_view(load_custom_settings())


@router.put("/settings")
def update_settings(payload: CustomSettingsPatch) -> dict[str, Any]:
    patch: dict[str, Any] = {}

    if payload.clear_tmdb_api_key:
        patch["tmdb_api_key"] = ""
    elif payload.tmdb_api_key is not None and payload.tmdb_api_key.strip():
        patch["tmdb_api_key"] = payload.tmdb_api_key.strip()

    if payload.clear_bilibili_cookie:
        patch["bilibili_cookie"] = ""
    elif payload.bilibili_cookie is not None and payload.bilibili_cookie.strip():
        patch["bilibili_cookie"] = payload.bilibili_cookie.strip()

    if payload.changelog_url is not None:
        patch["changelog_url"] = _validate_changelog_url(payload.changelog_url)

    for key in (
        "danmaku_font",
        "danmaku_font_size",
        "danmaku_opacity",
        "danmaku_area",
        "danmaku_speed_sec",
        "danmaku_max_density",
    ):
        value = getattr(payload, key)
        if value is not None:
            patch[key] = value.strip() if isinstance(value, str) else value

    return _public_view(save_custom_settings(patch))
