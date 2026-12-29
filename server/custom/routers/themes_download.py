"""Custom read-only API routes for OP/ED song title & artist lookup/search."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import models
from custom.services.animethemes_client import (
    AnimeThemesError,
    lookup_anime_themes,
    resolve_title_candidates,
    search_anime_themes,
)
from database import get_db

router = APIRouter(prefix="/custom/animethemes", tags=["Custom AnimeThemes"])


@router.get("/lookup")
async def lookup_themes(
    folder_name: str | None = Query(default=None),
    bgm_id: int | None = Query(None),
    mal_id: int | None = Query(None),
    title: str | None = Query(None),
    db: Session = Depends(get_db),
):
    resolved_bgm_id = bgm_id
    resolved_title = (title or "").strip() or None
    if resolved_bgm_id is None and mal_id is None and resolved_title is None and folder_name:
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media is not None:
            resolved_bgm_id = media.bgm_id
            resolved_title = media.folder_name
        else:
            resolved_title = folder_name

    error_msg: str | None = None
    result = None
    try:
        result = await lookup_anime_themes(
            bgm_id=resolved_bgm_id,
            title=resolved_title,
            mal_id=mal_id,
        )
    except AnimeThemesError as exc:
        error_msg = exc.detail

    candidates = await resolve_title_candidates(
        db=db,
        bgm_id=resolved_bgm_id,
        fallback_title=resolved_title,
    )
    return {"result": result, "title_candidates": candidates, "error": error_msg}


@router.get("/search")
async def search_themes(
    q: str = Query(..., min_length=1, max_length=200),
):
    clean_q = q.strip()
    if not clean_q:
        raise HTTPException(status_code=400, detail="Search query must not be empty")
    try:
        items = await search_anime_themes(clean_q)
    except AnimeThemesError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return {"items": items}
