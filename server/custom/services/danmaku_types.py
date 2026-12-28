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
    """Rendering and timing configuration for ASS generation."""

    font_name: str = "Microsoft YaHei"
    font_size: int = 36
    opacity: float = 0.8
    area_ratio: float = 0.75
    scroll_duration_sec: float = 10.0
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
