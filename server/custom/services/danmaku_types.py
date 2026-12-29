"""Shared dataclasses and error types for HamStash Fork danmaku services."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class DanmakuItem:
    """Normalized danmaku comment across sources (Bilibili, Bahamut, etc.).

    Modes:
      1, 2, 3 -> right-to-left scrolling
      4       -> bottom fixed
      5       -> top fixed
    """

    time_sec: float
    mode: int
    font_size: int
    color_rgb: int
    text: str


@dataclass(slots=True)
class DanmakuOptions:
    """Rendering, layout, density, and filtering configuration for ASS generation."""

    font_name: str = "Microsoft JhengHei"
    bold: bool = True
    font_size: int = 34
    outline: float = 1.5
    shadow: float = 0.0
    opacity: float = 80.0
    scroll_duration: float = 14.0
    fixed_duration: float = 4.0
    screen_area: float = 45.0
    line_height_scale: float = 1.25
    horizontal_gap: int = 60
    margin_top: int = 12
    density_percent: int = 100
    overflow_mode: str = "drop"
    top_mode: str = "keep"
    bottom_mode: str = "hide"
    allow_color: bool = True
    dedup_window_sec: float = 3.0
    blocked_keywords: tuple[str, ...] | list[str] = ()
    # Legacy aliases preserved for backward compatibility with older callers/tests.
    area_ratio: float | None = None
    scroll_duration_sec: float | None = None
    max_density: int = 0
    time_offset_sec: float = 0.0
    play_res_x: int = 1920
    play_res_y: int = 1080


class DanmakuError(Exception):
    """Domain error with an HTTP status code and user-facing Chinese message."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
