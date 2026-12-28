"""Standard ASS danmaku generator and NON-DESTRUCTIVE dialogue ASS merger."""
from __future__ import annotations

from dataclasses import replace
import math
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from typing import Iterable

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
    """Convert opacity (0.05..1.0) to 2-digit ASS hex alpha (00=opaque, FF=transparent)."""
    clamped = min(1.0, max(0.05, float(opacity)))
    alpha = round((1.0 - clamped) * 255)
    alpha = min(255, max(0, alpha))
    return f"{alpha:02X}"


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc."""
    safe = max(0.0, float(seconds))
    total_cs = round(safe * 100)
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def estimate_text_width(text: str, font_size: int) -> float:
    """Estimate rendered pixel width for collision-free scrolling track placement."""
    width = 0.0
    for ch in text:
        ea = unicodedata.east_asian_width(ch)
        if ea in ("W", "F"):
            width += font_size * 1.0
        elif ea == "A":
            width += font_size * 0.85
        elif ch in " iIl1.,!|':;":
            width += font_size * 0.35
        else:
            width += font_size * 0.58
    return width + font_size * 0.6


def _style_field_dict(
    name: str,
    options: DanmakuOptions,
    alignment: int,
    alpha_hex: str,
) -> dict[str, str]:
    font_size = max(12, int(round(options.font_size)))
    outline = max(1.0, round(font_size / 22.0, 2))
    return {
        "name": name,
        "fontname": options.font_name.replace(",", " ").strip() or "Microsoft YaHei",
        "fontsize": str(font_size),
        "primarycolour": f"&H{alpha_hex}FFFFFF",
        "secondarycolour": f"&H{alpha_hex}FFFFFF",
        "outlinecolour": f"&H{alpha_hex}000000",
        "backcolour": "&H80000000",
        "bold": "-1",
        "italic": "0",
        "underline": "0",
        "strikeout": "0",
        "scalex": "100",
        "scaley": "100",
        "spacing": "0",
        "angle": "0",
        "borderstyle": "1",
        "outline": f"{outline:g}",
        "shadow": "0",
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


def _prepare_items(items: Iterable[DanmakuItem], options: DanmakuOptions) -> list[tuple[float, DanmakuItem, str]]:
    """Apply time offset, drop negative timestamps, sort, and apply per-second density cap."""
    prepared: list[tuple[float, int, DanmakuItem, str]] = []
    offset = float(options.time_offset_sec)
    for seq, item in enumerate(items):
        if not math.isfinite(item.time_sec):
            continue
        adjusted = item.time_sec + offset
        if adjusted < 0.0:
            continue
        cleaned = escape_ass_text(item.text)
        if not cleaned:
            continue
        prepared.append((adjusted, seq, item, cleaned))

    prepared.sort(key=lambda entry: (entry[0], entry[1]))

    max_density = max(0, int(options.max_density))
    if max_density > 0:
        filtered: list[tuple[float, DanmakuItem, str]] = []
        bucket_counts: dict[int, int] = {}
        for adjusted, _, item, cleaned in prepared:
            sec_bucket = int(math.floor(adjusted))
            count = bucket_counts.get(sec_bucket, 0)
            if count >= max_density:
                continue
            bucket_counts[sec_bucket] = count + 1
            filtered.append((adjusted, item, cleaned))
        return filtered

    return [(adjusted, item, cleaned) for adjusted, _, item, cleaned in prepared]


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
    area_ratio = min(1.0, max(0.1, float(options.area_ratio)))
    scroll_dur = min(30.0, max(2.0, float(options.scroll_duration_sec)))
    alpha_hex = opacity_to_ass_alpha(options.opacity)

    line_height = max(1, round(font_size * 1.25))
    margin_top = max(4, round(font_size * 0.25))
    margin_bottom = max(12, round(font_size * 0.5))
    usable_height = max(line_height, int(play_res_y * area_ratio) - margin_top)
    num_tracks = max(1, usable_height // line_height)
    bottom_tracks = max(1, min(num_tracks, max(1, (play_res_y // 2 - margin_bottom) // line_height)))
    gap_px = max(16.0, font_size * 0.8)
    cx = play_res_x // 2

    # Track state for scrolling comments: (t_start, width, velocity) of the most recent comment on track k
    scroll_state: list[tuple[float, float, float] | None] = [None] * num_tracks
    top_free_at: list[float] = [0.0] * num_tracks
    bottom_free_at: list[float] = [0.0] * bottom_tracks

    lines: list[str] = []
    for start_t, item, cleaned in _prepare_items(items, options):
        color_tag = f"\\c{rgb_to_ass_bgr(item.color_rgb)}" if (item.color_rgb & 0xFFFFFF) != 0xFFFFFF else ""
        alpha_tag = f"\\alpha&H{alpha_hex}&"

        if item.mode == 5:
            # Top fixed
            track = _pick_fixed_track(top_free_at, start_t)
            end_t = start_t + FIXED_DURATION_SEC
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
        elif item.mode == 4:
            # Bottom fixed
            track = _pick_fixed_track(bottom_free_at, start_t)
            end_t = start_t + FIXED_DURATION_SEC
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
            # Right-to-left scrolling (modes 1, 2, 3)
            width = estimate_text_width(cleaned, font_size)
            velocity = (play_res_x + width) / scroll_dur
            track = _pick_scroll_track(scroll_state, start_t, velocity, play_res_x, scroll_dur, gap_px)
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


def _pick_fixed_track(free_at: list[float], start_t: float) -> int:
    for idx, free_time in enumerate(free_at):
        if start_t >= free_time:
            return idx
    # All tracks occupied: pick the one freeing soonest so layout stays within bounds.
    return min(range(len(free_at)), key=lambda i: free_at[i])


def _pick_scroll_track(
    scroll_state: list[tuple[float, float, float] | None],
    t_b: float,
    v_b: float,
    play_res_x: int,
    scroll_dur: float,
    gap_px: float,
) -> int:
    best_track = 0
    best_deficit = float("inf")
    effective_span = max(1.0, play_res_x - gap_px)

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

    return best_track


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
    scaled_options = replace(
        options,
        play_res_x=target_res_x,
        play_res_y=target_res_y,
        font_size=max(12, round(options.font_size * scale_y)),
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
