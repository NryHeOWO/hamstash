"""Bilibili danmaku search, episode resolution, protobuf wire decoder, and XML fallback."""
from __future__ import annotations

import gzip
import html
import re
import xml.etree.ElementTree as ET
import zlib
from typing import Any

import httpx

from custom.config import get_custom_setting
from custom.services.danmaku_types import DanmakuError, DanmakuItem
from services import subtitles
from services.proxy import get_proxy_url, make_client

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

SEARCH_URL = "https://api.bilibili.com/x/web-interface/search/type"
PGC_SEASON_URL = "https://api.bilibili.com/pgc/view/web/season"
VIDEO_VIEW_URL = "https://api.bilibili.com/x/web-interface/view"
DM_SEG_URL = "https://api.bilibili.com/x/v2/dm/web/seg.so"
DM_XML_URL = "https://comment.bilibili.com/{cid}.xml"

MAX_SEGMENTS = 20
SUPPORTED_MODES = {1, 2, 3, 4, 5}

_RISK_CONTROL_MSG = (
    "Bilibili 触发风控拦截（-412/403），关键词搜索暂时不可用。"
    "请直接粘贴番剧链接或 ID（如 ep123456、ss12345、BV...），"
    "或在「设置 -> 自定义扩展」中配置 Bilibili Cookie 后重试。"
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_XML_ILLEGAL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_EP_RE = re.compile(r"(?<![0-9A-Za-z])ep(\d+)(?![0-9A-Za-z])", re.I)
_SS_RE = re.compile(r"(?<![0-9A-Za-z])ss(\d+)(?![0-9A-Za-z])", re.I)
_BV_RE = re.compile(r"(?<![0-9A-Za-z])(BV[0-9A-Za-z]{10})(?![0-9A-Za-z])")
_AV_RE = re.compile(r"(?<![0-9A-Za-z])av(\d+)(?![0-9A-Za-z])", re.I)
_CID_RE = re.compile(r"^cid[:=\s]?(\d+)$", re.I)
_DIGITS_RE = re.compile(r"^(\d{3,15})$")


def _clean_html_text(raw: Any) -> str:
    text = _HTML_TAG_RE.sub("", str(raw or ""))
    return html.unescape(text).strip()


def _normalize_cover(url: Any) -> str | None:
    value = str(url or "").strip()
    if not value:
        return None
    if value.startswith("//"):
        return f"https:{value}"
    return value


def _build_headers() -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "https://www.bilibili.com/",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    cookie = str(get_custom_setting("bilibili_cookie") or "").replace("\r", "").replace("\n", "").strip()
    if cookie:
        headers["Cookie"] = cookie
    return headers


def parse_bilibili_input(raw: str) -> tuple[str, str]:
    """Parse user query into (kind, value).

    Returns one of:
      ("ep", digits), ("ss", digits), ("bv", "BV..."), ("av", digits),
      ("cid", digits), ("num", digits), ("keyword", cleaned_text)
    """
    text = raw.strip()
    if not text:
        return ("keyword", "")
    if m := _CID_RE.match(text):
        return ("cid", m.group(1))
    if m := _EP_RE.search(text):
        return ("ep", m.group(1))
    if m := _SS_RE.search(text):
        return ("ss", m.group(1))
    if m := _BV_RE.search(text):
        return ("bv", m.group(1))
    if m := _AV_RE.search(text):
        return ("av", m.group(1))
    if m := _DIGITS_RE.match(text):
        return ("num", m.group(1))
    return ("keyword", text)


def _check_bili_response(response: httpx.Response, *, is_search: bool = False) -> dict[str, Any]:
    if response.status_code in (403, 412):
        raise DanmakuError(403, _RISK_CONTROL_MSG)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise DanmakuError(502, f"Bilibili 请求失败（HTTP {exc.response.status_code}）") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise DanmakuError(502, "Bilibili 返回了无法解析的数据") from exc
    if not isinstance(payload, dict):
        raise DanmakuError(502, "Bilibili 返回格式异常")
    code = payload.get("code")
    if code in (-412, -352, -403):
        raise DanmakuError(403, _RISK_CONTROL_MSG)
    if code != 0:
        msg = str(payload.get("message") or payload.get("msg") or f"错误码 {code}")
        if is_search and code == -400:
            raise DanmakuError(400, f"Bilibili 搜索参数错误：{msg}")
        raise DanmakuError(404 if code in (-404, 62002) else 502, f"Bilibili 接口返回错误：{msg}")
    return payload


def _parse_episode_num(title: str, long_title: str = "") -> float | None:
    stripped = title.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", stripped):
        try:
            return float(stripped)
        except ValueError:
            pass
    return subtitles.episode_number(f"{title} {long_title}".strip())


def _extract_pgc_episodes(result: dict[str, Any], preferred_ep_id: str | None = None) -> tuple[list[dict[str, Any]], str | None]:
    raw_eps = result.get("episodes")
    if not isinstance(raw_eps, list) or not raw_eps:
        sections = result.get("section")
        if isinstance(sections, list):
            raw_eps = []
            for sec in sections:
                if isinstance(sec, dict) and isinstance(sec.get("episodes"), list):
                    raw_eps.extend(sec["episodes"])
        else:
            raw_eps = []

    episodes: list[dict[str, Any]] = []
    matched_ep_cid: str | None = None
    for idx, ep in enumerate(raw_eps, start=1):
        if not isinstance(ep, dict):
            continue
        cid = ep.get("cid")
        if not cid:
            continue
        cid_str = str(cid)
        ep_id_str = str(ep.get("id") or "")
        short_title = str(ep.get("title") or idx).strip()
        long_title = str(ep.get("long_title") or ep.get("share_copy") or "").strip()
        duration_ms = ep.get("duration")
        duration_sec = (
            float(duration_ms) / 1000.0
            if isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool) and duration_ms > 0
            else None
        )
        badge = str(ep.get("badge") or "").strip()
        if preferred_ep_id and ep_id_str == preferred_ep_id:
            matched_ep_cid = cid_str
        episodes.append(
            {
                "episode_id": cid_str,
                "ep_id": ep_id_str or None,
                "index": short_title,
                "title": f"第{short_title}话" if re.fullmatch(r"\d+(?:\.\d+)?", short_title) else short_title,
                "long_title": long_title,
                "badge": badge,
                "episode_num": _parse_episode_num(short_title, long_title),
                "duration_sec": duration_sec,
            }
        )
    return episodes, matched_ep_cid


