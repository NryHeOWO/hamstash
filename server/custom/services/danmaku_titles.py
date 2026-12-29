"""Taiwan official title resolution for Bahamut AniGamer danmaku search."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

import arm_client
import bangumi_client
import models
from services import id_mapping_cache
from services.proxy import get_proxy_url, make_client
import tmdb_client

CACHE_TTL_SECONDS = 3600.0

_cache_lock = asyncio.Lock()
_cache: dict[tuple[int | None, str], tuple[float, dict[str, Any]]] = {}

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_SNAPSHOT_TMDB_RE = re.compile(r"^(tv|movie)/(\d+)", re.I)
_TRAILING_PUNCT_RE = re.compile(r"[？?!！。·・\s]+$")
_SUBTITLE_SEP_RE = re.compile(r"[～~：]|\s+[-－—―–]\s+")
_TW_ALIAS_KEY_RE = re.compile(r"(台|臺|繁|港|巴哈|木棉花|羚邦|曼迪|\btw\b|\bhk\b|\bcht\b)", re.I)
_TILDE_RE = re.compile(r"[～~]")

_MAX_CANDIDATES = 8


def _to_trad(text: str) -> str:
    # Lazy import avoids circular import with danmaku_bahamut.
    from custom.services.danmaku_bahamut import simplified_to_traditional

    return simplified_to_traditional(text)


def clear_cache() -> None:
    """Clear the in-memory Taiwan title cache (used by tests)."""
    _cache.clear()


def strip_subtitle(title: str) -> str:
    """Extract the main title before common subtitle delimiters while preserving short prefixes like 'Re:'."""
    cleaned = " ".join((title or "").split())
    if not cleaned:
        return ""

    cut_positions: list[int] = []
    if m := _SUBTITLE_SEP_RE.search(cleaned):
        cut_positions.append(m.start())

    colon_idx = cleaned.find(":")
    if colon_idx != -1:
        prefix_non_space = len(re.sub(r"\s+", "", cleaned[:colon_idx]))
        if prefix_non_space >= 3:
            cut_positions.append(colon_idx)

    if not cut_positions:
        return ""

    head = cleaned[: min(cut_positions)]
    head = _TRAILING_PUNCT_RE.sub("", head).strip()
    if len(head) < 2 or head == cleaned:
        return ""
    return head


def expand_title_variants(title: str) -> list[str]:
    """Return deduplicated [full_title, stripped_subtitle_title] variants."""
    cleaned = " ".join((title or "").split())
    if not cleaned:
        return []
    variants = [cleaned]
    stripped = strip_subtitle(cleaned)
    if stripped and len(stripped) >= 2 and stripped not in variants:
        variants.append(stripped)
    return variants


def _is_usable_zh_title(text: str, original_text: str = "") -> bool:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return False
    if not _HAN_RE.search(cleaned):
        return False
    if original_text and cleaned.casefold() == " ".join(original_text.split()).casefold():
        if _KANA_RE.search(cleaned):
            return False
    return True


def _parse_tmdb_ref(raw: Any) -> tuple[str, int] | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return ("tv", raw) if raw > 0 else None
    text = str(raw).strip()
    if not text:
        return None
    if m := _SNAPSHOT_TMDB_RE.match(text):
        return (m.group(1).lower(), int(m.group(2)))
    if text.isdigit():
        val = int(text)
        return ("tv", val) if val > 0 else None
    return None


def _to_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = int(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


async def _resolve_tmdb_target(db: Session | None, bgm_id: int) -> tuple[str, int] | None:
    if db is not None:
        try:
            row = db.query(models.AnimeMetaCache).filter_by(bgm_id=bgm_id).first()
            if row and row.tmdb_id:
                kind = "movie" if (row.media_type or "").lower() == "movie" else "tv"
                return (kind, int(row.tmdb_id))
        except Exception:
            pass

    snapshot_entry = await id_mapping_cache.lookup(bgm_id)
    parsed_snapshot = _parse_tmdb_ref(snapshot_entry.get("tmdb_id")) if snapshot_entry else None
    anidb_id = _to_int(snapshot_entry.get("anidb_id")) if snapshot_entry else None
    mal_id = _to_int(snapshot_entry.get("mal_id") or snapshot_entry.get("myanimelist_id")) if snapshot_entry else None

    arm_result = None
    try:
        if anidb_id:
            arm_result = await arm_client.query_by_anidb(anidb_id)
        elif mal_id:
            arm_result = await arm_client.query_by_mal(mal_id)
    except Exception:
        arm_result = None

    if arm_result and _to_int(arm_result.get("themoviedb")):
        kind = "movie" if (arm_result.get("media") or "").upper() == "MOVIE" else "tv"
        return (kind, int(arm_result["themoviedb"]))

    return parsed_snapshot


async def _fetch_tmdb_zh_tw(media_type: str, tmdb_id: int) -> list[dict[str, str]]:
    """Fetch primary zh-TW title and TW/HK alternative titles from TMDB."""
    api_key = tmdb_client.get_tmdb_api_key()
    if not api_key:
        return []

    attempts = [media_type, "movie" if media_type == "tv" else "tv"]
    data: dict[str, Any] | None = None
    used_kind = media_type
    try:
        async with make_client(get_proxy_url(), follow_redirects=True, timeout=12.0) as client:
            for kind in attempts:
                resp = await client.get(
                    f"{tmdb_client.BASE_URL}/{kind}/{tmdb_id}",
                    params={
                        "api_key": api_key,
                        "language": "zh-TW",
                        "append_to_response": "alternative_titles",
                    },
                    headers=tmdb_client.HEADERS,
                )
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, dict):
                    data = payload
                    used_kind = kind
                    break
    except (httpx.HTTPError, ValueError):
        return []

    if not data:
        return []

    out: list[dict[str, str]] = []
    primary = str(data.get("name" if used_kind == "tv" else "title") or "").strip()
    original = str(data.get("original_name" if used_kind == "tv" else "original_title") or "").strip()
    if _is_usable_zh_title(primary, original):
        out.append({"query": primary, "label": "TMDB 台灣譯名", "source": "tmdb_tw"})

    alt_root = data.get("alternative_titles") or {}
    alt_items = alt_root.get("results" if used_kind == "tv" else "titles") or []
    for region in ("TW", "HK"):
        for entry in alt_items:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("iso_3166_1") or "").upper() != region:
                continue
            alt_title = str(entry.get("title") or "").strip()
            if _is_usable_zh_title(alt_title, original):
                label = "TMDB 台灣別名" if region == "TW" else "TMDB 香港別名"
                out.append({"query": alt_title, "label": label, "source": "tmdb_alt"})
    return out


def _extract_bangumi_aliases(subject: dict[str, Any], fallback_title: str) -> tuple[list[dict[str, str]], str]:
    """Extract TW/Traditional aliases and general Chinese aliases from Bangumi infobox."""
    name_cn = str(subject.get("name_cn") or "").strip()
    skip_cf = {
        s.casefold()
        for s in (name_cn, fallback_title)
        if s and s.strip()
    }

    tw_items: list[dict[str, str]] = []
    general_items: list[dict[str, str]] = []

    infobox = subject.get("infobox") or []
    if not isinstance(infobox, list):
        return ([], name_cn)

    for entry in infobox:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip()
        if key not in ("别名", "別名"):
            continue
        val = entry.get("value")
        rows: list[tuple[str, str]] = []
        if isinstance(val, str):
            rows.append(("", val))
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    rows.append((str(item.get("k") or "").strip(), str(item.get("v") or "").strip()))
                elif isinstance(item, str):
                    rows.append(("", item))

        for k_text, v_text in rows:
            cleaned = " ".join(v_text.split())
            if not cleaned or not _HAN_RE.search(cleaned):
                continue
            if _KANA_RE.search(cleaned):
                continue
            trad = _to_trad(cleaned)
            if k_text and _TW_ALIAS_KEY_RE.search(k_text):
                tw_items.append({"query": trad, "label": "Bangumi 台灣別名", "source": "bangumi_tw"})
            elif cleaned.casefold() not in skip_cf and trad.casefold() not in skip_cf:
                general_items.append({"query": trad, "label": "Bangumi 別名", "source": "bangumi_alias"})

    return (tw_items + general_items, name_cn)


def _assemble_candidates(raw_items: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    """Deduplicate candidates, insert trimmed subtitle variants, and select preferred query."""
    candidates: list[dict[str, str]] = []
    seen_cf: set[str] = set()

    def _add(query: str, label: str, source: str) -> None:
        cleaned = " ".join((query or "").split())
        if not cleaned:
            return
        cf = cleaned.casefold()
        if cf in seen_cf or len(candidates) >= _MAX_CANDIDATES:
            return
        seen_cf.add(cf)
        candidates.append({"query": cleaned, "label": label, "source": source})

    for item in raw_items:
        q = " ".join((item.get("query") or "").split())
        src = item.get("source") or "s2t"
        lbl = item.get("label") or "候選譯名"
        if not q:
            continue
        _add(q, lbl, src)
        trimmed = strip_subtitle(q)
        if trimmed and len(trimmed) >= 2:
            _add(trimmed, "精簡譯名", "trimmed")
        if len(candidates) >= _MAX_CANDIDATES:
            break

    if not candidates:
        return ("", [])

    first = candidates[0]
    preferred = first["query"]
    if first["source"] in ("tmdb_tw", "bangumi_tw") and _TILDE_RE.search(first["query"]):
        trimmed_first = strip_subtitle(first["query"])
        if len(trimmed_first) >= 3:
            preferred = trimmed_first

    return (preferred, candidates)


async def resolve_taiwan_title_candidates(
    db: Session | None,
    bgm_id: int | None,
    fallback_title: str | None,
) -> dict[str, Any]:
    """Resolve Taiwan title candidates with priority: TMDB zh-TW -> Bangumi alias -> S2T fallback."""
    clean_fallback = " ".join((fallback_title or "").split())
    cache_key = (bgm_id, clean_fallback.casefold())
    now = time.monotonic()

    cached = _cache.get(cache_key)
    if cached and now < cached[0]:
        return cached[1]

    async with _cache_lock:
        now = time.monotonic()
        cached = _cache.get(cache_key)
        if cached and now < cached[0]:
            return cached[1]

        collected: list[dict[str, str]] = []
        resolved_tmdb_id: int | None = None

        # Priority 1: TMDB zh-TW
        if bgm_id:
            try:
                tmdb_target = await _resolve_tmdb_target(db, bgm_id)
                if tmdb_target:
                    media_type, resolved_tmdb_id = tmdb_target
                    tmdb_titles = await _fetch_tmdb_zh_tw(media_type, resolved_tmdb_id)
                    collected.extend(tmdb_titles)
            except Exception:
                pass

        # Priority 2: Bangumi Subject API infobox aliases
        bgm_name_cn = ""
        if bgm_id:
            try:
                subject = await bangumi_client.get_subject_detail(bgm_id)
                if isinstance(subject, dict):
                    bgm_aliases, bgm_name_cn = _extract_bangumi_aliases(subject, clean_fallback)
                    collected.extend(bgm_aliases)
            except Exception:
                pass

        # Priority 3: S2T fallback
        if clean_fallback:
            collected.append({"query": _to_trad(clean_fallback), "label": "簡轉繁", "source": "s2t"})
        if bgm_name_cn and bgm_name_cn.casefold() != clean_fallback.casefold():
            collected.append({"query": _to_trad(bgm_name_cn), "label": "簡轉繁", "source": "s2t"})

        preferred_query, candidates = _assemble_candidates(collected)
        result = {
            "taiwan_title": preferred_query or _to_trad(clean_fallback),
            "candidates": candidates,
            "tmdb_id": resolved_tmdb_id,
        }
        _cache[cache_key] = (time.monotonic() + CACHE_TTL_SECONDS, result)
        return result
