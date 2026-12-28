"""Custom multi-source search REST router."""
from __future__ import annotations

from fastapi import APIRouter, Query

from custom.services.multi_search import search_multiple_sources

router = APIRouter(prefix="/custom", tags=["custom"])


@router.get("/resources/search-multi")
async def search_resources_multi(
    keyword: str,
    sources: str | None = None,
    bgm_id: int | None = None,
    page: int = Query(1, ge=1),
    fansub_name: str | None = None,
    quality: str | None = None,
    subtitle: str | None = None,
    format: str | None = None,
    release_type: str | None = None,
):
    selected_sources = (
        [s.strip() for s in sources.split(",") if s.strip()]
        if sources
        else None
    )
    return await search_multiple_sources(
        keyword=keyword,
        sources=selected_sources,
        bgm_id=bgm_id,
        page=page,
        fansub_name=fansub_name,
        quality=quality,
        subtitle=subtitle,
        format=format,
        release_type=release_type,
    )
