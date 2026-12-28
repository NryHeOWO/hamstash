"""Custom download source adapters for HamStash Fork."""
from __future__ import annotations

from custom.sources.acgrip import AcgRipAdapter
from custom.sources.mikan import MikanAdapter
from sources.base import SourceAdapter


def register_custom_sources(adapters: dict[str, SourceAdapter]) -> None:
    """Register extra resource adapters without overwriting existing IDs."""
    for adapter in (MikanAdapter(), AcgRipAdapter()):
        adapters.setdefault(adapter.id, adapter)