def _extract_ugc_episodes(data: dict[str, Any]) -> list[dict[str, Any]]:
    pages = data.get("pages")
    episodes: list[dict[str, Any]] = []
    if isinstance(pages, list) and pages:
        for page in pages:
            if not isinstance(page, dict) or not page.get("cid"):
                continue
            page_num = page.get("page") or (len(episodes) + 1)
            part = str(page.get("part") or f"P{page_num}").strip()
            dur = page.get("duration")
            duration_sec = (
                float(dur)
                if isinstance(dur, (int, float)) and not isinstance(dur, bool) and dur > 0
                else None
            )
            episodes.append(
                {
                    "episode_id": str(page["cid"]),
                    "ep_id": None,
                    "index": str(page_num),
                    "title": f"P{page_num}",
                    "long_title": part,
                    "badge": "",
                    "episode_num": float(page_num) if isinstance(page_num, (int, float)) else _parse_episode_num(part),
                    "duration_sec": duration_sec,
                }
            )
    elif data.get("cid"):
        dur = data.get("duration")
        episodes.append(
            {
                "episode_id": str(data["cid"]),
                "ep_id": None,
                "index": "1",
                "title": "P1",
                "long_title": str(data.get("title") or "").strip(),
                "badge": "",
                "episode_num": 1.0,
                "duration_sec": float(dur) if isinstance(dur, (int, float)) and dur > 0 else None,
            }
        )
    return episodes


