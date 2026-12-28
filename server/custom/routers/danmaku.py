"""REST router for Bilibili & Bahamut AniGamer danmaku search, episodes, and ASS generation."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from custom.config import load_custom_settings
from custom.services import danmaku_ass, danmaku_bahamut, danmaku_bilibili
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


class DanmakuDownloadRequest(BaseModel):
    rel_path: str = Field(min_length=1, max_length=2048)
    source: Literal["bilibili", "bahamut"]
    episode_id: str = Field(min_length=1, max_length=200)
    mode: Literal["standalone", "merged", "both"] = "standalone"
    merge_target_sub: str | None = Field(default=None, max_length=260)
    font_name: str | None = Field(default=None, min_length=1, max_length=120)
    font_size: int | None = Field(default=None, ge=12, le=120)
    opacity: float | None = Field(default=None, ge=0.05, le=1.0)
    area_ratio: float | None = Field(default=None, ge=0.1, le=1.0)
    scroll_duration_sec: float | None = Field(default=None, ge=2.0, le=30.0)
    max_density: int | None = Field(default=None, ge=0, le=200)
    time_offset_sec: float = Field(default=0.0, ge=-3600.0, le=3600.0)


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


@router.post("/search")
async def search_danmaku(req: DanmakuSearchRequest) -> dict[str, Any]:
    try:
        if req.source == "bilibili":
            result = await danmaku_bilibili.search_bilibili(req.query)
        else:
            result = await danmaku_bahamut.search_bahamut(req.query)
    except DanmakuError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return {
        "source": req.source,
        "items": result["items"],
        "warning": result.get("warning"),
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
def list_existing_subs(
    rel_path: str = Query(min_length=1, max_length=2048),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    root = get_library_root(db)
    video = _resolve_video(root, rel_path)
    stem_prefix = (video.stem + ".").casefold()
    stem_exact = video.stem.casefold()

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
    return {
        "video_filename": video.name,
        "video_stem": video.stem,
        "items": items,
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

    merge_source: Path | None = None
    if req.mode in ("merged", "both"):
        merge_source = _resolve_merge_target(video, req.merge_target_sub, merged_path)

    cfg = load_custom_settings()
    options = DanmakuOptions(
        font_name=(req.font_name or str(cfg.get("danmaku_font") or "Microsoft YaHei")).strip(),
        font_size=req.font_size if req.font_size is not None else int(cfg.get("danmaku_font_size", 36)),
        opacity=req.opacity if req.opacity is not None else float(cfg.get("danmaku_opacity", 0.8)),
        area_ratio=req.area_ratio if req.area_ratio is not None else float(cfg.get("danmaku_area", 0.75)),
        scroll_duration_sec=(
            req.scroll_duration_sec
            if req.scroll_duration_sec is not None
            else float(cfg.get("danmaku_speed_sec", 10.0))
        ),
        max_density=req.max_density if req.max_density is not None else int(cfg.get("danmaku_max_density", 0)),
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
        if req.mode in ("merged", "both") and merge_source is not None:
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
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, f"写入弹幕 ASS 文件失败，请检查目录权限或媒体库连接（{exc.strerror or exc}）") from exc

    # Refresh folder size cache best-effort without masking successful file writes.
    cache_warning: str | None = None
    try:
        folder_name = video.relative_to(root.resolve()).parts[0]
        media = db.query(models.LocalMedia).filter_by(folder_name=folder_name).first()
        if media:
            refresh_folder_size(media, root)
            db.commit()
    except Exception:
        db.rollback()
        cache_warning = "弹幕已保存，文件夹大小缓存暂未刷新"

    return {
        "source": req.source,
        "episode_id": req.episode_id,
        "mode": req.mode,
        "total_fetched": len(items),
        "rendered_count": rendered_count,
        "files": written_files,
        "warning": cache_warning,
    }
