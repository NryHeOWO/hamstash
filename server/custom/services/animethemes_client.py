"""AnimeThemes.moe REST API v1 client with Bangumi -> MAL/AniList/AniDB ID resolution."""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

import arm_client
from services import id_mapping_cache
from services.proxy import get_proxy_url, make_client

API_BASE = "https://api.animethemes.moe/anime"
INCLUDE_PARAM = "animethemes.animethemeentries.videos.audio,animethemes.song.artists"
HEADERS = {
    "User-Agent": "hamstash-fork/0.1 (personal project)",
    "Accept": "application/json",
}
CACHE_TTL_SECONDS = 600.0  # 10-minute in-memory TTL cache to respect AnimeThemes rate limits.

_cache_lock = asyncio.Lock()
_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def clear_cache() -> None:
    """Clear the in-memory lookup cache (used by tests)."""
    _cache.clear()


def _cache_get(key: str) -> tuple[bool, dict[str, Any] | None]:
    entry = _cache.get(key)
    if entry is None:
        return False, None
    expires_at, payload = entry
    if time.monotonic() >= expires_at:
        _cache.pop(key, None)
        return False, None
    return True, payload


def _cache_set(key: str, payload: dict[str, Any] | None) -> None:
    _cache[key] = (time.monotonic() + CACHE_TTL_SECONDS, payload)


async def resolve_external_ids(bgm_id: int | None) -> dict[str, int | None]:
    """Resolve Bangumi ID to MAL / AniList / AniDB IDs using existing snapshot and arm-server."""
    ids: dict[str, int | None] = {
        "mal_id": None,
        "anilist_id": None,
        "anidb_id": None,
    }
    if not bgm_id:
        return ids

    snapshot_entry = await id_mapping_cache.lookup(bgm_id)
    if snapshot_entry:
        ids["anidb_id"] = _to_int(snapshot_entry.get("anidb_id"))
        ids["mal_id"] = _to_int(snapshot_entry.get("mal_id") or snapshot_entry.get("myanimelist_id"))
        ids["anilist_id"] = _to_int(snapshot_entry.get("anilist_id"))

    if ids["mal_id"] and ids["anilist_id"] and ids["anidb_id"]:
        return ids

    arm_result = None
    try:
        if ids["anidb_id"]:
            arm_result = await arm_client.query_by_anidb(ids["anidb_id"])
        elif ids["mal_id"]:
            arm_result = await arm_client.query_by_mal(ids["mal_id"])
    except Exception as exc:
        print(f"[ANIMETHEMES] arm-server lookup failed bgm_id={bgm_id}: {exc}")

    if arm_result:
        ids["mal_id"] = ids["mal_id"] or _to_int(arm_result.get("myanimelist"))
        ids["anilist_id"] = ids["anilist_id"] or _to_int(arm_result.get("anilist"))
        ids["anidb_id"] = ids["anidb_id"] or _to_int(arm_result.get("anidb"))

    return ids


def _theme_sort_key(theme: dict[str, Any]) -> tuple[int, int, str]:
    theme_type = (theme.get("type") or "").upper()
    type_rank = 0 if theme_type == "OP" else 1 if theme_type == "ED" else 2
    seq = theme.get("sequence")
    return (type_rank, seq if isinstance(seq, int) else 9999, theme.get("slug") or "")


def normalize_anime_response(payload: dict[str, Any], match_method: str) -> dict[str, Any] | None:
    """Normalize an AnimeThemes API v1 /anime response payload into a flat structure."""
    anime_list = payload.get("anime") if isinstance(payload, dict) else None
    if not isinstance(anime_list, list) or not anime_list:
        return None

    first = anime_list[0]
    if not isinstance(first, dict):
        return None

    themes_out: list[dict[str, Any]] = []
    raw_themes = first.get("animethemes") or []
    for theme in raw_themes:
        if not isinstance(theme, dict):
            continue
        song = theme.get("song") if isinstance(theme.get("song"), dict) else {}
        raw_artists = song.get("artists") or []
        artists = [
            str(artist.get("name")).strip()
            for artist in raw_artists
            if isinstance(artist, dict) and artist.get("name")
        ]

        entries_out: list[dict[str, Any]] = []
        raw_entries = theme.get("animethemeentries") or []
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            videos_out: list[dict[str, Any]] = []
            raw_videos = entry.get("videos") or []
            for video in raw_videos:
                if not isinstance(video, dict):
                    continue
                audio = video.get("audio") if isinstance(video.get("audio"), dict) else {}
                videos_out.append({
                    "basename": str(video.get("basename") or ""),
                    "filename": str(video.get("filename") or ""),
                    "resolution": _to_int(video.get("resolution")),
                    "nc": bool(video.get("nc")),
                    "subbed": bool(video.get("subbed")),
                    "source": str(video.get("source") or ""),
                    "overlap": str(video.get("overlap") or ""),
                    "size": _to_int(video.get("size")),
                    "link": str(video.get("link") or ""),
                    "audio_link": str(audio.get("link") or ""),
                })
            entries_out.append({
                "version": _to_int(entry.get("version")),
                "episodes": str(entry.get("episodes") or ""),
                "nsfw": bool(entry.get("nsfw")),
                "spoiler": bool(entry.get("spoiler")),
                "videos": videos_out,
            })

        themes_out.append({
            "slug": str(theme.get("slug") or ""),
            "type": str(theme.get("type") or "").upper(),
            "sequence": _to_int(theme.get("sequence")),
            "song_title": str(song.get("title") or ""),
            "artists": artists,
            "entries": entries_out,
        })

    themes_out.sort(key=_theme_sort_key)

    return {
        "anime_name": str(first.get("name") or ""),
        "anime_slug": str(first.get("slug") or ""),
        "match_method": match_method,
        "themes": themes_out,
    }


async def _fetch_anime(params: dict[str, str], match_method: str) -> dict[str, Any] | None:
    query = {**params, "include": INCLUDE_PARAM}
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=15.0) as client:
            resp = await client.get(API_BASE, params=query, headers=HEADERS)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        print(f"[ANIMETHEMES] API query failed ({match_method}): {exc}")
        return None
    return normalize_anime_response(data, match_method)


async def lookup_anime_themes(
    bgm_id: int | None = None,
    title: str | None = None,
) -> dict[str, Any] | None:
    """Look up OP/ED themes via MAL -> AniList -> AniDB external IDs, falling back to title search."""
    clean_title = (title or "").strip()
    cache_key = f"bgm:{bgm_id or 0}|title:{clean_title.lower()}"

    hit, cached = _cache_get(cache_key)
    if hit:
        return cached

    async with _cache_lock:
        hit, cached = _cache_get(cache_key)
        if hit:
            return cached

        result: dict[str, Any] | None = None

        if bgm_id:
            ext_ids = await resolve_external_ids(bgm_id)
            site_attempts = (
                ("MyAnimeList", ext_ids.get("mal_id")),
                ("AniList", ext_ids.get("anilist_id")),
                ("AniDB", ext_ids.get("anidb_id")),
            )
            for site, ext_id in site_attempts:
                if not ext_id:
                    continue
                result = await _fetch_anime(
                    {
                        "filter[has]": "resources",
                        "filter[site]": site,
                        "filter[external_id]": str(ext_id),
                    },
                    match_method=site,
                )
                if result is not None:
                    break

        if result is None and clean_title:
            result = await _fetch_anime({"q": clean_title}, match_method="title")

        _cache_set(cache_key, result)
        return result