async def search_bilibili(query: str) -> dict[str, Any]:
    """Search Bilibili bangumi by keyword or resolve direct ep/ss/BV/av/cid input."""
    kind, value = parse_bilibili_input(query)
    if not value:
        raise DanmakuError(400, "请输入关键词或 Bilibili 链接 / ID")

    headers = _build_headers()
    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            if kind in ("ep", "ss"):
                param = {"ep_id": value} if kind == "ep" else {"season_id": value}
                resp = await client.get(PGC_SEASON_URL, params=param)
                payload = _check_bili_response(resp)
                result = payload.get("result") or {}
                eps = result.get("episodes") if isinstance(result.get("episodes"), list) else []
                item_id = f"{kind}{value}"
                return {
                    "items": [
                        {
                            "source": "bilibili",
                            "id": item_id,
                            "title": str(result.get("season_title") or result.get("title") or item_id),
                            "cover": _normalize_cover(result.get("cover")),
                            "episode_count": len(eps) or None,
                            "subtitle": f"ss{result.get('season_id')}" if result.get("season_id") else item_id,
                            "direct": True,
                        }
                    ],
                    "warning": None,
                }

            if kind in ("bv", "av"):
                param = {"bvid": value} if kind == "bv" else {"aid": value}
                resp = await client.get(VIDEO_VIEW_URL, params=param)
                payload = _check_bili_response(resp)
                data = payload.get("data") or {}
                pages = data.get("pages") if isinstance(data.get("pages"), list) else []
                item_id = value if kind == "bv" else f"av{value}"
                return {
                    "items": [
                        {
                            "source": "bilibili",
                            "id": item_id,
                            "title": str(data.get("title") or item_id),
                            "cover": _normalize_cover(data.get("pic")),
                            "episode_count": len(pages) or 1,
                            "subtitle": str(data.get("bvid") or item_id),
                            "direct": True,
                        }
                    ],
                    "warning": None,
                }

            if kind == "cid":
                return {
                    "items": [
                        {
                            "source": "bilibili",
                            "id": f"cid:{value}",
                            "title": f"直接指定 CID {value}",
                            "cover": None,
                            "episode_count": 1,
                            "subtitle": f"cid={value}",
                            "direct": True,
                        }
                    ],
                    "warning": None,
                }

            if kind == "num":
                # Try resolving raw numeric input as ep_id first; otherwise treat as direct CID.
                try:
                    resp = await client.get(PGC_SEASON_URL, params={"ep_id": value})
                    if resp.status_code == 200:
                        payload = resp.json()
                        if isinstance(payload, dict) and payload.get("code") == 0 and isinstance(payload.get("result"), dict):
                            result = payload["result"]
                            eps = result.get("episodes") if isinstance(result.get("episodes"), list) else []
                            return {
                                "items": [
                                    {
                                        "source": "bilibili",
                                        "id": f"ep{value}",
                                        "title": str(result.get("season_title") or result.get("title") or f"ep{value}"),
                                        "cover": _normalize_cover(result.get("cover")),
                                        "episode_count": len(eps) or None,
                                        "subtitle": f"ep{value}",
                                        "direct": True,
                                    }
                                ],
                                "warning": None,
                            }
                except (httpx.HTTPError, ValueError):
                    pass
                return {
                    "items": [
                        {
                            "source": "bilibili",
                            "id": f"cid:{value}",
                            "title": f"直接指定 CID {value}",
                            "cover": None,
                            "episode_count": 1,
                            "subtitle": f"cid={value}",
                            "direct": True,
                        }
                    ],
                    "warning": None,
                }

            # Keyword search
            resp = await client.get(
                SEARCH_URL,
                params={"search_type": "media_bangumi", "keyword": value},
            )
            payload = _check_bili_response(resp, is_search=True)
            data = payload.get("data") or {}
            raw_list = data.get("result") if isinstance(data.get("result"), list) else []
            items: list[dict[str, Any]] = []
            for entry in raw_list:
                if not isinstance(entry, dict):
                    continue
                season_id = entry.get("season_id")
                if not season_id:
                    continue
                eps = entry.get("eps") if isinstance(entry.get("eps"), list) else []
                ep_count = len(eps) or (int(entry["ep_size"]) if isinstance(entry.get("ep_size"), int) else None)
                meta_parts = [
                    str(entry.get("areas") or "").strip(),
                    str(entry.get("styles") or "").strip(),
                    str(entry.get("season_type_name") or "").strip(),
                ]
                subtitle = " · ".join(part for part in meta_parts if part) or f"ss{season_id}"
                items.append(
                    {
                        "source": "bilibili",
                        "id": f"ss{season_id}",
                        "title": _clean_html_text(entry.get("title")),
                        "cover": _normalize_cover(entry.get("cover")),
                        "episode_count": ep_count,
                        "subtitle": subtitle,
                        "direct": False,
                    }
                )
            return {"items": items, "warning": None}
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        raise DanmakuError(502, f"连接 Bilibili 失败，请检查网络或代理设置（{exc.__class__.__name__}）") from exc


