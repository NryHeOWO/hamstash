"""Concurrent multi-source search with btih (hex + base32) cross-source deduplication."""
from __future__ import annotations

import asyncio
from typing import Any

from services.rss_season_complete import torrent_hash_of
from sources.base import ResourceItem, SearchCriteria, SearchResult, SourceAdapter, matches_criteria
from sources.registry import enabled_sources, get_source, has_source

DEFAULT_SOURCE_TIMEOUT_SECONDS = 15.0


def _dedup_key(item: ResourceItem) -> tuple[Any, ...]:
    btih = torrent_hash_of(item.info_hash, item.magnet)
    if btih:
        return ("btih", btih)
    return ("title_size", item.title.strip().lower(), item.size)


def _richness_score(item: ResourceItem) -> tuple[int, int, int, int]:
    return (
        1 if item.detail_url else 0,
        1 if item.bgm_id is not None else 0,
        1 if item.size is not None else 0,
        1 if (item.magnet or "").startswith("magnet:") else 0,
    )


async def _fetch_source(
    adapter: SourceAdapter,
    criteria: SearchCriteria,
    bgm_id: int | None,
    page: int,
    timeout: float,
) -> tuple[SearchResult, list[ResourceItem]]:
    result = await asyncio.wait_for(adapter.search(criteria, bgm_id, page), timeout=timeout)
    filtered = [it for it in result.results if matches_criteria(it, criteria)]
    return result, filtered


async def search_multiple_sources(
    keyword: str,
    sources: list[str] | None = None,
    bgm_id: int | None = None,
    page: int = 1,
    fansub_name: str | None = None,
    quality: str | None = None,
    subtitle: str | None = None,
    format: str | None = None,
    release_type: str | None = None,
    per_source_timeout: float = DEFAULT_SOURCE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    enabled_list = enabled_sources()
    enabled_map = {a.id: a for a in enabled_list}

    criteria = SearchCriteria(
        keyword=keyword,
        fansub_name=fansub_name,
        quality=quality,
        subtitle=subtitle,
        format=format,
        release_type=release_type,
    )

    target_adapters: list[SourceAdapter] = []
    status_by_id: dict[str, dict[str, Any]] = {}
    ordered_ids: list[str] = []

    if sources:
        for sid in sources:
            clean_id = sid.strip()
            if not clean_id or clean_id in ordered_ids:
                continue
            ordered_ids.append(clean_id)
            adapter = enabled_map.get(clean_id)
            if adapter is not None:
                target_adapters.append(adapter)
            else:
                label = get_source(clean_id).label if has_source(clean_id) else clean_id
                status_by_id[clean_id] = {
                    "id": clean_id,
                    "label": label,
                    "ok": False,
                    "count": 0,
                    "error": "未知或已停用的數據源",
                    "has_more": False,
                    "rate_limit_cooldown_ms": None,
                }
    else:
        target_adapters = enabled_list
        ordered_ids = [a.id for a in enabled_list]

    raw_outcomes = await asyncio.gather(
        *[_fetch_source(a, criteria, bgm_id, page, per_source_timeout) for a in target_adapters],
        return_exceptions=True,
    )

    merged_entries: list[dict[str, Any]] = []
    key_to_index: dict[tuple[Any, ...], int] = {}

    for adapter, outcome in zip(target_adapters, raw_outcomes):
        if isinstance(outcome, BaseException):
            err_msg = f"逾時 ({per_source_timeout:.0f}s)" if isinstance(outcome, asyncio.TimeoutError) else str(outcome)
            status_by_id[adapter.id] = {
                "id": adapter.id,
                "label": adapter.label,
                "ok": False,
                "count": 0,
                "error": err_msg or type(outcome).__name__,
                "has_more": False,
                "rate_limit_cooldown_ms": adapter.rate_limit_cooldown_ms,
            }
            continue

        result, filtered = outcome
        status_by_id[adapter.id] = {
            "id": adapter.id,
            "label": adapter.label,
            "ok": True,
            "count": len(filtered),
            "error": None,
            "has_more": result.has_more,
            "rate_limit_cooldown_ms": adapter.rate_limit_cooldown_ms,
        }

        for item in filtered:
            key = _dedup_key(item)
            existing_idx = key_to_index.get(key)
            if existing_idx is None:
                key_to_index[key] = len(merged_entries)
                merged_entries.append({"item": item, "sources": [item.source]})
            else:
                entry = merged_entries[existing_idx]
                if item.source not in entry["sources"]:
                    entry["sources"].append(item.source)
                if _richness_score(item) > _richness_score(entry["item"]):
                    entry["item"] = item

    results: list[dict[str, Any]] = []
    for entry in merged_entries:
        winner: ResourceItem = entry["item"]
        payload = winner.to_api_dict()
        payload["also_in"] = [s for s in entry["sources"] if s != winner.source]
        results.append(payload)

    source_statuses = [status_by_id[sid] for sid in ordered_ids]
    return {
        "results": results,
        "has_more": any(s["has_more"] for s in source_statuses if s["ok"]),
        "source_statuses": source_statuses,
    }
