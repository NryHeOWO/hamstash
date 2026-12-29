"""Read-only aggregation service for the custom Home Statistics Dashboard.

Strictly performs read-only SQLAlchemy queries against existing tables with
zero database writes and zero filesystem I/O.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Any

from sqlalchemy.orm import Session

import models
from services import library_inventory
from services.subtitles import episode_number

_TREND_DAYS = 30
_RECENT_WATCHED_LIMIT = 5
_CONTINUE_WATCHING_LIMIT = 8
_TOP_LIST_LIMIT = 10
_RSS_WINDOW_DAYS = 7
_SEASON_EP_LABEL_RE = re.compile(r"S\d{1,3}E\d{1,4}(?:\.\d+)?", re.IGNORECASE)
_SEASON_NUM_RE = re.compile(r"^season\s*(\d+)\b", re.IGNORECASE)
_MOVIE_OVA_BUCKET_RE = re.compile(r"剧场版|劇場版|movie|\bova\b", re.IGNORECASE)
_SPECIAL_BUCKET_RE = re.compile(r"specials?|others?|\bsp\b", re.IGNORECASE)


def _to_local_date(value: datetime | None) -> date | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone().date()
    return value.date()


def _to_sortable_ts(value: datetime | None) -> float:
    if value is None:
        return 0.0
    if value.tzinfo is not None:
        return value.timestamp()
    return value.replace(tzinfo=timezone.utc).timestamp()


def _to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _to_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    normalized = raw.replace("，", ",")
    return [part.strip() for part in normalized.split(",") if part.strip()]


def _top_counts(counter: Counter[str], limit: int = _TOP_LIST_LIMIT) -> list[dict[str, Any]]:
    ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0].casefold()))
    return [{"name": name, "count": count} for name, count in ranked[:limit]]


def _compute_streak_days(active_dates: set[date], today: date) -> int:
    if today in active_dates:
        cursor = today
    elif (today - timedelta(days=1)) in active_dates:
        cursor = today - timedelta(days=1)
    else:
        return 0

    streak = 0
    while cursor in active_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _safe_rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 1)


def _safe_episode_number(filename: str) -> float | None:
    if not filename:
        return None
    try:
        value = episode_number(Path(filename).stem)
    except ValueError:
        return None
    return float(value) if value is not None else None


def _season_from_rel_path(rel_path: str | None) -> str | None:
    if not rel_path:
        return None
    parts = [part for part in rel_path.replace("\\", "/").split("/") if part]
    if len(parts) >= 3:
        return parts[1]
    if len(parts) == 2:
        return "剧场版/OVA" if _MOVIE_OVA_BUCKET_RE.search(parts[1]) else "Season 01"
    return None


def _season_sort_key(season_name: str | None) -> tuple[int, int, str]:
    if not season_name:
        return (4, 0, "")
    clean = season_name.strip()
    cf = clean.casefold()
    match = _SEASON_NUM_RE.match(clean)
    if match:
        num = int(match.group(1))
        return (0, num, cf) if num >= 1 else (3, 0, cf)
    if _SPECIAL_BUCKET_RE.search(clean):
        return (3, 0, cf)
    if _MOVIE_OVA_BUCKET_RE.search(clean):
        return (2, 0, cf)
    return (1, 0, cf)


def _format_episode_label(filename: str) -> str:
    match = _SEASON_EP_LABEL_RE.search(filename)
    if match:
        return match.group(0).upper()
    ep_num = _safe_episode_number(filename)
    if ep_num is not None:
        return f"第{int(ep_num)}話" if ep_num.is_integer() else f"第{ep_num:g}話"
    return filename


def _find_next_unwatched(
    entries: list[tuple[tuple[tuple[int, int, str], float, str, str], int, str | None, str, str]],
    watched_names: set[str],
    anchor_filename: str | None,
) -> tuple[tuple[tuple[int, int, str], float, str, str], int, str | None, str, str] | None:
    if not entries:
        return None
    anchor_idx = (
        next((i for i, e in enumerate(entries) if e[3] == anchor_filename), None)
        if anchor_filename
        else None
    )
    if anchor_idx is not None:
        for entry in entries[anchor_idx + 1 :]:
            if entry[3] not in watched_names:
                return entry
        for entry in entries[:anchor_idx]:
            if entry[3] not in watched_names:
                return entry
        return None
    for entry in entries:
        if entry[3] not in watched_names:
            return entry
    return None


def _pick_next_episode(
    item: models.LocalMedia,
    watched_rows: list[Any],
) -> tuple[str | None, str | None, str | None]:
    inventory = library_inventory.load(item)
    watched_names = {row.filename for row in watched_rows if row.filename}
    latest_row = max(
        watched_rows,
        key=lambda r: (_to_sortable_ts(r.watched_at), r.id or 0),
        default=None,
    )
    latest_filename = latest_row.filename if latest_row and latest_row.filename else None

    if not inventory:
        return None, latest_filename, None

    all_entries: list[tuple[tuple[tuple[int, int, str], float, str, str], int, str | None, str, str]] = []
    real_episodes: list[tuple[tuple[tuple[int, int, str], float, str, str], int, str | None, str, str]] = []
    for rel_path, is_real in inventory.items():
        norm_rel = rel_path.replace("\\", "/")
        filename = norm_rel.rsplit("/", 1)[-1]
        if not filename:
            continue
        season = _season_from_rel_path(norm_rel)
        season_key = _season_sort_key(season)
        ep_num = _safe_episode_number(filename)
        sort_key = (season_key, ep_num if ep_num is not None else 999999.0, filename.casefold(), norm_rel.casefold())
        entry = (sort_key, season_key[0], season, filename, norm_rel)
        all_entries.append(entry)
        if is_real:
            real_episodes.append(entry)

    all_entries.sort(key=lambda e: e[0])
    real_episodes.sort(key=lambda e: e[0])

    main_episodes = [e for e in real_episodes if e[1] < 3]
    extra_episodes = [e for e in real_episodes if e[1] >= 3]

    chosen = _find_next_unwatched(main_episodes, watched_names, latest_filename)
    if chosen is None:
        chosen = _find_next_unwatched(extra_episodes, watched_names, latest_filename)
    if chosen is not None:
        return chosen[2], chosen[3], chosen[4]

    if latest_filename:
        matched = next((e for e in real_episodes if e[3] == latest_filename), None) or next(
            (e for e in all_entries if e[3] == latest_filename),
            None,
        )
        if matched is not None:
            return matched[2], matched[3], matched[4]
        return None, latest_filename, None
    if real_episodes:
        return real_episodes[0][2], real_episodes[0][3], real_episodes[0][4]
    return None, None, None


def get_dashboard_summary(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Compute a read-only snapshot of library, playback, metadata, and RSS stats."""
    current_date = today or date.today()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)

    local_items = db.query(models.LocalMedia).all()
    media_by_folder: dict[str, models.LocalMedia] = {
        item.folder_name: item for item in local_items if item.folder_name
    }

    referenced_bgm_ids: set[int] = set()
    for item in local_items:
        if item.bgm_id is not None:
            referenced_bgm_ids.add(item.bgm_id)
        if item.cover_bgm_id is not None:
            referenced_bgm_ids.add(item.cover_bgm_id)

    catalog_by_bgm: dict[int, models.AnimeCatalog] = {}
    if referenced_bgm_ids:
        catalog_rows = (
            db.query(models.AnimeCatalog)
            .filter(models.AnimeCatalog.bgm_id.in_(referenced_bgm_ids))
            .all()
        )
        catalog_by_bgm = {
            row.bgm_id: row for row in catalog_rows if row.bgm_id is not None
        }

    library_bgm_ids = {item.bgm_id for item in local_items if item.bgm_id is not None}
    meta_by_bgm: dict[int, models.AnimeMetaCache] = {}
    if library_bgm_ids:
        meta_rows = (
            db.query(models.AnimeMetaCache)
            .filter(models.AnimeMetaCache.bgm_id.in_(library_bgm_ids))
            .all()
        )
        meta_by_bgm = {row.bgm_id: row for row in meta_rows if row.bgm_id is not None}

    def _display_info(media: models.LocalMedia | None, folder_name: str) -> tuple[str, int | None, str | None]:
        if media is None:
            return folder_name, None, None
        catalog = catalog_by_bgm.get(media.bgm_id) if media.bgm_id is not None else None
        cover_catalog = (
            catalog_by_bgm.get(media.cover_bgm_id)
            if media.cover_bgm_id is not None
            else catalog
        )
        display_title = (catalog.title if catalog and catalog.title else None) or folder_name
        cover_url = (
            (cover_catalog.cover_url if cover_catalog and cover_catalog.cover_url else None)
            or (catalog.cover_url if catalog and catalog.cover_url else None)
        )
        return display_title, media.bgm_id, cover_url

    # Overview & watch status distribution
    total_anime = len(local_items)
    bound_anime = sum(1 for item in local_items if item.bgm_id is not None)
    unbound_anime = max(total_anime - bound_anime, 0)

    total_episodes = 0
    watched_episodes = 0
    total_size_bytes = 0
    status_dist = {"unwatched": 0, "watching": 0, "completed": 0, "unknown": 0}
    meta_resolved_count = 0

    for item in local_items:
        ep_total = item.episode_file_count if item.episode_file_count is not None else None
        ep_watched_raw = max(item.watched_episode_count or 0, 0)

        if ep_total is None or ep_total <= 0:
            status_dist["unknown"] += 1
        else:
            total_episodes += ep_total
            clamped_watched = min(ep_watched_raw, ep_total)
            watched_episodes += clamped_watched
            if clamped_watched <= 0:
                status_dist["unwatched"] += 1
            elif clamped_watched >= ep_total:
                status_dist["completed"] += 1
            else:
                status_dist["watching"] += 1

        if item.folder_size_bytes is not None and item.folder_size_bytes > 0:
            total_size_bytes += item.folder_size_bytes

        if item.bgm_id is not None:
            meta = meta_by_bgm.get(item.bgm_id)
            if meta is not None and meta.status == "resolved":
                meta_resolved_count += 1

    unwatched_episodes = max(total_episodes - watched_episodes, 0)

    standalone_rows = db.query(models.StandaloneMedia.bgm_id).distinct().all()
    standalone_movies = len(standalone_rows)

    sub_rows = db.query(
        models.SubscriptionRule.enabled,
        models.SubscriptionRule.season_complete,
        models.SubscriptionRule.last_error,
    ).all()
    active_subscriptions = sum(1 for row in sub_rows if bool(row.enabled))
    completed_season_subscriptions = sum(1 for row in sub_rows if bool(row.season_complete))
    rss_error_subscriptions = sum(
        1 for row in sub_rows if row.last_error is not None and row.last_error.strip() != ""
    )

    total_download_tasks = db.query(models.DownloadTask.id).count()

    # Non-stale playback records for trend, streak, recent list, and continue ordering
    playback_rows = (
        db.query(
            models.PlaybackRecord.id,
            models.PlaybackRecord.folder_name,
            models.PlaybackRecord.filename,
            models.PlaybackRecord.watched_at,
        )
        .filter(models.PlaybackRecord.is_stale.is_(False))
        .all()
    )

    day_counts: Counter[date] = Counter()
    latest_watch_ts_by_folder: dict[str, float] = {}
    playback_by_folder: dict[str, list[Any]] = {}
    for row in playback_rows:
        watch_date = _to_local_date(row.watched_at)
        if watch_date is not None:
            day_counts[watch_date] += 1
        if row.folder_name:
            playback_by_folder.setdefault(row.folder_name, []).append(row)
            ts = _to_sortable_ts(row.watched_at)
            if ts > latest_watch_ts_by_folder.get(row.folder_name, 0.0):
                latest_watch_ts_by_folder[row.folder_name] = ts

    trend_start = current_date - timedelta(days=_TREND_DAYS - 1)
    daily_watch_trend = [
        {
            "date": (trend_start + timedelta(days=offset)).isoformat(),
            "count": int(day_counts.get(trend_start + timedelta(days=offset), 0)),
        }
        for offset in range(_TREND_DAYS)
    ]
    watched_last_7_days = sum(entry["count"] for entry in daily_watch_trend[-7:])
    watched_last_30_days = sum(entry["count"] for entry in daily_watch_trend)
    current_streak_days = _compute_streak_days(set(day_counts.keys()), current_date)

    sorted_playback = sorted(
        playback_rows,
        key=lambda r: (_to_sortable_ts(r.watched_at), r.id or 0),
        reverse=True,
    )
    grouped_playback: dict[tuple[str, Any], list[Any]] = {}
    latest_row_by_group: dict[tuple[str, Any], Any] = {}
    for row in sorted_playback:
        folder_name = row.folder_name or ""
        media = media_by_folder.get(folder_name)
        key = ("bgm", media.bgm_id) if (media and media.bgm_id is not None) else ("folder", folder_name)
        if key not in latest_row_by_group:
            latest_row_by_group[key] = row
        grouped_playback.setdefault(key, []).append(row)

    recent_watched: list[dict[str, Any]] = []
    for key, latest_row in list(latest_row_by_group.items())[:_RECENT_WATCHED_LIMIT]:
        folder_name = latest_row.folder_name or ""
        media = media_by_folder.get(folder_name)
        display_title, bgm_id, cover_url = _display_info(media, folder_name)
        group_rows = grouped_playback[key]
        parsed_candidates = [
            (ep_num, _to_sortable_ts(r.watched_at), r.id or 0, r.filename or "")
            for r in group_rows
            if r.filename and (ep_num := _safe_episode_number(r.filename)) is not None
        ]
        if parsed_candidates:
            last_watched_filename = max(parsed_candidates, key=lambda c: (c[0], c[1], c[2]))[3]
        else:
            last_watched_filename = latest_row.filename or ""
        last_watched_label = _format_episode_label(last_watched_filename)
        if media and media.watched_episode_count is not None:
            watched_episode_count = max(media.watched_episode_count or 0, 0)
        else:
            watched_episode_count = len({r.filename for r in group_rows if r.filename})
        ep_total = (
            media.episode_file_count
            if media and media.episode_file_count and media.episode_file_count > 0
            else None
        )
        is_completed = bool(
            ep_total is not None and ep_total > 0 and watched_episode_count >= ep_total
        )
        recent_watched.append(
            {
                "folder_name": folder_name,
                "display_title": display_title,
                "bgm_id": bgm_id,
                "cover_url": cover_url,
                "filename": last_watched_filename,
                "last_watched_filename": last_watched_filename,
                "last_watched_label": last_watched_label,
                "watched_episode_count": watched_episode_count,
                "total_episodes": ep_total,
                "is_completed": is_completed,
                "watched_at": _to_iso(latest_row.watched_at),
            }
        )

    # Continue watching: in-progress items ordered by most recent watch/activity
    in_progress = [
        item
        for item in local_items
        if item.episode_file_count is not None
        and item.episode_file_count > 0
        and item.watched_episode_count is not None
        and 0 < item.watched_episode_count < item.episode_file_count
    ]
    in_progress.sort(
        key=lambda item: (
            latest_watch_ts_by_folder.get(item.folder_name, 0.0),
            _to_sortable_ts(item.latest_activity_at),
            _to_sortable_ts(item.last_scanned_at),
            item.id or 0,
        ),
        reverse=True,
    )
    continue_watching: list[dict[str, Any]] = []
    for item in in_progress[:_CONTINUE_WATCHING_LIMIT]:
        display_title, bgm_id, cover_url = _display_info(item, item.folder_name)
        ep_watched = int(item.watched_episode_count or 0)
        ep_total = int(item.episode_file_count or 0)
        next_season, next_episode_filename, next_episode_rel_path = _pick_next_episode(
            item,
            playback_by_folder.get(item.folder_name, []),
        )
        continue_watching.append(
            {
                "folder_name": item.folder_name,
                "display_title": display_title,
                "bgm_id": bgm_id,
                "cover_url": cover_url,
                "watched_episode_count": ep_watched,
                "episode_file_count": ep_total,
                "progress_percent": _safe_rate(ep_watched, ep_total),
                "next_season": next_season,
                "next_episode_filename": next_episode_filename,
                "next_episode_rel_path": next_episode_rel_path,
            }
        )

    # Metadata breakdowns over unique library bgm_ids
    genre_counter: Counter[str] = Counter()
    studio_counter: Counter[str] = Counter()
    rating_counter: Counter[str] = Counter()
    for bgm_id in library_bgm_ids:
        meta = meta_by_bgm.get(bgm_id)
        if meta is None:
            continue
        for genre in set(_split_csv(meta.genres)):
            genre_counter[genre] += 1
        for studio in set(_split_csv(meta.studios)):
            studio_counter[studio] += 1
        rating = (meta.content_rating or "").strip()
        if rating:
            rating_counter[rating] += 1

    # RSS match counts over the last 7 days (buffer SQL filter by 1 day for tz safety)
    rss_cutoff = now_utc - timedelta(days=_RSS_WINDOW_DAYS)
    rss_sql_cutoff = rss_cutoff - timedelta(days=1)
    rss_rows = (
        db.query(models.RssMatchedItem.download_status, models.RssMatchedItem.matched_at)
        .filter(models.RssMatchedItem.matched_at >= rss_sql_cutoff)
        .all()
    )
    recent_rss_matches = {"added": 0, "failed": 0, "skipped": 0}
    for row in rss_rows:
        if row.matched_at is None:
            continue
        if _to_utc_naive(row.matched_at) < rss_cutoff:
            continue
        status_key = (row.download_status or "").strip().lower()
        if status_key in recent_rss_matches:
            recent_rss_matches[status_key] += 1

    return {
        "overview": {
            "total_anime": total_anime,
            "bound_anime": bound_anime,
            "unbound_anime": unbound_anime,
            "standalone_movies": standalone_movies,
            "total_episodes": total_episodes,
            "watched_episodes": watched_episodes,
            "unwatched_episodes": unwatched_episodes,
            "completion_rate": _safe_rate(watched_episodes, total_episodes),
            "total_size_bytes": total_size_bytes,
            "active_subscriptions": active_subscriptions,
            "completed_season_subscriptions": completed_season_subscriptions,
            "rss_error_subscriptions": rss_error_subscriptions,
            "total_download_tasks": total_download_tasks,
            "meta_resolved_count": meta_resolved_count,
            "meta_coverage_rate": _safe_rate(meta_resolved_count, bound_anime),
        },
        "watch_status_distribution": status_dist,
        "daily_watch_trend": daily_watch_trend,
        "watched_last_7_days": watched_last_7_days,
        "watched_last_30_days": watched_last_30_days,
        "current_streak_days": current_streak_days,
        "recent_watched": recent_watched,
        "continue_watching": continue_watching,
        "top_genres": _top_counts(genre_counter),
        "top_studios": _top_counts(studio_counter),
        "content_ratings": _top_counts(rating_counter),
        "recent_rss_matches": recent_rss_matches,
    }