async def get_bilibili_episodes(target_id: str) -> dict[str, Any]:
    """Fetch episode list for a Bilibili ss/ep/BV/av/cid identifier."""
    kind, value = parse_bilibili_input(target_id)
    if kind == "keyword" or not value:
        raise DanmakuError(400, "无效的 Bilibili 番剧或视频 ID")

    if kind == "cid":
        return {
            "title": f"CID {value}",
            "episodes": [
                {
                    "episode_id": value,
                    "ep_id": None,
                    "index": "1",
                    "title": f"CID {value}",
                    "long_title": "",
                    "badge": "",
                    "episode_num": None,
                    "duration_sec": None,
                }
            ],
            "direct_episode_id": value,
            "warning": None,
        }

    headers = _build_headers()
    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            if kind in ("ss", "ep"):
                params = {"season_id": value} if kind == "ss" else {"ep_id": value}
                resp = await client.get(PGC_SEASON_URL, params=params)
                payload = _check_bili_response(resp)
                result = payload.get("result") or {}
                episodes, matched_cid = _extract_pgc_episodes(result, preferred_ep_id=value if kind == "ep" else None)
                return {
                    "title": str(result.get("season_title") or result.get("title") or target_id),
                    "episodes": episodes,
                    "direct_episode_id": matched_cid,
                    "warning": None,
                }

            if kind in ("bv", "av"):
                params = {"bvid": value} if kind == "bv" else {"aid": value}
                resp = await client.get(VIDEO_VIEW_URL, params=params)
                payload = _check_bili_response(resp)
                data = payload.get("data") or {}
                episodes = _extract_ugc_episodes(data)
                return {
                    "title": str(data.get("title") or target_id),
                    "episodes": episodes,
                    "direct_episode_id": episodes[0]["episode_id"] if len(episodes) == 1 else None,
                    "warning": None,
                }

            # kind == "num": try ep_id first, fall back to raw cid
            try:
                resp = await client.get(PGC_SEASON_URL, params={"ep_id": value})
                if resp.status_code == 200:
                    payload = resp.json()
                    if isinstance(payload, dict) and payload.get("code") == 0 and isinstance(payload.get("result"), dict):
                        result = payload["result"]
                        episodes, matched_cid = _extract_pgc_episodes(result, preferred_ep_id=value)
                        if episodes:
                            return {
                                "title": str(result.get("season_title") or result.get("title") or f"ep{value}"),
                                "episodes": episodes,
                                "direct_episode_id": matched_cid,
                                "warning": None,
                            }
            except (httpx.HTTPError, ValueError):
                pass
            return {
                "title": f"CID {value}",
                "episodes": [
                    {
                        "episode_id": value,
                        "ep_id": None,
                        "index": "1",
                        "title": f"CID {value}",
                        "long_title": "",
                        "badge": "",
                        "episode_num": None,
                        "duration_sec": None,
                    }
                ],
                "direct_episode_id": value,
                "warning": None,
            }
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        raise DanmakuError(502, f"获取 Bilibili 分集列表失败（{exc.__class__.__name__}）") from exc


# ---------------------------------------------------------------------------
# Pure-Python Protobuf Wire Decoder for DmSegMobileReply / DanmakuElem
# ---------------------------------------------------------------------------

