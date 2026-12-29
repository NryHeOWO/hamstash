"""Custom read-only API route for AnimeThemes OP/ED song title & artist lookup."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

import models
from custom.services.animethemes_client import lookup_anime_themes
from database import get_db

router = APIRouter(prefix="/custom/animethemes", tags=["Custom AnimeThemes"])


@router.get("/lookup")
async def lookup_themes(
    folder_name: str | None = Query(default=None),
    bgm_id: int | None = Query(None),
    title: str | None = Query(None),
    db: Session = Depends(get_db),
):
    resolved_bgm_id = bgm_id
    resolved_title = (title or "").strip() or None
    if resolved_bgm_id is None and resolved_title is None and folder_name:
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media is not None:
            resolved_bgm_id = media.bgm_id
            resolved_title = media.folder_name
        else:
            resolved_title = folder_name

    result = await lookup_anime_themes(bgm_id=resolved_bgm_id, title=resolved_title)
    return {"result": result}
