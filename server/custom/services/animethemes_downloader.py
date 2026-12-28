"""Safe local Themes/ downloader and file manager for AnimeThemes OP/ED media."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx

from services.proxy import get_proxy_url, make_client

ALLOWED_MEDIA_HOSTS = frozenset({"v.animethemes.moe", "a.animethemes.moe"})
THEMES_DIR_NAME = "Themes"
MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024  # 500 MB safety cap
MAX_REDIRECTS = 3
MAX_FILENAME_UTF16_UNITS = 255
CHUNK_SIZE = 65536
AUDIO_EXTS = frozenset({".ogg", ".opus", ".mp3", ".flac", ".m4a"})

_ILLEGAL_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]+')
_WHITESPACE_RE = re.compile(r"\s+")
_SHORT_SLUG_RE = re.compile(r"(?:^|-)((?:OP|ED)\d*(?:v\d+)?)$", re.IGNORECASE)
_RESERVED_WIN_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _truncate_utf16(text: str, max_units: int) -> str:
    if max_units <= 0:
        return ""
    if _utf16_len(text) <= max_units:
        return text
    units = 0
    out: list[str] = []
    for ch in text:
        ch_units = 2 if ord(ch) > 0xFFFF else 1
        if units + ch_units > max_units:
            break
        out.append(ch)
        units += ch_units
    return "".join(out)


def validate_media_url(url: str) -> str:
    """Allow only HTTPS URLs hosted on AnimeThemes media CDN domains."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("Only https:// AnimeThemes media URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("Credentials in media URL are not allowed")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_MEDIA_HOSTS:
        raise ValueError(f"Disallowed media host: {host or '<empty>'}")
    if not parsed.path or parsed.path == "/":
        raise ValueError("Media URL path is empty")
    return raw


def resolve_themes_dir(library_root: Path | str, folder_name: str) -> Path:
    """Resolve and strictly confine <library_root>/<folder_name>/Themes inside library_root."""
    if not folder_name or "\x00" in folder_name:
        raise ValueError("Invalid folder_name")
    if folder_name in (".", "..") or "/" in folder_name or "\\" in folder_name:
        raise ValueError("folder_name must be a single directory name without separators")
    if Path(folder_name).is_absolute():
        raise ValueError("folder_name must not be an absolute path")
    # Windows drive-relative paths like "C:foo" pass Path.is_absolute() as False.
    if ":" in folder_name:
        raise ValueError("folder_name must not contain ':'")

    root_resolved = Path(library_root).resolve()
    anime_dir = (root_resolved / folder_name).resolve()
    if not anime_dir.is_relative_to(root_resolved) or anime_dir == root_resolved:
        raise ValueError("folder_name escapes library_root")

    themes_dir = (anime_dir / THEMES_DIR_NAME).resolve()
    if not themes_dir.is_relative_to(root_resolved) or themes_dir.parent != anime_dir:
        raise ValueError("Themes path escapes library_root")
    return themes_dir


def _resolve_theme_file(themes_dir: Path, filename: str) -> Path:
    if not filename or "\x00" in filename:
        raise ValueError("Invalid filename")
    if filename in (".", "..") or "/" in filename or "\\" in filename or ":" in filename:
        raise ValueError("filename must not contain path separators")
    if Path(filename).is_absolute():
        raise ValueError("filename must not be an absolute path")

    themes_resolved = themes_dir.resolve()
    target = (themes_resolved / filename).resolve()
    if not target.is_relative_to(themes_resolved) or target.parent != themes_resolved:
        raise ValueError("filename escapes Themes directory")
    return target


def sanitize_windows_component(text: str, fallback: str = "") -> str:
    """Remove illegal Windows filename characters, control chars, and trailing dots/spaces."""
    cleaned = _ILLEGAL_WIN_CHARS_RE.sub(" ", text or "")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip().strip(". ")
    if not cleaned:
        return fallback
    return cleaned


def build_theme_filename(
    slug: str,
    song_title: str,
    tags: list[str] | str | None = None,
    kind: Literal["video", "audio"] = "video",
) -> str:
    """Build a Windows-safe theme filename like 'OP1 - Song Title [NC BD 1080p].webm'."""
    ext = ".ogg" if kind == "audio" else ".webm"

    raw_slug = (slug or "").strip()
    match = _SHORT_SLUG_RE.search(raw_slug)
    label = match.group(1).upper() if match else sanitize_windows_component(raw_slug, "Theme")

    clean_title = sanitize_windows_component(song_title, "")

    if isinstance(tags, str):
        tag_items = [sanitize_windows_component(part) for part in tags.split()]
    elif tags:
        tag_items = [sanitize_windows_component(str(part)) for part in tags]
    else:
        tag_items = []
    tag_str = " ".join(item for item in tag_items if item)
    suffix = f" [{tag_str}]" if tag_str else ""

    prefix = f"{label} - " if clean_title else label
    max_stem = MAX_FILENAME_UTF16_UNITS - _utf16_len(ext)
    # Reserve space for label prefix and tag suffix; truncate song title first if needed.
    title_budget = max_stem - _utf16_len(prefix) - _utf16_len(suffix)
    if clean_title and title_budget > 0:
        fitted_title = sanitize_windows_component(_truncate_utf16(clean_title, title_budget))
        stem = f"{prefix}{fitted_title}{suffix}" if fitted_title else f"{label}{suffix}"
    elif clean_title:
        stem = f"{label}{suffix}"
    else:
        stem = f"{label}{suffix}"

    if _utf16_len(stem) > max_stem:
        stem = sanitize_windows_component(_truncate_utf16(stem, max_stem), "theme")

    stem = stem.rstrip(". ")
    if not stem:
        stem = "theme"
    if stem.upper() in _RESERVED_WIN_NAMES:
        stem = f"_{stem}"

    return f"{stem}{ext}"