def _read_varint(buf: bytes, pos: int, end: int) -> tuple[int, int]:
    result = 0
    shift = 0
    for _ in range(10):
        if pos >= end:
            raise ValueError("Truncated protobuf varint")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
    raise ValueError("Protobuf varint exceeds 64 bits")


def _to_signed_int32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def _skip_field(buf: bytes, pos: int, end: int, wire_type: int, depth: int = 0) -> int:
    if wire_type == 0:
        _, pos = _read_varint(buf, pos, end)
        return pos
    if wire_type == 1:
        if pos + 8 > end:
            raise ValueError("Truncated 64-bit protobuf field")
        return pos + 8
    if wire_type == 2:
        length, pos = _read_varint(buf, pos, end)
        if length < 0 or pos + length > end:
            raise ValueError("Truncated length-delimited protobuf field")
        return pos + length
    if wire_type == 3:
        if depth >= 16:
            raise ValueError("Protobuf group nesting too deep")
        while pos < end:
            tag, pos = _read_varint(buf, pos, end)
            sub_wt = tag & 0x07
            if sub_wt == 4:
                return pos
            pos = _skip_field(buf, pos, end, sub_wt, depth + 1)
        raise ValueError("Unterminated protobuf group")
    if wire_type == 5:
        if pos + 4 > end:
            raise ValueError("Truncated 32-bit protobuf field")
        return pos + 4
    raise ValueError(f"Unsupported protobuf wire type: {wire_type}")


def _decode_danmaku_elem(buf: bytes, start: int, end: int) -> DanmakuItem | None:
    pos = start
    progress_ms = 0
    mode = 1
    fontsize = 25
    color = 0xFFFFFF
    content = ""

    while pos < end:
        tag, pos = _read_varint(buf, pos, end)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 0:
            raise ValueError("Invalid protobuf field number 0")

        if field_num == 2 and wire_type == 0:
            raw_val, pos = _read_varint(buf, pos, end)
            progress_ms = _to_signed_int32(raw_val)
        elif field_num == 3 and wire_type == 0:
            raw_val, pos = _read_varint(buf, pos, end)
            mode = _to_signed_int32(raw_val)
        elif field_num == 4 and wire_type == 0:
            raw_val, pos = _read_varint(buf, pos, end)
            fontsize = _to_signed_int32(raw_val)
        elif field_num == 5 and wire_type == 0:
            raw_val, pos = _read_varint(buf, pos, end)
            color = raw_val & 0xFFFFFF
        elif field_num == 7 and wire_type == 2:
            length, pos = _read_varint(buf, pos, end)
            if pos + length > end:
                raise ValueError("Truncated DanmakuElem.content")
            content = buf[pos : pos + length].decode("utf-8", errors="replace")
            pos += length
        else:
            pos = _skip_field(buf, pos, end, wire_type)

    cleaned = content.strip()
    if not cleaned or mode not in SUPPORTED_MODES or progress_ms < 0:
        return None
    if fontsize <= 0:
        fontsize = 25
    return DanmakuItem(
        time_sec=progress_ms / 1000.0,
        mode=mode,
        font_size=fontsize,
        color_rgb=color,
        text=cleaned,
    )


def decode_dm_seg_mobile_reply(data: bytes) -> list[DanmakuItem]:
    """Decode Bilibili DmSegMobileReply protobuf wire bytes into DanmakuItem list."""
    items: list[DanmakuItem] = []
    pos = 0
    end = len(data)
    while pos < end:
        tag, pos = _read_varint(data, pos, end)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 0:
            raise ValueError("Invalid protobuf field number 0")
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint(data, pos, end)
            if pos + length > end:
                raise ValueError("Truncated DanmakuElem message")
            item = _decode_danmaku_elem(data, pos, pos + length)
            if item is not None:
                items.append(item)
            pos += length
        else:
            pos = _skip_field(data, pos, end, wire_type)
    return items


# ---------------------------------------------------------------------------
# XML Fallback Decoder (plain / gzip / raw deflate / zlib)
# ---------------------------------------------------------------------------

