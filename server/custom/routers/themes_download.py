"""Custom API routes for searching, downloading, and managing AnimeThemes OP/ED files."""
from __future__ import annotations

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import models
from database import get_db
from routers.library import get_library_root
from custom.services.animethemes_client import lookup_anime_themes
from custom.services.animethemes_downloader import (
    build_theme_filename,
    delete_local_theme,
    download_theme,
    format_theme_tags,
    list_local_themes,
)

router = APIRouter(prefix="/custom/animethemes", tags=["Custom AnimeThemes"])


class ThemeDownloadRequest(BaseModel):
    folder_name: str = Field(..., min_length=1)
    slug: str = Field(..., min_length=1)
    song_title: str = ""
    url: str = Field(..., min_length=1)
    tags: list[str] | str = Field(default_factory=list)
    kind: Literal["video", "audio"] = "video"


def _annotate_saved_state(result: dict | None, local_files: list[dict]) -> dict | None:
    if result is None:
        return None
    local_names = {item["filename"] for item in local_files}
    for theme in result.get("themes", []):
        slug = theme.get("slug") or ""
        song_title = theme.get("song_title") or ""
        for entry in theme.get("entries", []):
            for video in entry.get("videos", []):
                tags = format_theme_tags(video)
                video_filename = build_theme_filename(slug, song_title, tags, "video")
                audio_filename = build_theme_filename(slug, song_title, tags, "audio")
                video["tags"] = tags
                video["local_video_filename"] = video_filename
                video["local_audio_filename"] = audio_filename
                video["video_saved"] = video_filename in local_names
                video["audio_saved"] = audio_filename in local_names
    return result


@router.get("/lookup")
async def lookup_themes(
    folder_name: str = Query(..., min_length=1),
    bgm_id: int | None = Query(None),
    title: str | None = Query(None),
    db: Session = Depends(get_db),
):
    library_root = get_library_root(db)
    try:
        local_files = list_local_themes(library_root, folder_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    resolved_bgm_id = bgm_id
    resolved_title = (title or "").strip() or None
    if resolved_bgm_id is None and resolved_title is None:
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media is not None:
            resolved_bgm_id = media.bgm_id
            resolved_title = media.folder_name
        else:
            resolved_title = folder_name

    result = await lookup_anime_themes(bgm_id=resolved_bgm_id, title=resolved_title)
    return {
        "result": _annotate_saved_state(result, local_files),
        "local_files": local_files,
    }


@router.get("/local")
def get_local_themes(
    folder_name: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    library_root = get_library_root(db)
    try:
        items = list_local_themes(library_root, folder_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"items": items}


@router.post("/download")
async def download_theme_endpoint(
    req: ThemeDownloadRequest,
    db: Session = Depends(get_db),
):
    library_root = get_library_root(db)
    try:
        return await download_theme(
            library_root=library_root,
            folder_name=req.folder_name,
            slug=req.slug,
            song_title=req.song_title,
            url=req.url,
            tags=req.tags,
            kind=req.kind,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Download failed: {exc}") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"File write failed: {exc}") from exc


@router.delete("/local")
def delete_local_theme_endpoint(
    folder_name: str = Query(..., min_length=1),
    filename: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    library_root = get_library_root(db)
    try:
        return delete_local_theme(library_root, folder_name, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
