"""Read-only REST router for the custom Home Statistics Dashboard."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from custom.services.dashboard_stats import get_dashboard_summary
from database import get_db

router = APIRouter(prefix="/custom/dashboard", tags=["Custom Dashboard"])


@router.get("/summary")
def read_dashboard_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    return get_dashboard_summary(db)
