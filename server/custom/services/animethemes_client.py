"""AnimeThemes.moe REST API v1 client with Jikan v4 & MyAnimeList direct fallbacks."""
from __future__ import annotations

import asyncio
import re
import time
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup
import httpx

import arm_client
import bangumi_client
import models
import tmdb_client
from services import id_mapping_cache
from services.proxy import get_proxy_url, make_client

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

API_BASE = "https://api.animethemes.moe/anime"
JIKAN_BASE = "https://api.jikan.moe/v4"
MAL_BASE = "https://myanimelist.net"
ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"
INCLUDE_PARAM = "animethemes.animethemeentries,animethemes.song.artists"
HEADERS = {
    "User-Agent": "hamstash-fork/0.1 (personal project)",
    "Accept": "application/json",
}
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ja;q=0.8",
}

ANIMETHEMES_TIMEOUT = 8.0
JIKAN_TIMEOUT = 6.0
MAL_TIMEOUT = 10.0
CACHE_TTL_SECONDS = 600.0  # 10-minute in-memory TTL cache to respect rate limits.
CANDIDATES_CACHE_TTL_SECONDS = 3600.0  # 1-hour TTL cache for resolved search title candidates.
MAX_TITLE_CANDIDATES = 8

_ANILIST_QUERY_BY_ID = (
    "query ($id: Int) { Media(id: $id, type: ANIME) { title { romaji english native } } }"
)
_ANILIST_QUERY_BY_MAL = (
    "query ($idMal: Int) { Media(idMal: $idMal, type: ANIME) { title { romaji english native } } }"
)
_NON_LATIN_RE = re.compile(
    r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    r"\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\uff00-\uffef]"
)
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")
_THEME_SEQ_PREFIX_RE = re.compile(r"^\s*(\d+)\s*:\s*")
_THEME_EPS_SUFFIX_RE = re.compile(r"\s*\(\s*eps?\.?\s*([^)]+?)\s*\)\s*$", re.I)
_THEME_QUOTED_RE = re.compile(r'^["“](.+)["”](?:\s+by\s+(.+))?\s*$', re.I)
_THEME_UNQUOTED_BY_RE = re.compile(r"^(.*)\s+by\s+(.+)$", re.I)

_cache_lock = asyncio.Lock()
_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
_search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_candidates_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_mal_themes_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}

ErrorInfo = tuple[int, str]