def format_theme_tags(video: dict) -> list[str]:
    """Derive human-readable quality tags from a normalized video entry."""
    tags: list[str] = []
    if video.get("nc"):
        tags.append("NC")
    source = str(video.get("source") or "").strip().upper()
    if source:
        tags.append(source)
    if video.get("subbed"):
        tags.append("Sub")
    res = video.get("resolution")
    if isinstance(res, int) and res > 0:
        tags.append(f"{res}p")
    return tags


def list_local_themes(library_root: Path | str, folder_name: str) -> list[dict]:
    """List downloaded files inside <library_root>/<folder_name>/Themes/, excluding .part files."""
    themes_dir = resolve_themes_dir(library_root, folder_name)
    if not themes_dir.is_dir():
        return []

    items: list[dict] = []
    with os.scandir(themes_dir) as it:
        for entry in it:
            if not entry.is_file():
                continue
            if entry.name.lower().endswith(".part"):
                continue
            ext = os.path.splitext(entry.name)[1].lower()
            stat = entry.stat()
            items.append({
                "filename": entry.name,
                "rel_path": f"{folder_name}/{THEMES_DIR_NAME}/{entry.name}",
                "size_bytes": stat.st_size,
                "kind": "audio" if ext in AUDIO_EXTS else "video",
            })

    items.sort(key=lambda item: item["filename"].lower())
    return items


def delete_local_theme(library_root: Path | str, folder_name: str, filename: str) -> dict:
    """Safely delete a single file inside <library_root>/<folder_name>/Themes/."""
    themes_dir = resolve_themes_dir(library_root, folder_name)
    target = _resolve_theme_file(themes_dir, filename)
    if not target.is_file():
        raise FileNotFoundError(f"Theme file not found: {filename}")
    target.unlink()
    return {
        "deleted": target.name,
        "rel_path": f"{folder_name}/{THEMES_DIR_NAME}/{target.name}",
    }


async def download_theme(
    library_root: Path | str,
    folder_name: str,
    slug: str,
    song_title: str,
    url: str,
    tags: list[str] | str | None = None,
    kind: Literal["video", "audio"] = "video",
) -> dict:
    """Stream an AnimeThemes media file atomically into <library_root>/<folder_name>/Themes/."""
    current_url = validate_media_url(url)
    themes_dir = resolve_themes_dir(library_root, folder_name)
    filename = build_theme_filename(slug, song_title, tags, kind)
    target = _resolve_theme_file(themes_dir, filename)
    part_path = target.with_name(f"{target.name}.part")

    themes_dir.mkdir(parents=True, exist_ok=True)
    timeout = httpx.Timeout(connect=15.0, read=60.0, write=30.0, pool=15.0)
    total_bytes = 0

    try:
        async with make_client(get_proxy_url(), follow_redirects=False, timeout=timeout) as client:
            for _ in range(MAX_REDIRECTS + 1):
                async with client.stream("GET", current_url) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            raise ValueError("Redirect response missing Location header")
                        # Re-validate every redirect target against the CDN host allowlist.
                        current_url = validate_media_url(urljoin(current_url, location))
                        continue

                    resp.raise_for_status()
                    content_len_raw = resp.headers.get("content-length")
                    if content_len_raw:
                        try:
                            if int(content_len_raw) > MAX_FILE_SIZE_BYTES:
                                raise ValueError(f"File exceeds {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB limit")
                        except ValueError as exc:
                            if "exceeds" in str(exc):
                                raise

                    with open(part_path, "wb") as fp:
                        async for chunk in resp.aiter_bytes(CHUNK_SIZE):
                            if not chunk:
                                continue
                            total_bytes += len(chunk)
                            if total_bytes > MAX_FILE_SIZE_BYTES:
                                raise ValueError(f"File exceeds {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB limit")
                            fp.write(chunk)
                    break
            else:
                raise ValueError("Too many redirects while downloading theme")

        os.replace(part_path, target)
    except BaseException:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise

    return {
        "filename": target.name,
        "rel_path": f"{folder_name}/{THEMES_DIR_NAME}/{target.name}",
        "size_bytes": total_bytes,
        "kind": kind,
    }
