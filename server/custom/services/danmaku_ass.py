"""Standard ASS danmaku generator and NON-DESTRUCTIVE dialogue ASS merger."""
from __future__ import annotations

from dataclasses import replace
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from typing import Any, Iterable

from custom.config import normalize_preferred_sub_lang
from custom.services.danmaku_types import DanmakuItem, DanmakuOptions

FIXED_DURATION_SEC = 4.0
DEFAULT_STYLES_FORMAT = [
    "Name", "Fontname", "Fontsize", "PrimaryColour", "SecondaryColour",
    "OutlineColour", "BackColour", "Bold", "Italic", "Underline", "StrikeOut",
    "ScaleX", "ScaleY", "Spacing", "Angle", "BorderStyle", "Outline", "Shadow",
    "Alignment", "MarginL", "MarginR", "MarginV", "Encoding",
]
DEFAULT_EVENTS_FORMAT = [
    "Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text",
]

_NEWLINE_RE = re.compile(r"[\r\n]+")
_PLAY_RES_X_RE = re.compile(r"^\s*PlayResX\s*:\s*(\d+)\s*$", re.I)
_PLAY_RES_Y_RE = re.compile(r"^\s*PlayResY\s*:\s*(\d+)\s*$", re.I)


def escape_ass_text(text: str) -> str:
    """Neutralize ASS control characters (\\, {, }, \\r, \\n) in user danmaku text.

    Replaces line breaks with spaces so comments remain single-line within their track,
    and maps override delimiters/backslashes to fullwidth glyphs so libass/VSFilter
    never interprets danmaku content as override tags or \\N line breaks.
    """
    collapsed = _NEWLINE_RE.sub(" ", text).strip()
    return (
        collapsed
        .replace("\\", "\uff3c")
        .replace("{", "\uff5b")
        .replace("}", "\uff5d")
    )


def rgb_to_ass_bgr(color_rgb: int) -> str:
    """Convert 24-bit 0xRRGGBB integer to ASS inline BGR color string (&HBBGGRR&)."""
    rgb = int(color_rgb) & 0xFFFFFF
    r = (rgb >> 16) & 0xFF
    g = (rgb >> 8) & 0xFF
    b = rgb & 0xFF
    return f"&H{b:02X}{g:02X}{r:02X}&"


def opacity_to_ass_alpha(opacity: float) -> str:
    """Convert opacity (10..100 percent or legacy 0.05..1.0 fraction) to ASS hex alpha (00=opaque, FF=transparent)."""
    raw = float(opacity)
    normalized = raw / 100.0 if raw > 1.0 else raw
    clamped = min(1.0, max(0.05, normalized))
    alpha = round((1.0 - clamped) * 255)
    alpha = min(255, max(0, alpha))
    return f"{alpha:02X}"


def _resolve_area_ratio(options: DanmakuOptions) -> float:
    if options.area_ratio is not None:
        return min(1.0, max(0.1, float(options.area_ratio)))
    raw = float(options.screen_area)
    ratio = raw / 100.0 if raw > 1.0 else raw
    return min(1.0, max(0.2, ratio))


def _resolve_scroll_duration(options: DanmakuOptions) -> float:
    if options.scroll_duration_sec is not None:
        return min(30.0, max(2.0, float(options.scroll_duration_sec)))
    return min(24.0, max(6.0, float(options.scroll_duration)))