class AnimeThemesError(Exception):
    """Domain error raised when all OP/ED providers fail due to network/service errors."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def clear_cache() -> None:
    """Clear all in-memory OP/ED caches (used by tests)."""
    _cache.clear()
    _search_cache.clear()
    _candidates_cache.clear()
    _mal_themes_cache.clear()


def _ttl_get(store: dict[str, tuple[float, Any]], key: str) -> tuple[bool, Any]:
    entry = store.get(key)
    if entry is None:
        return False, None
    expires_at, payload = entry
    if time.monotonic() >= expires_at:
        store.pop(key, None)
        return False, None
    return True, payload


def _ttl_set(
    store: dict[str, tuple[float, Any]],
    key: str,
    payload: Any,
    ttl: float = CACHE_TTL_SECONDS,
) -> None:
    store[key] = (time.monotonic() + ttl, payload)


def _format_http_error(provider: str, status_code: int) -> ErrorInfo:
    if status_code == 503:
        return (503, f"{provider} 服務暫時不可用（HTTP 503）")
    if status_code == 429:
        return (429, f"{provider} 請求頻率過高（HTTP 429）")
    if status_code == 403:
        return (403, f"{provider} 拒絕存取（HTTP 403）")
    if status_code in (502, 504):
        return (status_code, f"{provider} 服務暫時異常（HTTP {status_code}）")
    return (502, f"{provider} 回應錯誤（HTTP {status_code}）")


def _format_exc_error(provider: str, exc: Exception) -> ErrorInfo:
    if isinstance(exc, httpx.TimeoutException):
        return (504, f"{provider} 連線逾時")
    return (502, f"{provider} 連線失敗（{exc.__class__.__name__}）")


def _split_artists(raw_artists: str) -> list[str]:
    """Split artist list on top-level commas, preserving commas inside parentheses."""
    text = raw_artists.strip()
    if not text:
        return []
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "（(":
            depth += 1
            buf.append(ch)
        elif ch in "）)":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_mal_theme_string(
    raw: str,
    theme_type: str,
    fallback_seq: int,
) -> dict[str, Any] | None:
    """Parse canonical MyAnimeList / Jikan OP/ED theme strings into standard theme dicts."""
    text = (raw or "").replace("\xa0", " ").strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        return None

    kind = theme_type.upper()
    seq = fallback_seq
    if m := _THEME_SEQ_PREFIX_RE.match(text):
        seq = int(m.group(1))
        text = text[m.end() :].strip()

    episodes = ""
    if m := _THEME_EPS_SUFFIX_RE.search(text):
        episodes = m.group(1).strip()
        text = text[: m.start()].strip()

    song_title = ""
    artists: list[str] = []

    if m := _THEME_QUOTED_RE.match(text):
        song_title = m.group(1).strip()
        if m.group(2):
            artists = _split_artists(m.group(2))
    elif m := _THEME_UNQUOTED_BY_RE.match(text):
        song_title = m.group(1).strip().strip('"“”')
        artists = _split_artists(m.group(2))
    else:
        song_title = text.strip().strip('"“”')

    if not song_title:
        return None

    label = f"{kind}{seq}"
    return {
        "slug": label,
        "type": kind,
        "sequence": seq,
        "label": label,
        "song_title": song_title,
        "artists": artists,
        "episodes": episodes,
    }


def normalize_jikan_themes_response(
    data: dict[str, Any],
    *,
    mal_id: int,
    anime_name: str | None = None,
    year: int | None = None,
    season: str | None = None,
    match_method: str = "MyAnimeList",
    data_source: str = "jikan",
) -> dict[str, Any]:
    """Normalize Jikan /anime/{id}/themes `data` payload or parsed MAL theme lists."""
    themes_out: list[dict[str, Any]] = []
    for raw_list, kind in (
        (data.get("openings") or [], "OP"),
        (data.get("endings") or [], "ED"),
    ):
        if not isinstance(raw_list, list):
            continue
        for idx, raw_entry in enumerate(raw_list, start=1):
            if not isinstance(raw_entry, str):
                continue
            parsed = parse_mal_theme_string(raw_entry, kind, idx)
            if parsed is not None:
                themes_out.append(parsed)

    themes_out.sort(key=_theme_sort_key)
    return {
        "anime_name": (anime_name or f"MAL #{mal_id}").strip(),
        "anime_slug": f"mal-{mal_id}",
        "mal_id": mal_id,
        "year": year,
        "season": season,
        "match_method": match_method,
        "data_source": data_source,
        "themes_loaded": True,
        "themes": themes_out,
    }


def _parse_mal_anime_html(html_text: str, mal_id: int) -> dict[str, Any]:
    """Extract anime title and OP/ED theme strings from a myanimelist.net/anime/{id} page."""
    soup = BeautifulSoup(html_text, "html.parser")
    title_el = soup.select_one("h1.title-name")
    anime_name = title_el.get_text(" ", strip=True) if title_el else f"MAL #{mal_id}"

    def _extract_rows(selector: str) -> list[str]:
        container = soup.select_one(selector)
        if container is None:
            return []
        rows: list[str] = []
        for tr in container.select("tr"):
            if tr.select_one(".oped-popup-button") is not None:
                continue
            target_td = None
            for td in tr.select("td"):
                if td.select_one(".theme-song-artist, .theme-song-title, .theme-song-index"):
                    target_td = td
                    break
            if target_td is None:
                for td in tr.select("td"):
                    txt = td.get_text(" ", strip=True)
                    if '"' in txt or "“" in txt:
                        target_td = td
                        break
            if target_td is None:
                continue
            for hidden in target_td.select("input, script, style"):
                hidden.decompose()
            row_text = re.sub(r"\s+", " ", target_td.get_text(" ", strip=True).replace("\xa0", " ")).strip()
            if row_text:
                rows.append(row_text)
        return rows

    openings = _extract_rows("div.theme-songs.opnening, div.theme-songs.opening")
    endings = _extract_rows("div.theme-songs.ending")
    return normalize_jikan_themes_response(
        {"openings": openings, "endings": endings},
        mal_id=mal_id,
        anime_name=anime_name,
        match_method="MyAnimeList",
        data_source="mal",
    )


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


def _format_theme_label(theme_type: str, sequence: int | None, slug: str) -> str:
    if theme_type and sequence:
        return f"{theme_type}{sequence}"
    if slug:
        tail = slug.rsplit("-", 1)[-1]
        if tail.upper().startswith(("OP", "ED", "IN")) and len(tail) <= 8:
            return tail.upper()
    return slug or theme_type or "THEME"


def _normalize_single_anime(entry: dict[str, Any], match_method: str) -> dict[str, Any]:
    """Normalize one AnimeThemes API v1 anime object into read-only song metadata."""
    themes_out: list[dict[str, Any]] = []
    raw_themes = entry.get("animethemes") or []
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

        ep_parts: list[str] = []
        seen_eps: set[str] = set()
        for theme_entry in theme.get("animethemeentries") or []:
            if not isinstance(theme_entry, dict):
                continue
            ep_text = str(theme_entry.get("episodes") or "").strip()
            if ep_text and ep_text not in seen_eps:
                seen_eps.add(ep_text)
                ep_parts.append(ep_text)

        slug = str(theme.get("slug") or "")
        theme_type = str(theme.get("type") or "").upper()
        sequence = _to_int(theme.get("sequence"))
        themes_out.append({
            "slug": slug,
            "type": theme_type,
            "sequence": sequence,
            "label": _format_theme_label(theme_type, sequence, slug),
            "song_title": str(song.get("title") or ""),
            "artists": artists,
            "episodes": ", ".join(ep_parts),
        })

    themes_out.sort(key=_theme_sort_key)

    season_raw = entry.get("season")
    season = str(season_raw).strip() or None if isinstance(season_raw, str) else None

    return {
        "anime_name": str(entry.get("name") or ""),
        "anime_slug": str(entry.get("slug") or ""),
        "mal_id": None,
        "year": _to_int(entry.get("year")),
        "season": season,
        "match_method": match_method,
        "data_source": "animethemes",
        "themes_loaded": True,
        "themes": themes_out,
    }


def normalize_anime_response(payload: dict[str, Any], match_method: str) -> dict[str, Any] | None:
    """Normalize an AnimeThemes API v1 /anime response payload into read-only song metadata."""
    anime_list = payload.get("anime") if isinstance(payload, dict) else None
    if not isinstance(anime_list, list) or not anime_list:
        return None

    first = anime_list[0]
    if not isinstance(first, dict):
        return None

    return _normalize_single_anime(first, match_method)


def _extract_infobox_values(raw: Any) -> list[str]:
    if isinstance(raw, str):
        text = raw.strip()
        return [text] if text else []
    if isinstance(raw, list):
        values: list[str] = []
        for item in raw:
            val = item.get("v") if isinstance(item, dict) else item
            if isinstance(val, str):
                text = val.strip()
                if text:
                    values.append(text)
        return values
    return []


def _is_latin_only(text: str) -> bool:
    return bool(_HAS_LATIN_RE.search(text)) and not _NON_LATIN_RE.search(text)


async def resolve_title_candidates(
    db: Session | None = None,
    bgm_id: int | None = None,
    fallback_title: str | None = None,
) -> list[dict[str, str]]:
    """Resolve deduplicated search title candidates from AniList, TMDB, Bangumi, and fallback."""
    clean_fallback = (fallback_title or "").strip()

    tmdb_id: int | None = None
    tmdb_kind = "tv"
    if db is not None and bgm_id:
        try:
            meta = db.query(models.AnimeMetaCache).filter_by(bgm_id=bgm_id).first()
            if meta is not None and meta.tmdb_id:
                tmdb_id = _to_int(meta.tmdb_id)
                tmdb_kind = "movie" if (meta.media_type or "").lower() == "movie" else "tv"
        except Exception as exc:
            print(f"[ANIMETHEMES] AnimeMetaCache read failed bgm_id={bgm_id}: {exc}")

    cache_key = f"bgm:{bgm_id or 0}|tmdb:{tmdb_kind}:{tmdb_id or 0}|fb:{clean_fallback.lower()}"
    hit, cached = _ttl_get(_candidates_cache, cache_key)
    if hit:
        return cached

    async with _cache_lock:
        hit, cached = _ttl_get(_candidates_cache, cache_key)
        if hit:
            return cached

        candidates: list[dict[str, str]] = []
        seen: set[str] = set()

        def _add(raw_query: Any, label: str, source: str) -> None:
            if len(candidates) >= MAX_TITLE_CANDIDATES or not isinstance(raw_query, str):
                return
            text = raw_query.strip()
            if not text:
                return
            key = text.casefold()
            if key in seen:
                return
            seen.add(key)
            candidates.append({"query": text, "label": label, "source": source})

        # 1. AniList GraphQL (english + romaji)
        if bgm_id:
            try:
                ext_ids = await resolve_external_ids(bgm_id)
                anilist_id = ext_ids.get("anilist_id")
                mal_id = ext_ids.get("mal_id")
                gql_body = None
                if anilist_id:
                    gql_body = {"query": _ANILIST_QUERY_BY_ID, "variables": {"id": anilist_id}}
                elif mal_id:
                    gql_body = {"query": _ANILIST_QUERY_BY_MAL, "variables": {"idMal": mal_id}}

                if gql_body is not None:
                    async with make_client(get_proxy_url(), timeout=10.0) as client:
                        resp = await client.post(ANILIST_GRAPHQL_URL, json=gql_body, headers=HEADERS)
                        resp.raise_for_status()
                        payload = resp.json()
                    media = ((payload.get("data") or {}).get("Media") or {}) if isinstance(payload, dict) else {}
                    title_obj = media.get("title") or {} if isinstance(media, dict) else {}
                    _add(title_obj.get("english"), "英文", "anilist_en")
                    _add(title_obj.get("romaji"), "羅馬音", "anilist_romaji")
            except Exception as exc:
                print(f"[ANIMETHEMES] AniList title lookup failed bgm_id={bgm_id}: {exc}")

        # 2. TMDB en-US title
        if tmdb_id:
            try:
                url = f"{tmdb_client.BASE_URL}/{tmdb_kind}/{tmdb_id}"
                params = {
                    "api_key": tmdb_client.get_tmdb_api_key(),
                    "language": "en-US",
                }
                async with make_client(get_proxy_url(), timeout=10.0) as client:
                    resp = await client.get(url, params=params, headers=HEADERS)
                    resp.raise_for_status()
                    payload = resp.json()
                if isinstance(payload, dict):
                    _add(payload.get("name") or payload.get("title"), "英文", "tmdb_en")
            except Exception as exc:
                print(f"[ANIMETHEMES] TMDB en-US title lookup failed tmdb_id={tmdb_id}: {exc}")

        # 3. Bangumi infobox English / Latin aliases + native name
        if bgm_id:
            try:
                detail = await bangumi_client.get_subject_detail(bgm_id)
                if isinstance(detail, dict):
                    english_names: list[str] = []
                    latin_aliases: list[str] = []
                    for item in detail.get("infobox") or []:
                        if not isinstance(item, dict):
                            continue
                        key = str(item.get("key") or "").strip()
                        if key in ("英文名", "English"):
                            english_names.extend(_extract_infobox_values(item.get("value")))
                        elif key in ("别名", "別名"):
                            latin_aliases.extend(
                                val for val in _extract_infobox_values(item.get("value")) if _is_latin_only(val)
                            )
                    for name in english_names:
                        _add(name, "英文", "bangumi_en")
                    for alias in latin_aliases:
                        _add(alias, "英文", "bangumi_en")
                    _add(detail.get("name"), "原名", "bangumi_native")
            except Exception as exc:
                print(f"[ANIMETHEMES] Bangumi title lookup failed bgm_id={bgm_id}: {exc}")

        # 4. Fallback title
        _add(clean_fallback, "原名", "fallback")

        _ttl_set(_candidates_cache, cache_key, candidates, CANDIDATES_CACHE_TTL_SECONDS)
        return candidates


async def _fetch_anime_payload(
    params: dict[str, str],
    label: str,
) -> tuple[dict[str, Any] | None, ErrorInfo | None]:
    query = {**params, "include": INCLUDE_PARAM}
    last_error: ErrorInfo | None = None
    for attempt in range(2):
        try:
            async with make_client(get_proxy_url(), follow_redirects=True, timeout=ANIMETHEMES_TIMEOUT) as client:
                resp = await client.get(API_BASE, params=query, headers=HEADERS)
            if resp.status_code == 404:
                return {"anime": []}, None
            if resp.status_code in (429, 502, 503):
                last_error = _format_http_error("AnimeThemes.moe", resp.status_code)
                if attempt == 0:
                    await asyncio.sleep(0.8 if resp.status_code == 429 else 0.4)
                    continue
                print(f"[ANIMETHEMES] API query failed ({label}): {last_error[1]}")
                return None, last_error
            if resp.status_code >= 400:
                err = _format_http_error("AnimeThemes.moe", resp.status_code)
                print(f"[ANIMETHEMES] API query failed ({label}): {err[1]}")
                return None, err
            data = resp.json()
            return (data if isinstance(data, dict) else {"anime": []}), None
        except (httpx.HTTPError, ValueError) as exc:
            last_error = _format_exc_error("AnimeThemes.moe", exc)
            print(f"[ANIMETHEMES] API query failed ({label}): {exc}")
            return None, last_error
    return None, last_error


async def _fetch_anime(
    params: dict[str, str],
    match_method: str,
) -> tuple[dict[str, Any] | None, ErrorInfo | None]:
    data, err = await _fetch_anime_payload(params, match_method)
    if err is not None or data is None:
        return None, err
    return normalize_anime_response(data, match_method), None


async def _fetch_jikan_themes(
    mal_id: int,
    *,
    anime_name: str | None = None,
    year: int | None = None,
    season: str | None = None,
) -> tuple[dict[str, Any] | None, ErrorInfo | None]:
    cache_key = f"jikan:{mal_id}"
    hit, cached = _ttl_get(_mal_themes_cache, cache_key)
    if hit:
        return cached, None

    url = f"{JIKAN_BASE}/anime/{mal_id}/themes"
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=JIKAN_TIMEOUT) as client:
            resp = await client.get(url, headers=HEADERS)
        if resp.status_code == 404:
            return None, None
        if resp.status_code >= 400:
            err = _format_http_error("Jikan (MyAnimeList)", resp.status_code)
            print(f"[ANIMETHEMES] Jikan themes failed mal_id={mal_id}: {err[1]}")
            return None, err
        payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        err = _format_exc_error("Jikan (MyAnimeList)", exc)
        print(f"[ANIMETHEMES] Jikan themes failed mal_id={mal_id}: {exc}")
        return None, err

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None, None
    normalized = normalize_jikan_themes_response(
        data,
        mal_id=mal_id,
        anime_name=anime_name,
        year=year,
        season=season,
        match_method="Jikan",
        data_source="jikan",
    )
    _ttl_set(_mal_themes_cache, cache_key, normalized, CACHE_TTL_SECONDS)
    return normalized, None


async def _search_jikan_anime(
    query: str,
    limit: int = 6,
) -> tuple[list[dict[str, Any]] | None, ErrorInfo | None]:
    url = f"{JIKAN_BASE}/anime"
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=JIKAN_TIMEOUT) as client:
            resp = await client.get(url, params={"q": query, "limit": str(limit)}, headers=HEADERS)
        if resp.status_code == 404:
            return [], None
        if resp.status_code >= 400:
            err = _format_http_error("Jikan (MyAnimeList)", resp.status_code)
            print(f"[ANIMETHEMES] Jikan search failed q={query!r}: {err[1]}")
            return None, err
        payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        err = _format_exc_error("Jikan (MyAnimeList)", exc)
        print(f"[ANIMETHEMES] Jikan search failed q={query!r}: {exc}")
        return None, err

    raw_items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        return [], None

    items: list[dict[str, Any]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        mal_id = _to_int(entry.get("mal_id"))
        if not mal_id:
            continue
        season_raw = entry.get("season")
        season = season_raw.strip().capitalize() or None if isinstance(season_raw, str) else None
        items.append({
            "anime_name": str(entry.get("title") or f"MAL #{mal_id}"),
            "anime_slug": f"mal-{mal_id}",
            "mal_id": mal_id,
            "year": _to_int(entry.get("year")),
            "season": season,
            "match_method": "search",
            "data_source": "jikan",
            "themes_loaded": False,
            "themes": [],
        })

    if items:
        first = items[0]
        first_themes, _ = await _fetch_jikan_themes(
            first["mal_id"],
            anime_name=first["anime_name"],
            year=first["year"],
            season=first["season"],
        )
        if first_themes is not None:
            items[0] = {**first_themes, "match_method": "search"}

    return items, None


async def _fetch_mal_page_themes(
    mal_id: int,
    *,
    anime_name: str | None = None,
    year: int | None = None,
    season: str | None = None,
) -> tuple[dict[str, Any] | None, ErrorInfo | None]:
    cache_key = f"mal:{mal_id}"
    hit, cached = _ttl_get(_mal_themes_cache, cache_key)
    if hit:
        return cached, None

    url = f"{MAL_BASE}/anime/{mal_id}"
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=MAL_TIMEOUT) as client:
            resp = await client.get(url, headers=BROWSER_HEADERS)
        if resp.status_code == 404:
            return None, None
        if resp.status_code >= 400:
            err = _format_http_error("MyAnimeList", resp.status_code)
            print(f"[ANIMETHEMES] MAL page failed mal_id={mal_id}: {err[1]}")
            return None, err
        parsed = _parse_mal_anime_html(resp.text, mal_id)
    except (httpx.HTTPError, ValueError) as exc:
        err = _format_exc_error("MyAnimeList", exc)
        print(f"[ANIMETHEMES] MAL page failed mal_id={mal_id}: {exc}")
        return None, err

    if anime_name and parsed.get("anime_name", "").startswith("MAL #"):
        parsed["anime_name"] = anime_name
    if year is not None:
        parsed["year"] = year
    if season:
        parsed["season"] = season

    _ttl_set(_mal_themes_cache, cache_key, parsed, CACHE_TTL_SECONDS)
    return parsed, None


async def _search_mal_prefix(
    query: str,
    limit: int = 6,
) -> tuple[list[dict[str, Any]] | None, ErrorInfo | None]:
    url = f"{MAL_BASE}/search/prefix.json"
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=MAL_TIMEOUT) as client:
            resp = await client.get(
                url,
                params={"type": "anime", "keyword": query, "v": "1"},
                headers=BROWSER_HEADERS,
            )
        if resp.status_code == 404:
            return [], None
        if resp.status_code >= 400:
            err = _format_http_error("MyAnimeList", resp.status_code)
            print(f"[ANIMETHEMES] MAL search failed q={query!r}: {err[1]}")
            return None, err
        payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        err = _format_exc_error("MyAnimeList", exc)
        print(f"[ANIMETHEMES] MAL search failed q={query!r}: {exc}")
        return None, err

    items: list[dict[str, Any]] = []
    categories = payload.get("categories") if isinstance(payload, dict) else None
    if isinstance(categories, list):
        for cat in categories:
            if not isinstance(cat, dict) or cat.get("type") != "anime":
                continue
            for entry in cat.get("items") or []:
                if not isinstance(entry, dict):
                    continue
                mal_id = _to_int(entry.get("id"))
                if not mal_id:
                    continue
                ep_payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
                items.append({
                    "anime_name": str(entry.get("name") or f"MAL #{mal_id}"),
                    "anime_slug": f"mal-{mal_id}",
                    "mal_id": mal_id,
                    "year": _to_int(ep_payload.get("start_year")),
                    "season": None,
                    "match_method": "search",
                    "data_source": "mal",
                    "themes_loaded": False,
                    "themes": [],
                })
                if len(items) >= limit:
                    break
            break

    if items:
        first = items[0]
        first_themes, _ = await _fetch_mal_page_themes(
            first["mal_id"],
            anime_name=first["anime_name"],
            year=first["year"],
        )
        if first_themes is not None:
            items[0] = {**first_themes, "match_method": "search"}

    return items, None


def _raise_combined_error(errors: list[ErrorInfo]) -> None:
    primary_status = errors[0][0]
    unique_msgs: list[str] = []
    for _, msg in errors:
        if msg not in unique_msgs:
            unique_msgs.append(msg)
    raise AnimeThemesError(primary_status, "；".join(unique_msgs))


async def search_anime_themes(query: str) -> list[dict[str, Any]]:
    """Search AnimeThemes with automatic fallback to Jikan v4 and MyAnimeList direct."""
    clean_query = (query or "").strip()
    if not clean_query:
        return []

    cache_key = clean_query.lower()
    hit, cached = _ttl_get(_search_cache, cache_key)
    if hit:
        return cached

    async with _cache_lock:
        hit, cached = _ttl_get(_search_cache, cache_key)
        if hit:
            return cached

        errors: list[ErrorInfo] = []
        any_healthy = False

        # 1. Primary: AnimeThemes.moe
        payload, at_err = await _fetch_anime_payload({"q": clean_query}, "search")
        if at_err is not None:
            errors.append(at_err)
        elif payload is not None:
            any_healthy = True
            anime_list = payload.get("anime")
            items: list[dict[str, Any]] = []
            if isinstance(anime_list, list):
                for entry in anime_list:
                    if isinstance(entry, dict):
                        items.append(_normalize_single_anime(entry, match_method="search"))
            if items:
                _ttl_set(_search_cache, cache_key, items, CACHE_TTL_SECONDS)
                return items

        # 2. Fallback: Jikan API v4
        jikan_items, jikan_err = await _search_jikan_anime(clean_query, limit=6)
        if jikan_err is not None:
            errors.append(jikan_err)
        elif jikan_items is not None:
            any_healthy = True
            if jikan_items:
                _ttl_set(_search_cache, cache_key, jikan_items, CACHE_TTL_SECONDS)
                return jikan_items

        # 3. Fallback: MyAnimeList direct when Jikan errored or AnimeThemes errored and Jikan returned empty
        if jikan_err is not None or (at_err is not None and not jikan_items):
            mal_items, mal_err = await _search_mal_prefix(clean_query, limit=6)
            if mal_err is not None:
                errors.append(mal_err)
            elif mal_items is not None:
                any_healthy = True
                if mal_items:
                    _ttl_set(_search_cache, cache_key, mal_items, CACHE_TTL_SECONDS)
                    return mal_items

        if errors and not any_healthy:
            _raise_combined_error(errors)

        _ttl_set(_search_cache, cache_key, [], CACHE_TTL_SECONDS)
        return []


async def lookup_anime_themes(
    bgm_id: int | None = None,
    title: str | None = None,
    mal_id: int | None = None,
) -> dict[str, Any] | None:
    """Look up OP/ED themes via AnimeThemes, automatically falling back to Jikan v4 and MAL."""
    clean_title = (title or "").strip()
    explicit_mal_id = _to_int(mal_id)
    cache_key = f"bgm:{bgm_id or 0}|mal:{explicit_mal_id or 0}|title:{clean_title.lower()}"

    hit, cached = _ttl_get(_cache, cache_key)
    if hit:
        return cached

    async with _cache_lock:
        hit, cached = _ttl_get(_cache, cache_key)
        if hit:
            return cached

        errors: list[ErrorInfo] = []
        any_healthy = False
        result: dict[str, Any] | None = None

        ext_ids: dict[str, int | None] = {"mal_id": explicit_mal_id, "anilist_id": None, "anidb_id": None}
        if bgm_id and not explicit_mal_id:
            ext_ids = await resolve_external_ids(bgm_id)
        resolved_mal_id = explicit_mal_id or ext_ids.get("mal_id")

        # 1. Primary: AnimeThemes.moe (short-circuit immediately on service error)
        at_failed = False
        site_attempts = (
            ("MyAnimeList", resolved_mal_id),
            ("AniList", ext_ids.get("anilist_id")),
            ("AniDB", ext_ids.get("anidb_id")),
        )
        for site, ext_id in site_attempts:
            if not ext_id:
                continue
            item, at_err = await _fetch_anime(
                {
                    "filter[has]": "resources",
                    "filter[site]": site,
                    "filter[external_id]": str(ext_id),
                },
                match_method=site,
            )
            if at_err is not None:
                errors.append(at_err)
                at_failed = True
                break
            any_healthy = True
            if item is not None:
                result = item
                break

        if result is None and not at_failed and clean_title:
            item, at_err = await _fetch_anime({"q": clean_title}, match_method="title")
            if at_err is not None:
                errors.append(at_err)
            else:
                any_healthy = True
                result = item

        # 2. Fallback: Jikan API v4
        jikan_failed = False
        if result is None:
            if resolved_mal_id:
                item, jikan_err = await _fetch_jikan_themes(resolved_mal_id, anime_name=clean_title or None)
                if jikan_err is not None:
                    errors.append(jikan_err)
                    jikan_failed = True
                else:
                    any_healthy = True
                    if item is not None and item.get("themes"):
                        result = item
            elif clean_title:
                j_items, jikan_err = await _search_jikan_anime(clean_title, limit=1)
                if jikan_err is not None:
                    errors.append(jikan_err)
                    jikan_failed = True
                elif j_items is not None:
                    any_healthy = True
                    if j_items and j_items[0].get("themes"):
                        result = j_items[0]

        # 3. Fallback: MyAnimeList direct when Jikan failed or AnimeThemes failed with no Jikan hit
        if result is None and (jikan_failed or at_failed):
            if resolved_mal_id:
                item, mal_err = await _fetch_mal_page_themes(resolved_mal_id, anime_name=clean_title or None)
                if mal_err is not None:
                    errors.append(mal_err)
                else:
                    any_healthy = True
                    if item is not None and item.get("themes"):
                        result = item
            elif clean_title:
                m_items, mal_err = await _search_mal_prefix(clean_title, limit=1)
                if mal_err is not None:
                    errors.append(mal_err)
                elif m_items is not None:
                    any_healthy = True
                    if m_items and m_items[0].get("themes"):
                        result = m_items[0]

        if result is None and errors and not any_healthy:
            _raise_combined_error(errors)

        _ttl_set(_cache, cache_key, result, CACHE_TTL_SECONDS)
        return result
