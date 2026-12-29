"""Custom library endpoints extending upstream behavior without duplicating it."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import models
from custom.services.dashboard_stats import _to_sortable_ts
from database import get_db
from routers import library as library_router
from services import library_inventory

router = APIRouter(prefix="/custom/library", tags=["Custom Library"])


@router.post("/unwatch")
def custom_unmark_watched(
    req: library_router.WatchedRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Remove a watched record via upstream handler and keep latest_activity_at in sync."""
    existing = (
        db.query(models.PlaybackRecord)
        .filter(
            models.PlaybackRecord.folder_name == req.folder_name,
            models.PlaybackRecord.filename == req.filename,
        )
        .first()
    )
    removed_at = existing.watched_at if existing is not None else None
    removed_was_active = bool(existing is not None and not existing.is_stale)

    result = library_router.unmark_watched(req, db)

    if removed_was_active and removed_at is not None:
        media = (
            db.query(models.LocalMedia)
            .filter(models.LocalMedia.folder_name == req.folder_name)
            .first()
        )
        if media is not None:
            remaining_rows = (
                db.query(models.PlaybackRecord.watched_at)
                .filter(
                    models.PlaybackRecord.folder_name == req.folder_name,
                    models.PlaybackRecord.is_stale.is_(False),
                )
                .all()
            )
            remaining_times = [row.watched_at for row in remaining_rows if row.watched_at is not None]
            if remaining_times and (
                media.latest_activity_at is None
                or _to_sortable_ts(media.latest_activity_at) <= _to_sortable_ts(removed_at)
            ):
                media.latest_activity_at = max(remaining_times, key=_to_sortable_ts)
                db.commit()
                library_inventory.changed()

    return result