def _resolve_fixed_duration(options: DanmakuOptions) -> float:
    return min(8.0, max(2.0, float(options.fixed_duration)))


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc."""
    safe = max(0.0, float(seconds))
    total_cs = round(safe * 100)
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def estimate_text_width(
    text: str,
    font_size: int,
    *,
    bold: bool = True,
    outline: float = 1.5,
) -> float:
    """Estimate rendered pixel width conservatively to prevent scrolling catch-up collisions."""
    width = 0.0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Me", "Cf") or ch in ("\ufe0e", "\ufe0f", "\u200d"):
            continue
        code = ord(ch)
        ea = unicodedata.east_asian_width(ch)
        if code >= 0x1F000 or 0x2600 <= code <= 0x27BF or cat == "So":
            width += font_size * 1.12
        elif ea in ("W", "F"):
            width += font_size * 1.08
        elif ea == "A":
            width += font_size * 1.00
        elif ch in " .,!|':;":
            width += font_size * 0.38
        elif ch in "WM@#%" or "A" <= ch <= "Z":
            width += font_size * 0.72
        else:
            width += font_size * 0.64

    if bold:
        width *= 1.06
    width += max(0.0, float(outline)) * 2.0
    width *= 1.12
    return width + font_size * 0.2


def _style_field_dict(
    name: str,
    options: DanmakuOptions,
    alignment: int,
    alpha_hex: str,
) -> dict[str, str]:
    font_size = max(12, int(round(options.font_size)))
    outline = max(0.0, round(float(options.outline), 2))
    shadow = max(0.0, round(float(options.shadow), 2))
    return {
        "name": name,
        "fontname": options.font_name.replace(",", " ").strip() or "Microsoft JhengHei",
        "fontsize": str(font_size),
        "primarycolour": f"&H{alpha_hex}FFFFFF",
        "secondarycolour": f"&H{alpha_hex}FFFFFF",
        "outlinecolour": f"&H{alpha_hex}000000",
        "backcolour": "&H80000000",
        "bold": "-1" if options.bold else "0",
        "italic": "0",
        "underline": "0",
        "strikeout": "0",
        "scalex": "100",
        "scaley": "100",
        "spacing": "0",
        "angle": "0",
        "borderstyle": "1",
        "outline": f"{outline:g}",
        "shadow": f"{shadow:g}",
        "alignment": str(alignment),
        "marginl": "0",
        "marginr": "0",
        "marginv": "0",
        "encoding": "1",
    }


def _format_style_line(fields_map: dict[str, str], format_cols: list[str]) -> str:
    values = [fields_map.get(col.strip().lower(), "0") for col in format_cols]
    return "Style: " + ",".join(values)


def _format_event_line(
    *,
    layer: int,
    start: str,
    end: str,
    style: str,
    text: str,
    format_cols: list[str],
) -> str:
    row = {
        "layer": str(layer),
        "marked": "Marked=0",
        "start": start,
        "end": end,
        "style": style,
        "name": "",
        "actor": "",
        "marginl": "0",
        "marginr": "0",
        "marginv": "0",
        "effect": "",
        "text": text,
    }
    return "Dialogue: " + ",".join(row.get(col.strip().lower(), "") for col in format_cols)


def _prepare_items(
    items: Iterable[DanmakuItem],
    options: DanmakuOptions,
) -> list[tuple[float, int, DanmakuItem, str]]:
    """Apply offset, mode routing, keyword blocking, spam dedup, 2s window thinning, and legacy density cap."""
    top_mode = str(options.top_mode or "keep").strip().lower()
    bottom_mode = str(options.bottom_mode or "hide").strip().lower()
    blocked = [kw.strip().casefold() for kw in (options.blocked_keywords or ()) if kw and kw.strip()]
    offset = float(options.time_offset_sec)

    prepared: list[tuple[float, int, int, DanmakuItem, str]] = []
    for seq, item in enumerate(items):
        if not math.isfinite(item.time_sec):
            continue
        adjusted = item.time_sec + offset
        if adjusted < 0.0:
            continue
        cleaned = escape_ass_text(item.text)
        if not cleaned:
            continue

        if item.mode == 5:
            if top_mode == "hide":
                continue
            eff_mode = 1 if top_mode == "scroll" else 5
        elif item.mode == 4:
            if bottom_mode == "hide":
                continue
            eff_mode = 1 if bottom_mode == "scroll" else 4
        else:
            eff_mode = 1

        if blocked:
            raw_cf = item.text.casefold()
            cleaned_cf = cleaned.casefold()
            if any(kw in raw_cf or kw in cleaned_cf for kw in blocked):
                continue

        prepared.append((adjusted, seq, eff_mode, item, cleaned))

    prepared.sort(key=lambda entry: (entry[0], entry[1]))
    staged: list[tuple[float, int, DanmakuItem, str]] = [
        (adjusted, eff_mode, item, cleaned) for adjusted, _, eff_mode, item, cleaned in prepared
    ]

    dedup_window = max(0.0, float(options.dedup_window_sec))
    if dedup_window > 0.0:
        deduped: list[tuple[float, int, DanmakuItem, str]] = []
        last_kept_at: dict[str, float] = {}
        for adjusted, eff_mode, item, cleaned in staged:
            key = " ".join(cleaned.split()).casefold()
            prev_t = last_kept_at.get(key)
            if prev_t is not None and (adjusted - prev_t) <= dedup_window:
                continue
            last_kept_at[key] = adjusted
            deduped.append((adjusted, eff_mode, item, cleaned))
        staged = deduped

    density = min(100, max(10, int(round(options.density_percent))))
    if density < 100 and staged:
        thinned: list[tuple[float, int, DanmakuItem, str]] = []
        stride_sparse = max(1, round(100.0 / density))
        cur_win: int | None = None
        bucket: list[tuple[float, int, DanmakuItem, str]] = []

        def _flush_window(win_id: int, entries: list[tuple[float, int, DanmakuItem, str]]) -> None:
            n = len(entries)
            if n == 0:
                return
            if n == 1:
                if density >= 20 or (win_id % stride_sparse == 0):
                    thinned.append(entries[0])
                return
            keep = int(math.floor(n * (density / 100.0) + 0.5))
            if keep <= 0:
                keep = 1 if (density >= 20 or win_id % stride_sparse == 0) else 0
            if keep >= n:
                thinned.extend(entries)
                return
            if keep > 0:
                indices = [int((i + 0.5) * n / keep) for i in range(keep)]
                for idx in indices:
                    thinned.append(entries[min(n - 1, idx)])

        for entry in staged:
            win_id = int(math.floor(entry[0] / 2.0))
            if cur_win is None:
                cur_win = win_id
            elif win_id != cur_win:
                _flush_window(cur_win, bucket)
                bucket = []
                cur_win = win_id
            bucket.append(entry)
        if cur_win is not None:
            _flush_window(cur_win, bucket)
        staged = thinned

    max_density = max(0, int(options.max_density))
    if max_density > 0:
        capped: list[tuple[float, int, DanmakuItem, str]] = []
        bucket_counts: dict[int, int] = {}
        for adjusted, eff_mode, item, cleaned in staged:
            sec_bucket = int(math.floor(adjusted))
            count = bucket_counts.get(sec_bucket, 0)
            if count >= max_density:
                continue
            bucket_counts[sec_bucket] = count + 1
            capped.append((adjusted, eff_mode, item, cleaned))
        staged = capped

    return staged


def _render_danmaku_event_lines(
    items: Iterable[DanmakuItem],
    options: DanmakuOptions,
    *,
    scroll_style: str = "DmScroll",
    top_style: str = "DmTop",
    bottom_style: str = "DmBottom",
    events_format: list[str] | None = None,
) -> list[str]:
    """Allocate collision-free tracks and build Layer 0 ASS Dialogue event lines."""
    format_cols = events_format or DEFAULT_EVENTS_FORMAT
    play_res_x = max(160, int(options.play_res_x))
    play_res_y = max(120, int(options.play_res_y))
    font_size = max(12, int(round(options.font_size)))
    area_ratio = _resolve_area_ratio(options)
    scroll_dur = _resolve_scroll_duration(options)
    fixed_dur = _resolve_fixed_duration(options)
    alpha_hex = opacity_to_ass_alpha(options.opacity)
    overflow_mode = "overlap" if str(options.overflow_mode or "drop").strip().lower() == "overlap" else "drop"
    allow_color = bool(options.allow_color)
    bold = bool(options.bold)
    outline = max(0.0, float(options.outline))

    line_scale = min(1.6, max(1.0, float(options.line_height_scale)))
    line_height = max(1, math.ceil(font_size * line_scale))
    margin_top = max(0, int(round(options.margin_top)))
    margin_bottom = max(12, round(font_size * 0.5))
    usable_height = max(line_height, int(play_res_y * area_ratio) - margin_top)
    num_tracks = max(1, usable_height // line_height)
    bottom_tracks = max(1, min(num_tracks, max(1, (play_res_y // 2 - margin_bottom) // line_height)))
    gap_px = max(10.0, float(options.horizontal_gap))
    cx = play_res_x // 2

    # Track state for scrolling comments: (t_start, width, velocity) of the most recent comment on track k
    scroll_state: list[tuple[float, float, float] | None] = [None] * num_tracks
    top_free_at: list[float] = [0.0] * num_tracks
    bottom_free_at: list[float] = [0.0] * bottom_tracks

    lines: list[str] = []
    for start_t, eff_mode, item, cleaned in _prepare_items(items, options):
        color_tag = (
            f"\\c{rgb_to_ass_bgr(item.color_rgb)}"
            if allow_color and (item.color_rgb & 0xFFFFFF) != 0xFFFFFF
            else ""
        )
        alpha_tag = f"\\alpha&H{alpha_hex}&"

        if eff_mode == 5:
            track = _pick_fixed_track(top_free_at, start_t, overflow_mode)
            if track is None:
                continue
            end_t = start_t + fixed_dur
            top_free_at[track] = end_t
            y = margin_top + track * line_height
            tag = f"{{\\an8\\pos({cx},{y}){alpha_tag}{color_tag}}}"
            lines.append(
                _format_event_line(
                    layer=0,
                    start=format_ass_time(start_t),
                    end=format_ass_time(end_t),
                    style=top_style,
                    text=f"{tag}{cleaned}",
                    format_cols=format_cols,
                )
            )
        elif eff_mode == 4:
            track = _pick_fixed_track(bottom_free_at, start_t, overflow_mode)
            if track is None:
                continue
            end_t = start_t + fixed_dur
            bottom_free_at[track] = end_t
            y = max(line_height, play_res_y - margin_bottom - track * line_height)
            tag = f"{{\\an2\\pos({cx},{y}){alpha_tag}{color_tag}}}"
            lines.append(
                _format_event_line(
                    layer=0,
                    start=format_ass_time(start_t),
                    end=format_ass_time(end_t),
                    style=bottom_style,
                    text=f"{tag}{cleaned}",
                    format_cols=format_cols,
                )
            )
        else:
            width = estimate_text_width(cleaned, font_size, bold=bold, outline=outline)
            velocity = (play_res_x + width) / scroll_dur
            track = _pick_scroll_track(
                scroll_state,
                start_t,
                velocity,
                play_res_x,
                scroll_dur,
                gap_px,
                overflow_mode,
            )
            if track is None:
                continue
            scroll_state[track] = (start_t, width, velocity)
            y = margin_top + track * line_height
            x1 = play_res_x
            x2 = -int(math.ceil(width))
            end_t = start_t + scroll_dur
            tag = f"{{\\an7\\move({x1},{y},{x2},{y}){alpha_tag}{color_tag}}}"
            lines.append(
                _format_event_line(
                    layer=0,
                    start=format_ass_time(start_t),
                    end=format_ass_time(end_t),
                    style=scroll_style,
                    text=f"{tag}{cleaned}",
                    format_cols=format_cols,
                )
            )

    return lines


def _pick_fixed_track(free_at: list[float], start_t: float, overflow_mode: str = "drop") -> int | None:
    for idx, free_time in enumerate(free_at):
        if start_t >= free_time:
            return idx
    if overflow_mode == "drop":
        return None
    return min(range(len(free_at)), key=lambda i: free_at[i])


def _pick_scroll_track(
    scroll_state: list[tuple[float, float, float] | None],
    t_b: float,
    v_b: float,
    play_res_x: int,
    scroll_dur: float,
    gap_px: float,
    overflow_mode: str = "drop",
) -> int | None:
    best_track = 0
    best_deficit = float("inf")
    effective_span = max(0.0, play_res_x - gap_px)

    for idx, state in enumerate(scroll_state):
        if state is None:
            return idx
        t_a, w_a, v_a = state
        # Condition 1: preceding comment's tail has cleared the right edge by gap_px
        t_need_entry = t_a + (w_a + gap_px) / v_a
        # Condition 2: new faster/longer comment won't overtake preceding comment before exit
        t_need_catchup = t_a + scroll_dur - effective_span / v_b
        required_t = max(t_need_entry, t_need_catchup)
        if t_b >= required_t:
            return idx
        deficit = required_t - t_b
        if deficit < best_deficit:
            best_deficit = deficit
            best_track = idx

    return None if overflow_mode == "drop" else best_track


def generate_ass(items: Iterable[DanmakuItem], options: DanmakuOptions | None = None) -> tuple[str, int]:
    """Generate a complete standalone ASS document string and return (ass_text, rendered_count)."""
    opts = options or DanmakuOptions()
    alpha_hex = opacity_to_ass_alpha(opts.opacity)
    style_lines = [
        _format_style_line(_style_field_dict("DmScroll", opts, 7, alpha_hex), DEFAULT_STYLES_FORMAT),
        _format_style_line(_style_field_dict("DmTop", opts, 8, alpha_hex), DEFAULT_STYLES_FORMAT),
        _format_style_line(_style_field_dict("DmBottom", opts, 2, alpha_hex), DEFAULT_STYLES_FORMAT),
    ]
    event_lines = _render_danmaku_event_lines(items, opts, events_format=DEFAULT_EVENTS_FORMAT)

    header = [
        "[Script Info]",
        "Title: HamStash Danmaku",
        "ScriptType: v4.00+",
        f"PlayResX: {int(opts.play_res_x)}",
        f"PlayResY: {int(opts.play_res_y)}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: " + ", ".join(DEFAULT_STYLES_FORMAT),
        *style_lines,
        "",
        "[Events]",
        "Format: " + ", ".join(DEFAULT_EVENTS_FORMAT),
        *event_lines,
        "",
    ]
    return "\n".join(header), len(event_lines)


def write_ass_atomic(path: Path, content: str) -> None:
    """Write ASS content as UTF-8 with BOM (utf-8-sig) atomically via .part + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".part",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def generate_ass_file(
    items: Iterable[DanmakuItem],
    options: DanmakuOptions,
    output_path: Path,
) -> dict[str, int | str]:
    """Render standalone danmaku ASS and save atomically with UTF-8 BOM."""
    ass_text, count = generate_ass(items, options)
    write_ass_atomic(output_path, ass_text)
    return {
        "count": count,
        "play_res_x": int(options.play_res_x),
        "play_res_y": int(options.play_res_y),
        "output_path": str(output_path),
    }