def _decompress_xml_bytes(raw: bytes) -> bytes:
    if not raw:
        return b""
    stripped = raw.lstrip()
    if stripped.startswith((b"<", b"\xef\xbb\xbf<")):
        return raw
    if raw.startswith(b"\x1f\x8b"):
        return gzip.decompress(raw)
    for wbits in (-zlib.MAX_WBITS, zlib.MAX_WBITS, 16 + zlib.MAX_WBITS):
        try:
            return zlib.decompress(raw, wbits)
        except zlib.error:
            continue
    return raw


def parse_bilibili_xml(raw: bytes) -> list[DanmakuItem]:
    """Parse Bilibili comment XML (<d p="...">text</d>), handling compressed streams."""
    decompressed = _decompress_xml_bytes(raw)
    if not decompressed:
        return []
    text = decompressed.decode("utf-8-sig", errors="replace")
    text = _XML_ILLEGAL_CHARS_RE.sub("", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid Bilibili XML danmaku: {exc}") from exc

    items: list[DanmakuItem] = []
    for elem in root.iter("d"):
        p_attr = elem.attrib.get("p")
        content = (elem.text or "").strip()
        if not p_attr or not content:
            continue
        parts = p_attr.split(",")
        if len(parts) < 4:
            continue
        try:
            time_sec = float(parts[0])
            mode = int(parts[1])
            font_size = int(float(parts[2]))
            color_rgb = int(parts[3]) & 0xFFFFFF
        except ValueError:
            continue
        if mode not in SUPPORTED_MODES or time_sec < 0:
            continue
        if font_size <= 0:
            font_size = 25
        items.append(
            DanmakuItem(
                time_sec=time_sec,
                mode=mode,
                font_size=font_size,
                color_rgb=color_rgb,
                text=content,
            )
        )
    items.sort(key=lambda item: item.time_sec)
    return items


def _looks_like_json_error(body: bytes) -> bool:
    stripped = body.lstrip()
    return stripped.startswith(b"{") and stripped.endswith(b"}")


async def fetch_bilibili_danmaku(cid: str | int) -> list[DanmakuItem]:
    """Fetch Bilibili danmaku via protobuf seg.so (up to 20 segments), falling back to XML."""
    cid_str = str(cid).strip()
    if m := _CID_RE.match(cid_str):
        cid_str = m.group(1)
    if not cid_str.isdigit():
        raise DanmakuError(400, f"无效的 Bilibili CID：{cid}")

    headers = _build_headers()
    all_items: list[DanmakuItem] = []
    use_xml_fallback = False

    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            for seg_idx in range(1, MAX_SEGMENTS + 1):
                try:
                    resp = await client.get(
                        DM_SEG_URL,
                        params={"type": 1, "oid": cid_str, "segment_index": seg_idx},
                    )
                except httpx.HTTPError:
                    if seg_idx == 1:
                        use_xml_fallback = True
                    break

                if resp.status_code in (404, 304):
                    if seg_idx == 1:
                        use_xml_fallback = True
                    break
                if resp.status_code != 200:
                    if seg_idx == 1:
                        use_xml_fallback = True
                    break

                body = resp.content
                if not body or _looks_like_json_error(body):
                    if seg_idx == 1:
                        use_xml_fallback = True
                    break

                try:
                    seg_items = decode_dm_seg_mobile_reply(body)
                except ValueError:
                    if seg_idx == 1:
                        use_xml_fallback = True
                    break

                all_items.extend(seg_items)

            if use_xml_fallback:
                xml_resp = await client.get(DM_XML_URL.format(cid=cid_str))
                if xml_resp.status_code in (403, 412):
                    raise DanmakuError(403, _RISK_CONTROL_MSG)
                xml_resp.raise_for_status()
                try:
                    all_items = parse_bilibili_xml(xml_resp.content)
                except ValueError as exc:
                    raise DanmakuError(502, "Bilibili 弹幕 XML 解析失败") from exc
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        raise DanmakuError(502, f"下载 Bilibili 弹幕失败（{exc.__class__.__name__}）") from exc

    all_items.sort(key=lambda item: item.time_sec)
    return all_items
