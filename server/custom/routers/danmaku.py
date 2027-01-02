"""REST router for Bilibili & Bahamut AniGamer danmaku search, episodes, and ASS generation."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from custom.config import (
    load_custom_settings,
    normalize_danmaku_style,
    normalize_preferred_sub_lang,
)
from custom.routers.custom_settings import DanmakuStylePatch
from custom.services import (
    danmaku_ass,
    danmaku_bahamut,
    danmaku_bilibili,
    danmaku_mappings,
    danmaku_titles,
)
from custom.services.danmaku_types import DanmakuError, DanmakuOptions
from database import get_db
import models
from routers.library import get_library_root
from services import subtitles
from services.folder_size import refresh_folder_size

router = APIRouter(prefix="/custom/danmaku", tags=["Custom Danmaku"])

_DANMAKU_GENERATED_SUFFIXES = (".danmaku.ass", ".danmaku-merged.ass")


class DanmakuSearchRequest(BaseModel):
    source: Literal["bilibili", "bahamut"]
    query: str = Field(min_length=1, max_length=500)
    fallback_queries: list[str] | None = Field(default=None, max_length=8)


class DanmakuBatchStatusRequest(BaseModel):
    rel_paths: list[str] = Field(min_length=1, max_length=200)
    preferred_sub_lang: Literal["cht", "chs", "default"] | None = None


class DanmakuDownloadRequest(BaseModel):
    rel_path: str = Field(min_length=1, max_length=2048)
    source: Literal["bilibili", "bahamut"]
    episode_id: str = Field(min_length=1, max_length=200)
    mode: Literal["standalone", "merged", "both"] = "standalone"
    merge_target_sub: str | None = Field(default=None, max_length=260)
    embedded_track_index: int | None = Field(default=None, ge=0, le=999)
    preferred_sub_lang: Literal["cht", "chs", "default"] | None = None
    font_name: str | None = Field(default=None, min_length=1, max_length=120)
    bold: bool | None = None
    font_size: int | None = Field(default=None, ge=12, le=120)
    outline: float | None = Field(default=None, ge=0.0, le=4.0)
    shadow: float | None = Field(default=None, ge=0.0, le=3.0)
    opacity: float | None = Field(default=None, ge=0.05, le=100.0)
    scroll_duration: float | None = Field(default=None, ge=6.0, le=24.0)
    fixed_duration: float | None = Field(default=None, ge=2.0, le=8.0)
    screen_area: float | None = Field(default=None, ge=0.1, le=100.0)
    line_height_scale: float | None = Field(default=None, ge=1.0, le=1.6)
    horizontal_gap: int | None = Field(default=None, ge=20, le=140)
    margin_top: int | None = Field(default=None, ge=0, le=100)
    density_percent: int | None = Field(default=None, ge=10, le=100)
    overflow_mode: Literal["drop", "overlap"] | None = None
    top_mode: Literal["keep", "scroll", "hide"] | None = None
    bottom_mode: Literal["hide", "scroll", "keep"] | None = None
    allow_color: bool | None = None
    dedup_window_sec: float | None = Field(default=None, ge=0.0, le=10.0)
    blocked_keywords: list[str] | None = Field(default=None, max_length=200)
    danmaku_style: DanmakuStylePatch | None = None
    # Legacy optional overrides
    area_ratio: float | None = Field(default=None, ge=0.1, le=1.0)
    scroll_duration_sec: float | None = Field(default=None, ge=2.0, le=30.0)
    max_density: int | None = Field(default=None, ge=0, le=200)
    max_density_per_sec: int | None = Field(default=None, ge=0, le=200)
    time_offset_sec: float = Field(default=0.0, ge=-3600.0, le=3600.0)
    bgm_id: int | None = None
    season: str | None = Field(default=None, max_length=200)
    folder_name: str | None = Field(default=None, max_length=260)
    work_id: str | None = Field(default=None, max_length=200)
    work_title: str | None = Field(default=None, max_length=300)
    work_cover: str | None = Field(default=None, max_length=1000)
    work_subtitle: str | None = Field(default=None, max_length=300)
    work_episode_count: int | None = None


def _resolve_video(root: Path, rel_path: str) -> Path:
    normalized = rel_path.replace("\\", "/")
    if not normalized or normalized.startswith("/") or Path(rel_path).is_absolute():
        raise HTTPException(403, "视频路径必须为媒体库内的相对路径")
    return subtitles.video_path(root, rel_path)


def _check_windows_filename_limit(name: str) -> None:
    if len(name.encode("utf-16-le")) // 2 > 255:
        raise HTTPException(
            400,
            "视频文件名过长，生成的弹幕文件名超出 Windows 255 字符限制，请先缩短视频文件名",
        )


def _is_generated_danmaku_ass(filename: str) -> bool:
    lowered = filename.lower()
    return any(lowered.endswith(suffix) for suffix in _DANMAKU_GENERATED_SUFFIXES)


def _resolve_merge_target(video: Path, merge_target_sub: str | None, merged_output: Path) -> Path:
    if not merge_target_sub or not merge_target_sub.strip():
        raise HTTPException(400, "合并模式必须选择原对话字幕（.ass）文件")
    name = merge_target_sub.strip()
    if (
        name in (".", "..")
        or "/" in name
        or "\\" in name
        or ":" in name
        or "\x00" in name
        or Path(name).name != name
    ):
        raise HTTPException(403, "原字幕文件名包含非法路径字符")

    candidate = video.parent / name
    if candidate.is_symlink():
        raise HTTPException(403, "不允许合并符号链接字幕文件")
    parent_resolved = video.parent.resolve()
    resolved = candidate.resolve()
    if resolved.parent != parent_resolved:
        raise HTTPException(403, "原字幕路径超出视频所在目录")
    if not resolved.is_file():
        raise HTTPException(404, "指定的原对话字幕文件不存在")
    if resolved.suffix.lower() != ".ass":
        raise HTTPException(400, "合并模式仅支持 .ass 格式的原对话字幕")
    if _is_generated_danmaku_ass(resolved.name) or resolved == merged_output.resolve():
        raise HTTPException(400, "不能选择弹幕生成文件作为合并源字幕")
    return resolved


def _match_episode_id(
    episodes: list[dict[str, Any]],
    episode_hint: float | None,
    direct_episode_id: str | None,
) -> str | None:
    if episode_hint is not None:
        for ep in episodes:
            num = ep.get("episode_num")
            if isinstance(num, (int, float)) and abs(float(num) - float(episode_hint)) < 1e-6:
                return str(ep["episode_id"])
    if direct_episode_id:
        return direct_episode_id
    if len(episodes) == 1:
        return str(episodes[0]["episode_id"])
    return None


def _find_matching_external_ass(video: Path) -> Path | None:
    stem_prefix = (video.stem + ".").casefold()
    stem_exact = video.stem.casefold()
    matches: list[Path] = []
    try:
        for entry in video.parent.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            if entry.suffix.lower() != ".ass":
                continue
            if _is_generated_danmaku_ass(entry.name):
                continue
            name_cf = entry.name.casefold()
            if name_cf.startswith(stem_prefix) or entry.stem.casefold() == stem_exact:
                matches.append(entry)
    except OSError:
        return None
    if not matches:
        return None
    matches.sort(key=lambda p: p.name.casefold())
    return matches[0]


@router.get("/context")
async def get_danmaku_context(
    folder_name: str | None = Query(default=None, max_length=260),
    season: str | None = Query(default=None, max_length=200),
    bgm_id: int | None = Query(default=None),
    title: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    resolved_bgm_id = bgm_id
    if resolved_bgm_id is None and folder_name:
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media is not None:
            resolved_bgm_id = media.bgm_id

    remembered = danmaku_mappings.get_mapping(
        bgm_id=resolved_bgm_id,
        folder_name=folder_name,
        season=season,
    )
    fallback_title = (title or folder_name or "").strip()
    title_info = await danmaku_titles.resolve_taiwan_title_candidates(
        db,
        bgm_id=resolved_bgm_id,
        fallback_title=fallback_title,
    )
    return {
        "taiwan_title": title_info["taiwan_title"],
        "candidates": title_info["candidates"],
        "remembered": remembered,
    }


@router.post("/batch-status")
def batch_danmaku_status(
    req: DanmakuBatchStatusRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    root = get_library_root(db)
    tools = danmaku_ass.detect_mkv_sub_tools()
    effective_sub_lang = normalize_preferred_sub_lang(
        req.preferred_sub_lang
        if req.preferred_sub_lang is not None
        else load_custom_settings().get("preferred_sub_lang")
    )
    items: list[dict[str, Any]] = []
    probe_targets: list[tuple[int, Path]] = []
    for idx, rel_path in enumerate(req.rel_paths):
        video = _resolve_video(root, rel_path)
        standalone = video.with_name(f"{video.stem}.danmaku.ass")
        merged = video.with_name(f"{video.stem}.danmaku-merged.ass")
        best_sub = _find_matching_external_ass(video)
        is_mkv = video.suffix.lower() in (".mkv", ".mks", ".mka")
        items.append(
            {
                "rel_path": rel_path,
                "filename": video.name,
                "video_stem": video.stem,
                "episode_num": subtitles.episode_number(video.stem),
                "has_danmaku_ass": standalone.is_file(),
                "has_merged_ass": merged.is_file(),
                "best_merge_sub": best_sub.name if best_sub else None,
                "is_mkv": is_mkv,
                "embedded_best_track": None,
                "embedded_reason": None,
            }
        )
        if is_mkv and best_sub is None and tools["tool"] is not None:
            probe_targets.append((idx, video))

    def _safe_probe(target_video: Path) -> tuple[dict[str, Any] | None, str | None]:
        try:
            probe = danmaku_ass.probe_embedded_subtitles(
                target_video,
                preferred_sub_lang=effective_sub_lang,
            )
            return probe.get("best_track"), probe.get("reason")
        except Exception:
            return None, "探測 MKV 內封字幕失敗"

    if len(probe_targets) == 1:
        item_idx, target_video = probe_targets[0]
        best_track, reason = _safe_probe(target_video)
        items[item_idx]["embedded_best_track"] = best_track
        items[item_idx]["embedded_reason"] = reason
    elif len(probe_targets) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(probe_targets))) as pool:
            results = list(pool.map(lambda pair: _safe_probe(pair[1]), probe_targets))
        for (item_idx, _), (best_track, reason) in zip(probe_targets, results):
            items[item_idx]["embedded_best_track"] = best_track
            items[item_idx]["embedded_reason"] = reason

    return {
        "embedded_sub_tool": tools["tool"],
        "preferred_sub_lang": effective_sub_lang,
        "items": items,
    }


@router.post("/search")
async def search_danmaku(req: DanmakuSearchRequest) -> dict[str, Any]:
    try:
        if req.source == "bilibili":
            result = await danmaku_bilibili.search_bilibili(req.query)
        else:
            result = await danmaku_bahamut.search_bahamut(
                req.query,
                extra_candidates=req.fallback_queries,
            )
    except DanmakuError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return {
        "source": req.source,
        "items": result["items"],
        "warning": result.get("warning"),
        "matched_query": result.get("matched_query"),
    }


@router.get("/episodes")
async def list_danmaku_episodes(
    source: Literal["bilibili", "bahamut"],
    id: str = Query(min_length=1, max_length=500),
    episode_hint: float | None = None,
    rel_path: str | None = Query(default=None, max_length=2048),
) -> dict[str, Any]:
    hint = episode_hint
    if hint is None and rel_path:
        stem = Path(rel_path.replace("\\", "/")).stem
        hint = subtitles.episode_number(stem)

    try:
        if source == "bilibili":
            result = await danmaku_bilibili.get_bilibili_episodes(id)
        else:
            result = await danmaku_bahamut.get_bahamut_episodes(id)
    except DanmakuError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc

    episodes = result["episodes"]
    matched = _match_episode_id(episodes, hint, result.get("direct_episode_id"))
    return {
        "source": source,
        "id": id,
        "title": result.get("title") or id,
        "episodes": episodes,
        "episode_hint": hint,
        "matched_episode_id": matched,
        "warning": result.get("warning"),
    }


@router.get("/existing-subs")
async def list_existing_subs(
    rel_path: str = Query(min_length=1, max_length=2048),
    preferred_sub_lang: Literal["cht", "chs", "default"] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    root = get_library_root(db)
    video = _resolve_video(root, rel_path)
    stem_prefix = (video.stem + ".").casefold()
    stem_exact = video.stem.casefold()
    effective_sub_lang = normalize_preferred_sub_lang(
        preferred_sub_lang
        if preferred_sub_lang is not None
        else load_custom_settings().get("preferred_sub_lang")
    )

    items: list[dict[str, Any]] = []
    try:
        for entry in video.parent.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            if entry.suffix.lower() != ".ass":
                continue
            if _is_generated_danmaku_ass(entry.name):
                continue
            name_cf = entry.name.casefold()
            matches_video = name_cf.startswith(stem_prefix) or entry.stem.casefold() == stem_exact
            try:
                size_bytes = entry.stat().st_size
            except OSError:
                size_bytes = 0
            items.append(
                {
                    "filename": entry.name,
                    "matches_video": matches_video,
                    "size_bytes": size_bytes,
                }
            )
    except OSError as exc:
        raise HTTPException(503, "无法读取视频所在目录，请检查媒体库连接") from exc

    items.sort(key=lambda item: (0 if item["matches_video"] else 1, item["filename"].casefold()))

    is_mkv = video.suffix.lower() in (".mkv", ".mks", ".mka")
    embedded_sub_tool: str | None = None
    embedded_tracks: list[dict[str, Any]] = []
    embedded_best_track: dict[str, Any] | None = None
    embedded_reason: str | None = None
    if is_mkv:
        try:
            probe = await asyncio.to_thread(
                danmaku_ass.probe_embedded_subtitles,
                video,
                effective_sub_lang,
            )
            embedded_sub_tool = probe.get("tool")
            embedded_tracks = list(probe.get("tracks") or [])
            embedded_best_track = probe.get("best_track")
            embedded_reason = probe.get("reason")
        except Exception:
            embedded_reason = "探測 MKV 內封字幕失敗"

    return {
        "video_filename": video.name,
        "video_stem": video.stem,
        "items": items,
        "is_mkv": is_mkv,
        "preferred_sub_lang": effective_sub_lang,
        "embedded_sub_tool": embedded_sub_tool,
        "embedded_tracks": embedded_tracks,
        "embedded_best_track": embedded_best_track,
        "embedded_reason": embedded_reason,
    }


@router.post("/download")
async def download_danmaku(
    req: DanmakuDownloadRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    root = get_library_root(db)
    video = _resolve_video(root, req.rel_path)

    standalone_name = f"{video.stem}.danmaku.ass"
    merged_name = f"{video.stem}.danmaku-merged.ass"
    standalone_path = video.with_name(standalone_name)
    merged_path = video.with_name(merged_name)

    if req.mode in ("standalone", "both"):
        _check_windows_filename_limit(standalone_name)
    if req.mode in ("merged", "both"):
        _check_windows_filename_limit(merged_name)

    explicit_merge_source: Path | None = None
    auto_merge_source: Path | None = None
    has_explicit_external = bool(req.merge_target_sub and req.merge_target_sub.strip())
    if req.mode in ("merged", "both"):
        if has_explicit_external and req.embedded_track_index is not None:
            raise HTTPException(400, "不能同時指定外掛字幕檔與 MKV 內封字幕軌")
        if has_explicit_external:
            explicit_merge_source = _resolve_merge_target(video, req.merge_target_sub, merged_path)
        elif req.embedded_track_index is None:
            auto_merge_source = _find_matching_external_ass(video)

    cfg = load_custom_settings()
    effective_sub_lang = normalize_preferred_sub_lang(
        req.preferred_sub_lang if req.preferred_sub_lang is not None else cfg.get("preferred_sub_lang")
    )
    style_raw: dict[str, Any] = normalize_danmaku_style(cfg)
    if req.danmaku_style is not None:
        style_patch = req.danmaku_style.model_dump(exclude_none=True)
        style_raw = normalize_danmaku_style({"danmaku_style": {**style_raw, **style_patch}})

    direct_overrides: dict[str, Any] = {}
    for key in (
        "font_name",
        "bold",
        "font_size",
        "outline",
        "shadow",
        "opacity",
        "scroll_duration",
        "fixed_duration",
        "screen_area",
        "line_height_scale",
        "horizontal_gap",
        "margin_top",
        "density_percent",
        "overflow_mode",
        "top_mode",
        "bottom_mode",
        "allow_color",
        "dedup_window_sec",
        "blocked_keywords",
    ):
        val = getattr(req, key)
        if val is not None:
            direct_overrides[key] = val
    if req.area_ratio is not None and req.screen_area is None:
        direct_overrides["screen_area"] = req.area_ratio
    if req.scroll_duration_sec is not None and req.scroll_duration is None:
        direct_overrides["scroll_duration"] = req.scroll_duration_sec
    if direct_overrides:
        style_raw = normalize_danmaku_style({"danmaku_style": {**style_raw, **direct_overrides}})

    options = DanmakuOptions(
        font_name=str(style_raw["font_name"]),
        bold=bool(style_raw["bold"]),
        font_size=int(style_raw["font_size"]),
        outline=float(style_raw["outline"]),
        shadow=float(style_raw["shadow"]),
        opacity=float(style_raw["opacity"]),
        scroll_duration=float(style_raw["scroll_duration"]),
        fixed_duration=float(style_raw["fixed_duration"]),
        screen_area=float(style_raw["screen_area"]),
        line_height_scale=float(style_raw["line_height_scale"]),
        horizontal_gap=int(style_raw["horizontal_gap"]),
        margin_top=int(style_raw["margin_top"]),
        density_percent=int(style_raw["density_percent"]),
        overflow_mode=str(style_raw["overflow_mode"]),
        top_mode=str(style_raw["top_mode"]),
        bottom_mode=str(style_raw["bottom_mode"]),
        allow_color=bool(style_raw["allow_color"]),
        dedup_window_sec=float(style_raw["dedup_window_sec"]),
        blocked_keywords=tuple(style_raw["blocked_keywords"]),
        max_density=int(req.max_density or 0),
        time_offset_sec=req.time_offset_sec,
    )

    try:
        if req.source == "bilibili":
            items = await danmaku_bilibili.fetch_bilibili_danmaku(req.episode_id)
        else:
            items = await danmaku_bahamut.fetch_bahamut_danmaku(req.episode_id)
    except DanmakuError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc

    if not items:
        raise HTTPException(404, "该集暂无可用弹幕")

    written_files: list[dict[str, Any]] = []
    rendered_count = 0
    fallback_to_standalone = False
    warnings: list[str] = []

    try:
        if req.mode in ("standalone", "both"):
            res = await asyncio.to_thread(danmaku_ass.generate_ass_file, items, options, standalone_path)
            rendered_count = int(res["count"])
            written_files.append(
                {
                    "kind": "standalone",
                    "filename": standalone_name,
                    "play_res": f"{res['play_res_x']}x{res['play_res_y']}",
                }
            )

        if req.mode in ("merged", "both"):
            merge_source = explicit_merge_source or auto_merge_source
            if merge_source is not None:
                res = await asyncio.to_thread(
                    danmaku_ass.merge_ass_with_danmaku,
                    merge_source,
                    items,
                    options,
                    merged_path,
                )
                rendered_count = int(res["count"])
                written_files.append(
                    {
                        "kind": "merged",
                        "filename": merged_name,
                        "merged_from": merge_source.name,
                        "play_res": f"{res['play_res_x']}x{res['play_res_y']}",
                    }
                )
            else:
                extracted_ok = False
                extract_reason = "未找到可合併的外掛 .ass 對話字幕"
                if video.suffix.lower() in (".mkv", ".mks", ".mka"):
                    with tempfile.TemporaryDirectory(prefix="hamstash-mkvsub-") as tmp_dir:
                        try:
                            extracted_path, track = await asyncio.to_thread(
                                danmaku_ass.extract_embedded_chinese_ass,
                                video,
                                Path(tmp_dir),
                                effective_sub_lang,
                                req.embedded_track_index,
                            )
                            res = await asyncio.to_thread(
                                danmaku_ass.merge_ass_with_danmaku,
                                extracted_path,
                                items,
                                options,
                                merged_path,
                            )
                            rendered_count = int(res["count"])
                            track_idx = track.get("stream_index", track.get("index"))
                            written_files.append(
                                {
                                    "kind": "merged",
                                    "filename": merged_name,
                                    "merged_from": f"[MKV 內封軌 #{track_idx}: {track.get('label') or track.get('codec')}]",
                                    "play_res": f"{res['play_res_x']}x{res['play_res_y']}",
                                }
                            )
                            extracted_ok = True
                        except RuntimeError as exc:
                            extract_reason = str(exc)

                if not extracted_ok:
                    fallback_to_standalone = True
                    _check_windows_filename_limit(standalone_name)
                    if not any(f["kind"] == "standalone" for f in written_files):
                        res = await asyncio.to_thread(danmaku_ass.generate_ass_file, items, options, standalone_path)
                        rendered_count = int(res["count"])
                        written_files.append(
                            {
                                "kind": "standalone",
                                "filename": standalone_name,
                                "play_res": f"{res['play_res_x']}x{res['play_res_y']}",
                            }
                        )
                    warnings.append(f"{extract_reason}，已自動退回產生獨立彈幕檔 {standalone_name}")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, f"写入弹幕 ASS 文件失败，请检查目录权限或媒体库连接（{exc.strerror or exc}）") from exc

    # Persist selected work mapping best-effort after successful write.
    if req.work_id:
        try:
            inferred_folder = req.folder_name or video.relative_to(root.resolve()).parts[0]
            danmaku_mappings.save_mapping(
                bgm_id=req.bgm_id,
                folder_name=inferred_folder,
                season=req.season,
                source=req.source,
                work_id=req.work_id,
                title=req.work_title or req.work_id,
                cover=req.work_cover,
                subtitle=req.work_subtitle,
                episode_count=req.work_episode_count,
            )
        except Exception:
            warnings.append("彈幕已儲存，但記憶對應作品失敗")

    # Refresh folder size cache best-effort without masking successful file writes.
    try:
        folder_name = video.relative_to(root.resolve()).parts[0]
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media:
            refresh_folder_size(media, root)
            db.commit()
    except Exception:
        db.rollback()
        warnings.append("弹幕已保存，文件夹大小缓存暂未刷新")

    return {
        "source": req.source,
        "episode_id": req.episode_id,
        "mode": req.mode,
        "total_fetched": len(items),
        "rendered_count": rendered_count,
        "files": written_files,
        "fallback_to_standalone": fallback_to_standalone,
        "warning": "；".join(warnings) if warnings else None,
    }