def decode_ass_bytes(data: bytes) -> tuple[str, str]:
    """Auto-detect encoding of an existing ASS subtitle file."""
    codecs = (
        ("utf-16",)
        if data.startswith((b"\xff\xfe", b"\xfe\xff"))
        else ("utf-8-sig", "utf-8", "gb18030", "big5")
    )
    for codec in codecs:
        try:
            text = data.decode(codec)
            if "\x00" not in text:
                return text, codec
        except UnicodeError:
            continue
    raise ValueError("无法识别原字幕文件编码")


def _unique_style_name(base: str, existing_lower: set[str]) -> str:
    if base.lower() not in existing_lower:
        existing_lower.add(base.lower())
        return base
    suffix = 1
    while f"{base}_{suffix}".lower() in existing_lower:
        suffix += 1
    candidate = f"{base}_{suffix}"
    existing_lower.add(candidate.lower())
    return candidate


def _elevate_dialogue_layer(line: str, format_cols: list[str], min_layer: int = 10) -> str:
    """Elevate an existing Dialogue: event's Layer field to at least min_layer."""
    lower_cols = [col.strip().lower() for col in format_cols]
    if "layer" not in lower_cols:
        return line
    layer_idx = lower_cols.index("layer")
    prefix, body = line.split(":", 1)
    leading_space = " " if body.startswith(" ") else ""
    parts = body.lstrip(" ").split(",", len(format_cols) - 1)
    if layer_idx >= len(parts):
        return line
    try:
        current_layer = int(parts[layer_idx].strip())
    except ValueError:
        current_layer = 0
    parts[layer_idx] = str(max(current_layer, min_layer))
    return f"{prefix}:{leading_space}" + ",".join(parts)


def merge_ass_with_danmaku(
    dialogue_ass_path: Path,
    items: Iterable[DanmakuItem],
    options: DanmakuOptions,
    output_path: Path,
) -> dict[str, int | str]:
    """NON-DESTRUCTIVELY merge danmaku into a copy of an existing dialogue ASS file.

    Guarantees:
      - Raises ValueError if output_path resolves to dialogue_ass_path.
      - Never modifies dialogue_ass_path.
      - Matches dialogue PlayResX/PlayResY (defaults 1920x1080) and scales danmaku accordingly.
      - Injects uniquely named DmScroll/DmTop/DmBottom styles without clobbering existing styles.
      - Elevates existing dialogue event layers to >= 10 while placing danmaku on Layer 0.
      - Writes output atomically as UTF-8 with BOM (utf-8-sig).
    """
    src_path = Path(dialogue_ass_path)
    dst_path = Path(output_path)
    src_resolved = src_path.resolve()
    dst_resolved = dst_path.resolve()
    if src_resolved == dst_resolved or os.path.normcase(str(src_resolved)) == os.path.normcase(str(dst_resolved)):
        raise ValueError("Refusing to overwrite original dialogue ASS file; output_path must be distinct")

    raw_bytes = src_resolved.read_bytes()
    src_text, encoding = decode_ass_bytes(raw_bytes)
    raw_lines = src_text.splitlines()

    # Pass 1: inspect [Script Info], [V4+ Styles], and [Events] structure
    play_res_x: int | None = None
    play_res_y: int | None = None
    has_scaled_border = False
    styles_format: list[str] | None = None
    events_format: list[str] | None = None
    existing_style_names: set[str] = set()

    section = ""
    has_script_info = False
    has_styles_section = False
    has_events_section = False

    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped.lower()
            if section == "[script info]":
                has_script_info = True
            elif section in ("[v4+ styles]", "[v4 styles]"):
                has_styles_section = True
            elif section == "[events]":
                has_events_section = True
            continue

        if section == "[script info]":
            if m := _PLAY_RES_X_RE.match(stripped):
                val = int(m.group(1))
                if val > 0:
                    play_res_x = val
            elif m := _PLAY_RES_Y_RE.match(stripped):
                val = int(m.group(1))
                if val > 0:
                    play_res_y = val
            elif stripped.lower().startswith("scaledborderandshadow:"):
                has_scaled_border = True
        elif section in ("[v4+ styles]", "[v4 styles]"):
            if stripped.lower().startswith("format:") and styles_format is None:
                styles_format = [c.strip() for c in stripped.split(":", 1)[1].split(",") if c.strip()]
            elif stripped.lower().startswith("style:"):
                first_field = stripped.split(":", 1)[1].split(",", 1)[0].strip()
                if first_field:
                    existing_style_names.add(first_field.lower())
        elif section == "[events]":
            if stripped.lower().startswith("format:") and events_format is None:
                events_format = [c.strip() for c in stripped.split(":", 1)[1].split(",") if c.strip()]

    target_res_x = play_res_x or 1920
    target_res_y = play_res_y or 1080
    scale_y = target_res_y / 1080.0
    scale_x = target_res_x / 1920.0
    scaled_options = replace(
        options,
        play_res_x=target_res_x,
        play_res_y=target_res_y,
        font_size=max(12, round(options.font_size * scale_y)),
        outline=round(max(0.0, float(options.outline)) * scale_y, 2),
        shadow=round(max(0.0, float(options.shadow)) * scale_y, 2),
        margin_top=max(0, round(options.margin_top * scale_y)),
        horizontal_gap=max(10, round(options.horizontal_gap * scale_x)),
    )

    scroll_style = _unique_style_name("DmScroll", existing_style_names)
    top_style = _unique_style_name("DmTop", existing_style_names)
    bottom_style = _unique_style_name("DmBottom", existing_style_names)

    effective_styles_format = styles_format or DEFAULT_STYLES_FORMAT
    effective_events_format = events_format or DEFAULT_EVENTS_FORMAT

    alpha_hex = opacity_to_ass_alpha(scaled_options.opacity)
    dm_style_lines = [
        _format_style_line(_style_field_dict(scroll_style, scaled_options, 7, alpha_hex), effective_styles_format),
        _format_style_line(_style_field_dict(top_style, scaled_options, 8, alpha_hex), effective_styles_format),
        _format_style_line(_style_field_dict(bottom_style, scaled_options, 2, alpha_hex), effective_styles_format),
    ]
    dm_event_lines = _render_danmaku_event_lines(
        items,
        scaled_options,
        scroll_style=scroll_style,
        top_style=top_style,
        bottom_style=bottom_style,
        events_format=effective_events_format,
    )

    # Pass 2: rebuild merged ASS preserving all original content and elevating dialogue layers
    out_lines: list[str] = []
    if not has_script_info:
        out_lines.extend(
            [
                "[Script Info]",
                "ScriptType: v4.00+",
                f"PlayResX: {target_res_x}",
                f"PlayResY: {target_res_y}",
                "ScaledBorderAndShadow: yes",
                "",
            ]
        )

    section = ""
    styles_injected = False
    events_injected = False
    info_patched = False

    def _flush_section_additions(closing_section: str) -> None:
        nonlocal styles_injected, events_injected, info_patched
        if closing_section == "[script info]" and not info_patched:
            if play_res_x is None:
                out_lines.append(f"PlayResX: {target_res_x}")
            if play_res_y is None:
                out_lines.append(f"PlayResY: {target_res_y}")
            if not has_scaled_border:
                out_lines.append("ScaledBorderAndShadow: yes")
            info_patched = True
        elif closing_section in ("[v4+ styles]", "[v4 styles]") and not styles_injected:
            if styles_format is None:
                out_lines.append("Format: " + ", ".join(effective_styles_format))
            out_lines.extend(dm_style_lines)
            styles_injected = True
        elif closing_section == "[events]" and not events_injected:
            if events_format is None:
                out_lines.append("Format: " + ", ".join(effective_events_format))
            out_lines.extend(dm_event_lines)
            events_injected = True

    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section:
                _flush_section_additions(section)
            next_section = stripped.lower()
            if next_section == "[events]" and not has_styles_section and not styles_injected:
                out_lines.extend(
                    [
                        "[V4+ Styles]",
                        "Format: " + ", ".join(effective_styles_format),
                        *dm_style_lines,
                        "",
                    ]
                )
                styles_injected = True
            section = next_section
            out_lines.append(line)
            continue

        if section == "[events]" and stripped.lower().startswith("dialogue:"):
            out_lines.append(_elevate_dialogue_layer(line, effective_events_format, min_layer=10))
        else:
            out_lines.append(line)

    if section:
        _flush_section_additions(section)

    if not styles_injected:
        out_lines.extend(
            [
                "",
                "[V4+ Styles]",
                "Format: " + ", ".join(effective_styles_format),
                *dm_style_lines,
            ]
        )
    if not events_injected:
        if not has_events_section:
            out_lines.extend(
                [
                    "",
                    "[Events]",
                    "Format: " + ", ".join(effective_events_format),
                ]
            )
        out_lines.extend(dm_event_lines)

    merged_text = "\n".join(out_lines) + "\n"
    write_ass_atomic(dst_path, merged_text)
    return {
        "count": len(dm_event_lines),
        "play_res_x": target_res_x,
        "play_res_y": target_res_y,
        "dialogue_encoding": encoding,
        "output_path": str(dst_path),
    }


_MKV_EXTS = {".mkv", ".mks", ".mka"}
_TEXT_SUB_CODECS = {"ass", "ssa", "subrip", "srt", "s_text/ass", "s_text/ssa", "s_text/utf8"}
_ASS_SUB_CODECS = {"ass", "ssa", "s_text/ass", "s_text/ssa"}
_BITMAP_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "s_hdmv/pgs", "s_vobsub"}
_ZH_LANG_CODES = {
    "chi", "zho", "zh", "cmn", "yue", "chs", "cht",
    "zh-cn", "zh-tw", "zh-hk", "zh-mo", "zh-sg", "zh-hans", "zh-hant", "zht", "zhs",
}
_ZH_LANG_PREFIXES = ("zh-", "cmn-", "yue-", "chi-")
_CHT_LANG_CODES = {
    "cht", "zh-tw", "zh-hk", "zh-mo", "zh-hant", "zht", "hant", "big5", "chi-tw", "chi-hk",
}
_CHT_LANG_PREFIXES = ("zh-tw", "zh-hk", "zh-mo", "zh-hant", "cmn-hant", "yue-hant")
_CHS_LANG_CODES = {
    "chs", "zh-cn", "zh-sg", "zh-hans", "zhs", "hans", "gb", "chi-cn",
}
_CHS_LANG_PREFIXES = ("zh-cn", "zh-sg", "zh-hans", "cmn-hans")
_NON_ZH_LANG_CODES = {
    "eng", "en", "jpn", "ja", "kor", "ko", "fre", "fra", "ger", "deu",
    "spa", "rus", "ara", "ita", "por", "tha", "vie", "ind", "msa",
}
_ZH_TITLE_RE = re.compile(
    r"(简|簡|繁|中|双语|雙語|jpsc|jptc|\bchs\b|\bcht\b|\bsc\b|\btc\b|\bzh\b|chinese|\bgb\b|\bbig5\b)",
    re.I,
)
_CHT_TITLE_RE = re.compile(
    r"(繁|正體|正体|台灣|臺灣|香港|(?<![A-Za-z0-9])(?:cht|tc|jptc|zht|zh[-_]?tw|zh[-_]?hk|zh[-_]?mo|zh[-_]?hant|hant|big5|traditional)(?![A-Za-z0-9]))",
    re.I,
)
_CHS_TITLE_RE = re.compile(
    r"(简|簡|大陆|大陸|(?<![A-Za-z0-9])(?:chs|sc|jpsc|zhs|zh[-_]?cn|zh[-_]?sg|zh[-_]?hans|hans|gb|gbk|simplified)(?![A-Za-z0-9]))",
    re.I,
)
_NON_ZH_TITLE_RE = re.compile(
    r"(\benglish\b|\beng\b|\bjapanese\b|\bjpn\b|\bkorean\b|\bkor\b|\bfrench\b|\bspanish\b|\bgerman\b|\brussian\b)",
    re.I,
)
_SIGNS_ONLY_RE = re.compile(r"(signs|songs|特效|歌詞|歌词)", re.I)
_DIALOGUE_TITLE_RE = re.compile(r"(dialogue|対話|對話|对话|full|完整|正文)", re.I)
_PGS_CODECS = {"hdmv_pgs_subtitle", "s_hdmv/pgs"}
_VOBSUB_CODECS = {"dvd_subtitle", "s_vobsub"}

_MKV_PROBE_CACHE_MAX = 256
_MKV_PROBE_CACHE: dict[tuple[str, int, int, str, str], list[dict[str, Any]]] = {}
_MKV_PROBE_CACHE_LOCK = threading.Lock()


def clear_mkv_probe_cache() -> None:
    """Clear the in-memory MKV embedded subtitle probe cache."""
    with _MKV_PROBE_CACHE_LOCK:
        _MKV_PROBE_CACHE.clear()


def _codec_display(codec: str) -> str:
    lowered = str(codec or "").strip().lower()
    if lowered in ("ass", "s_text/ass"):
        return "ASS"
    if lowered in ("ssa", "s_text/ssa"):
        return "SSA"
    if lowered in ("subrip", "srt", "s_text/utf8"):
        return "SRT"
    if lowered in _PGS_CODECS:
        return "PGS"
    if lowered in _VOBSUB_CODECS:
        return "VobSub"
    if lowered == "dvb_subtitle":
        return "DVB"
    return lowered.upper()


def _unsupported_codec_reason(codec: str) -> str | None:
    lowered = str(codec or "").strip().lower()
    if lowered in _TEXT_SUB_CODECS:
        return None
    if lowered in _PGS_CODECS:
        return "圖形字幕（PGS），無法合併至文字 ASS"
    if lowered in _VOBSUB_CODECS:
        return "圖形字幕（VobSub），無法合併至文字 ASS"
    if lowered in _BITMAP_SUB_CODECS:
        return "圖形字幕（PGS/VobSub），無法合併至文字 ASS"
    return f"不支援的字幕編碼（{lowered or '未知'}），僅支援文字 ASS/SSA/SRT"


def _detect_script_variant(language: str, title: str) -> str | None:
    lang = language.strip().lower()
    has_cht = (
        lang in _CHT_LANG_CODES
        or any(lang.startswith(p) for p in _CHT_LANG_PREFIXES)
        or bool(_CHT_TITLE_RE.search(title))
    )
    has_chs = (
        lang in _CHS_LANG_CODES
        or any(lang.startswith(p) for p in _CHS_LANG_PREFIXES)
        or bool(_CHS_TITLE_RE.search(title))
    )
    if has_cht and not has_chs:
        return "cht"
    if has_chs and not has_cht:
        return "chs"
    return None
_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_HTML_TAG_RE = re.compile(r"</?(?:i|b|u|s|font)(?:\s[^>]*)?>", re.I)


def detect_mkv_sub_tools() -> dict[str, str | None]:
    """Detect available CLI tools for probing and extracting embedded MKV subtitles."""
    ffprobe = shutil.which("ffprobe")
    ffmpeg = shutil.which("ffmpeg")
    mkvmerge = shutil.which("mkvmerge")
    mkvextract = shutil.which("mkvextract")
    if ffprobe and ffmpeg:
        tool: str | None = "ffmpeg"
    elif mkvmerge and mkvextract:
        tool = "mkvtoolnix"
    else:
        tool = None
    return {
        "tool": tool,
        "ffprobe": ffprobe,
        "ffmpeg": ffmpeg,
        "mkvmerge": mkvmerge,
        "mkvextract": mkvextract,
    }


def _srt_ts_to_ass(h: str, m: str, s: str, ms: str) -> str:
    ms_padded = ms.ljust(3, "0")[:3]
    total_cs = (int(h) * 3600 + int(m) * 60 + int(s)) * 100 + round(int(ms_padded) / 10)
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def srt_to_ass_text(srt_text: str) -> str:
    """Convert SubRip (.srt) text to a minimal 1920x1080 ASS subtitle document."""
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.lstrip("\ufeff").strip())
    events: list[str] = []
    for block in blocks:
        lines = [line.rstrip("\r") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        time_idx = -1
        match = None
        for idx, line in enumerate(lines):
            if m := _SRT_TIME_RE.search(line):
                time_idx = idx
                match = m
                break
        if match is None:
            continue
        start = _srt_ts_to_ass(*match.groups()[:4])
        end = _srt_ts_to_ass(*match.groups()[4:])
        body_lines = lines[time_idx + 1 :]
        if not body_lines:
            continue
        cleaned_lines = [
            _HTML_TAG_RE.sub("", line).strip()
            for line in body_lines
        ]
        text = r"\N".join(line for line in cleaned_lines if line)
        if not text:
            continue
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

    header = [
        "[Script Info]",
        "Title: Extracted SRT",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: " + ", ".join(DEFAULT_STYLES_FORMAT),
        "Style: Default,Microsoft YaHei,54,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,30,30,36,1",
        "",
        "[Events]",
        "Format: " + ", ".join(DEFAULT_EVENTS_FORMAT),
        *events,
        "",
    ]
    return "\n".join(header)


def _format_track_label(track: dict[str, Any]) -> str:
    parts: list[str] = []
    title = str(track.get("title") or "").strip()
    lang = str(track.get("language") or "").strip()
    codec = _codec_display(str(track.get("codec") or ""))
    if title:
        parts.append(title)
    if lang:
        parts.append(lang)
    if codec:
        parts.append(codec)
    return " · ".join(parts) or f"Track #{track.get('stream_index', track.get('index'))}"


def describe_embedded_track(track: dict[str, Any]) -> dict[str, Any]:
    """Normalize a probed subtitle track dict with canonical fields and legacy aliases."""
    stream_index = int(track.get("stream_index", track.get("index", 0)))
    codec = str(track.get("codec") or "").strip().lower()
    language = str(track.get("language") or "").strip().lower()
    title = str(track.get("title") or "").strip()
    is_default = bool(track.get("is_default", track.get("default", False)))
    forced = bool(track.get("forced", False))
    supported = codec in _TEXT_SUB_CODECS
    unsupported_reason = _unsupported_codec_reason(codec)
    script_variant = _detect_script_variant(language, title)

    enriched: dict[str, Any] = {
        "stream_index": stream_index,
        "index": stream_index,
        "codec": codec,
        "codec_display": _codec_display(codec),
        "language": language,
        "title": title,
        "is_default": is_default,
        "default": is_default,
        "forced": forced,
        "supported": supported,
        "unsupported_reason": unsupported_reason,
        "script_variant": script_variant,
    }
    enriched["label"] = _format_track_label(enriched)
    return enriched


def pick_best_chinese_sub_track(
    tracks: list[dict[str, Any]],
    preferred_sub_lang: str = "cht",
) -> tuple[dict[str, Any] | None, str | None]:
    """Select the best embedded Chinese text subtitle track according to preferred_sub_lang."""
    if not tracks:
        return (None, "MKV 內無內封字幕軌道")

    pref = normalize_preferred_sub_lang(preferred_sub_lang)
    best: dict[str, Any] | None = None
    best_score = -1
    saw_bitmap = False
    saw_text = False

    for raw_track in tracks:
        track = describe_embedded_track(raw_track)
        codec = track["codec"]
        if codec in _BITMAP_SUB_CODECS:
            saw_bitmap = True
            continue
        if not track["supported"]:
            continue
        saw_text = True

        lang = track["language"]
        title = track["title"]
        is_default = track["is_default"]
        is_forced = track["forced"]
        script_variant = track["script_variant"]

        has_zh_lang = lang in _ZH_LANG_CODES or any(lang.startswith(p) for p in _ZH_LANG_PREFIXES)
        has_zh_title = bool(_ZH_TITLE_RE.search(title)) or script_variant in ("cht", "chs")
        has_non_zh_lang = lang in _NON_ZH_LANG_CODES
        has_non_zh_title = bool(_NON_ZH_TITLE_RE.search(title)) and not has_zh_title

        if has_zh_lang or has_zh_title:
            score = 100
        elif has_non_zh_lang or has_non_zh_title:
            continue
        elif lang in ("", "und"):
            score = 50
        else:
            continue

        if codec in _ASS_SUB_CODECS:
            score += 15
        is_signs_or_forced = is_forced or (
            bool(_SIGNS_ONLY_RE.search(title)) and not bool(_DIALOGUE_TITLE_RE.search(title))
        )
        if is_signs_or_forced:
            score -= 80

        if pref == "cht":
            if not is_signs_or_forced:
                if script_variant == "cht":
                    score += 60
                elif script_variant == "chs":
                    score -= 10
            if is_default:
                score += 20
        elif pref == "chs":
            if not is_signs_or_forced:
                if script_variant == "chs":
                    score += 60
                elif script_variant == "cht":
                    score -= 10
            if is_default:
                score += 20
        else:
            if is_default:
                score += 40

        if score > best_score:
            best_score = score
            best = track

    if best is not None and best_score > 0:
        return (best, None)
    if saw_bitmap and not saw_text:
        return (None, "MKV 僅含圖形字幕（PGS/VobSub），無法合併至文字 ASS")
    if saw_bitmap:
        return (None, "MKV 僅偵測到非中文文字字幕或圖形字幕，無法自動合併")
    return (None, "MKV 未偵測到可用的中文文字字幕軌道（ASS/SRT）")


def _subprocess_kwargs(timeout: int = 15) -> dict[str, Any]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return {
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "timeout": timeout,
        "encoding": "utf-8",
        "errors": "replace",
        "creationflags": creationflags,
    }


def probe_embedded_subtitles(
    video_path: Path,
    preferred_sub_lang: str = "cht",
) -> dict[str, Any]:
    """Probe embedded subtitle tracks in an MKV container using ffprobe or mkvmerge."""
    pref = normalize_preferred_sub_lang(preferred_sub_lang)
    if video_path.suffix.lower() not in _MKV_EXTS:
        return {
            "tool": None,
            "preferred_sub_lang": pref,
            "tracks": [],
            "best_track": None,
            "reason": "非 MKV 封裝格式，不支援內封字幕抽取",
        }

    tools = detect_mkv_sub_tools()
    tool = tools["tool"]
    if tool is None:
        return {
            "tool": None,
            "preferred_sub_lang": pref,
            "tracks": [],
            "best_track": None,
            "reason": "本機未安裝 ffmpeg/ffprobe 或 mkvextract/mkvmerge，無法自動抽取 MKV 內封字幕",
        }

    tool_bin = str(tools["ffprobe"] if tool == "ffmpeg" else tools["mkvmerge"] or "")
    cache_key: tuple[str, int, int, str, str] | None = None
    try:
        st = video_path.stat()
        cache_key = (str(video_path), st.st_mtime_ns, st.st_size, tool, tool_bin)
    except OSError:
        cache_key = None

    tracks: list[dict[str, Any]] | None = None
    if cache_key is not None:
        with _MKV_PROBE_CACHE_LOCK:
            cached = _MKV_PROBE_CACHE.get(cache_key)
            if cached is not None:
                tracks = [dict(tr) for tr in cached]

    if tracks is None:
        probed_tracks: list[dict[str, Any]] = []
        try:
            if tool == "ffmpeg":
                res = subprocess.run(
                    [
                        str(tools["ffprobe"]),
                        "-v", "error",
                        "-select_streams", "s",
                        "-show_entries", "stream=index,codec_name:stream_disposition=default,forced:stream_tags=language,title",
                        "-of", "json",
                        str(video_path),
                    ],
                    **_subprocess_kwargs(15),
                )
                if res.returncode != 0:
                    return {
                        "tool": tool,
                        "preferred_sub_lang": pref,
                        "tracks": [],
                        "best_track": None,
                        "reason": "ffprobe 讀取字幕軌失敗",
                    }
                payload = json.loads(res.stdout or "{}")
                for stream in payload.get("streams") or []:
                    if not isinstance(stream, dict):
                        continue
                    tags = stream.get("tags") or {}
                    disp = stream.get("disposition") or {}
                    probed_tracks.append(
                        describe_embedded_track(
                            {
                                "index": int(stream.get("index", 0)),
                                "codec": str(stream.get("codec_name") or "").lower(),
                                "language": str(tags.get("language") or "").lower(),
                                "title": str(tags.get("title") or ""),
                                "default": bool(disp.get("default")),
                                "forced": bool(disp.get("forced")),
                            }
                        )
                    )
            else:
                res = subprocess.run(
                    [str(tools["mkvmerge"]), "-J", str(video_path)],
                    **_subprocess_kwargs(15),
                )
                if res.returncode != 0:
                    return {
                        "tool": tool,
                        "preferred_sub_lang": pref,
                        "tracks": [],
                        "best_track": None,
                        "reason": "mkvmerge 讀取字幕軌失敗",
                    }
                payload = json.loads(res.stdout or "{}")
                for tr in payload.get("tracks") or []:
                    if not isinstance(tr, dict) or tr.get("type") != "subtitles":
                        continue
                    props = tr.get("properties") or {}
                    probed_tracks.append(
                        describe_embedded_track(
                            {
                                "index": int(tr.get("id", 0)),
                                "codec": str(props.get("codec_id") or "").lower(),
                                "language": str(props.get("language_ietf") or props.get("language") or "").lower(),
                                "title": str(props.get("track_name") or ""),
                                "default": bool(props.get("default_track")),
                                "forced": bool(props.get("forced_track")),
                            }
                        )
                    )
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            return {
                "tool": tool,
                "preferred_sub_lang": pref,
                "tracks": [],
                "best_track": None,
                "reason": "讀取 MKV 內封字幕軌時發生錯誤",
            }

        tracks = probed_tracks
        if cache_key is not None:
            with _MKV_PROBE_CACHE_LOCK:
                if len(_MKV_PROBE_CACHE) >= _MKV_PROBE_CACHE_MAX:
                    _MKV_PROBE_CACHE.pop(next(iter(_MKV_PROBE_CACHE)))
                _MKV_PROBE_CACHE[cache_key] = [dict(tr) for tr in tracks]

    best, reason = pick_best_chinese_sub_track(tracks, preferred_sub_lang=pref)
    return {
        "tool": tool,
        "preferred_sub_lang": pref,
        "tracks": tracks,
        "best_track": best,
        "reason": reason,
    }


def extract_embedded_chinese_ass(
    video_path: Path,
    dest_dir: Path,
    preferred_sub_lang: str = "cht",
    stream_index: int | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Extract an embedded Chinese (or explicitly chosen) text subtitle track as a temp .ass file."""
    probe = probe_embedded_subtitles(video_path, preferred_sub_lang=preferred_sub_lang)
    tool = probe["tool"]
    if not tool:
        raise RuntimeError(probe.get("reason") or "無法抽取 MKV 內封字幕")

    selected: dict[str, Any] | None
    if stream_index is not None:
        target_idx = int(stream_index)
        selected = next(
            (tr for tr in probe.get("tracks") or [] if int(tr.get("stream_index", tr.get("index", -1))) == target_idx),
            None,
        )
        if selected is None:
            raise RuntimeError(f"找不到指定的 MKV 內封字幕軌 #{target_idx}")
        if not selected.get("supported"):
            reason = selected.get("unsupported_reason") or "不支援此字幕軌道格式"
            raise RuntimeError(f"MKV 內封字幕軌 #{target_idx} 無法合併：{reason}")
    else:
        selected = probe["best_track"]
        if not selected:
            raise RuntimeError(probe.get("reason") or "無法抽取 MKV 內封字幕")

    tools = detect_mkv_sub_tools()
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_ass = dest_dir / "extracted.ass"
    codec = str(selected.get("codec") or "").lower()
    idx = int(selected.get("stream_index", selected.get("index", 0)))

    if tool == "ffmpeg":
        sub_codec = "copy" if codec in _ASS_SUB_CODECS else "ass"
        res = subprocess.run(
            [
                str(tools["ffmpeg"]),
                "-v", "error",
                "-y",
                "-i", str(video_path),
                "-map", f"0:{idx}",
                "-c:s", sub_codec,
                str(out_ass),
            ],
            **_subprocess_kwargs(45),
        )
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg 抽取字幕失敗：{(res.stderr or '').strip()[:160] or '未知錯誤'}")
    else:
        is_ass = codec in _ASS_SUB_CODECS
        raw_out = out_ass if is_ass else dest_dir / "extracted.srt"
        res = subprocess.run(
            [
                str(tools["mkvextract"]),
                "tracks",
                str(video_path),
                f"{idx}:{raw_out}",
            ],
            **_subprocess_kwargs(45),
        )
        if res.returncode != 0:
            raise RuntimeError(f"mkvextract 抽取字幕失敗：{(res.stderr or '').strip()[:160] or '未知錯誤'}")
        if not is_ass:
            if not raw_out.is_file() or raw_out.stat().st_size == 0:
                raise RuntimeError("mkvextract 抽取結果為空")
            srt_text, _ = decode_ass_bytes(raw_out.read_bytes())
            write_ass_atomic(out_ass, srt_to_ass_text(srt_text))

    if not out_ass.is_file() or out_ass.stat().st_size == 0:
        raise RuntimeError("抽取的 MKV 內封字幕檔案為空")
    return out_ass, selected
