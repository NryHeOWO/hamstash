"""Unit tests for Bilibili & Bahamut danmaku fetchers, ASS renderer, non-destructive merge, and router."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest import mock
import zlib

from fastapi import FastAPI, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from custom.routers.danmaku import (
    DanmakuBatchStatusRequest,
    DanmakuDownloadRequest,
    DanmakuSearchRequest,
    batch_danmaku_status,
    download_danmaku,
    get_danmaku_context,
    list_danmaku_episodes,
    list_existing_subs,
    router as danmaku_router,
    search_danmaku,
)
from custom.services import (
    danmaku_ass,
    danmaku_bahamut,
    danmaku_bilibili,
    danmaku_mappings,
    danmaku_titles,
)
from custom.services.danmaku_types import DanmakuError, DanmakuItem, DanmakuOptions
from database import Base
import models


# ---------------------------------------------------------------------------
# Minimal Protobuf Wire Encoder helpers for deterministic test vectors
# ---------------------------------------------------------------------------

def _pb_varint(val: int) -> bytes:
    if val < 0:
        val &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _pb_tag(field_num: int, wire_type: int) -> bytes:
    return _pb_varint((field_num << 3) | wire_type)


def _pb_len_delimited(field_num: int, payload: bytes) -> bytes:
    return _pb_tag(field_num, 2) + _pb_varint(len(payload)) + payload


def _pb_varint_field(field_num: int, val: int) -> bytes:
    return _pb_tag(field_num, 0) + _pb_varint(val)


def _pb_fixed64_field(field_num: int, val: int) -> bytes:
    return _pb_tag(field_num, 1) + struct.pack("<Q", val)


def _pb_fixed32_field(field_num: int, val: int) -> bytes:
    return _pb_tag(field_num, 5) + struct.pack("<I", val)


def _encode_danmaku_elem(
    *,
    elem_id: int = 9999999999,
    progress_ms: int,
    mode: int,
    fontsize: int,
    color: int,
    content: str,
    extra_unknown: bytes = b"",
) -> bytes:
    body = bytearray()
    body.extend(_pb_varint_field(1, elem_id))
    body.extend(_pb_varint_field(2, progress_ms))
    body.extend(_pb_varint_field(3, mode))
    body.extend(_pb_varint_field(4, fontsize))
    body.extend(_pb_varint_field(5, color))
    body.extend(_pb_len_delimited(6, b"deadbeef"))
    body.extend(_pb_len_delimited(7, content.encode("utf-8")))
    body.extend(_pb_varint_field(8, 1700000000))
    body.extend(extra_unknown)
    return bytes(body)


class _FakeResponse:
    def __init__(self, status_code: int = 200, *, content: bytes = b"", json_data=None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data
        if content:
            self.content = content
            self.text = text or content.decode("utf-8", errors="replace")
        elif text:
            self.text = text
            self.content = text.encode("utf-8")
        else:
            self.content = b""
            self.text = ""

    def json(self):
        if self._json_data is not None:
            return self._json_data
        import json as _json
        return _json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            req = httpx.Request("GET", "https://example.invalid/")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("mock error", request=req, response=resp)


class _FakeAsyncClient:
    def __init__(self, handler):
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, params=None, headers=None):
        return self._handler("GET", url, params=params, data=None, headers=headers)

    async def post(self, url, data=None, params=None, headers=None):
        return self._handler("POST", url, params=params, data=data, headers=headers)


class BilibiliDanmakuTests(unittest.TestCase):
    def test_parse_bilibili_inputs(self) -> None:
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("https://www.bilibili.com/bangumi/play/ep789012?from=search"), ("ep", "789012"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("https://www.bilibili.com/bangumi/play/ss45678"), ("ss", "45678"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("https://www.bilibili.com/video/BV1xx411c7mD/"), ("bv", "BV1xx411c7mD"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("av170001"), ("av", "170001"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("cid:9876543"), ("cid", "9876543"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("12345678"), ("num", "12345678"))
        self.assertEqual(danmaku_bilibili.parse_bilibili_input("葬送的芙莉莲"), ("keyword", "葬送的芙莉莲"))

    def test_protobuf_decoder_multibyte_cjk_and_unknown_fields(self) -> None:
        unknown_inside = (
            _pb_fixed64_field(20, 0x0102030405060708)
            + _pb_fixed32_field(21, 0xDEADBEEF)
            + _pb_len_delimited(22, b"ignored-nested")
            + _pb_varint_field(23, 42)
        )
        elem1 = _encode_danmaku_elem(
            progress_ms=123456,  # multi-byte varint -> 123.456s
            mode=1,
            fontsize=25,
            color=0xFF6600,      # multi-byte varint
            content="前方高能！彈幕測試 🎉",
            extra_unknown=unknown_inside,
        )
        elem2 = _encode_danmaku_elem(
            progress_ms=5000,
            mode=5,
            fontsize=36,
            color=0x00FFAA,
            content="頂部固定字幕",
        )
        elem_unsupported_mode = _encode_danmaku_elem(
            progress_ms=8000,
            mode=7,
            fontsize=25,
            color=0xFFFFFF,
            content="高級彈幕跳過",
        )
        reply = (
            _pb_len_delimited(1, elem1)
            + _pb_varint_field(2, 1)                       # unknown top-level varint
            + _pb_fixed64_field(3, 123456789)              # unknown top-level 64-bit
            + _pb_fixed32_field(4, 98765)                  # unknown top-level 32-bit
            + _pb_len_delimited(5, b"extra-top-payload")   # unknown top-level length-delimited
            + _pb_len_delimited(1, elem2)
            + _pb_len_delimited(1, elem_unsupported_mode)
        )

        items = danmaku_bilibili.decode_dm_seg_mobile_reply(reply)
        self.assertEqual(len(items), 2)
        self.assertAlmostEqual(items[0].time_sec, 123.456, places=3)
        self.assertEqual(items[0].mode, 1)
        self.assertEqual(items[0].font_size, 25)
        self.assertEqual(items[0].color_rgb, 0xFF6600)
        self.assertEqual(items[0].text, "前方高能！彈幕測試 🎉")
        self.assertEqual(items[1].mode, 5)
        self.assertEqual(items[1].text, "頂部固定字幕")

        with self.assertRaises(ValueError):
            danmaku_bilibili.decode_dm_seg_mobile_reply(b"\x0a\x20truncated")

    def test_xml_parser_plain_raw_deflate_zlib_and_gzip(self) -> None:
        xml_str = (
            '<?xml version="1.0" encoding="UTF-8"?><i>'
            '<d p="12.500,1,25,16711680,1700000000,0,abc,1">赤色彈幕\x07</d>'
            '<d p="3.2,4,18,65280,1700000001,0,def,2">底部綠色</d>'
            '<d p="20.0,7,25,16777215,1700000002,0,ghi,3">跳過模式7</d>'
            '</i>'
        )
        xml_bytes = xml_str.encode("utf-8")

        compressor = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-zlib.MAX_WBITS)
        raw_deflate = compressor.compress(xml_bytes) + compressor.flush()
        zlib_bytes = zlib.compress(xml_bytes)
        gzip_bytes = gzip.compress(xml_bytes)

        for label, payload in [
            ("plain", xml_bytes),
            ("raw_deflate", raw_deflate),
            ("zlib", zlib_bytes),
            ("gzip", gzip_bytes),
        ]:
            with self.subTest(encoding=label):
                items = danmaku_bilibili.parse_bilibili_xml(payload)
                self.assertEqual(len(items), 2)
                self.assertAlmostEqual(items[0].time_sec, 3.2, places=2)
                self.assertEqual(items[0].mode, 4)
                self.assertEqual(items[0].color_rgb, 0x00FF00)
                self.assertAlmostEqual(items[1].time_sec, 12.5, places=2)
                self.assertEqual(items[1].color_rgb, 0xFF0000)
                self.assertEqual(items[1].text, "赤色彈幕")

    def test_bilibili_seg_fallback_to_xml_and_risk_control(self) -> None:
        xml_bytes = zlib.compress(b'<i><d p="10.0,1,25,16777215,0,0,0,1">XML Fallback OK</d></i>')

        def handler(method, url, params=None, data=None, headers=None):
            if "seg.so" in url:
                return _FakeResponse(404)
            if "comment.bilibili.com" in url:
                return _FakeResponse(200, content=xml_bytes)
            if "search/type" in url:
                return _FakeResponse(200, json_data={"code": -412, "message": "request was banned"})
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch("custom.services.danmaku_bilibili.make_client", return_value=_FakeAsyncClient(handler)):
            items = asyncio.run(danmaku_bilibili.fetch_bilibili_danmaku("555666"))
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].text, "XML Fallback OK")

            with self.assertRaises(DanmakuError) as ctx:
                asyncio.run(danmaku_bilibili.search_bilibili("葬送的芙莉莲"))
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("Cookie", ctx.exception.detail)

    def test_bilibili_multi_segment_protobuf_fetch_and_cap(self) -> None:
        seg1 = _pb_len_delimited(1, _encode_danmaku_elem(progress_ms=30000, mode=1, fontsize=25, color=0xFFFFFF, content="Seg1"))
        seg2 = _pb_len_delimited(1, _encode_danmaku_elem(progress_ms=400000, mode=1, fontsize=25, color=0x00FF00, content="Seg2"))
        seen_indices: list[int] = []

        def handler(method, url, params=None, data=None, headers=None):
            idx = int(params["segment_index"])
            seen_indices.append(idx)
            if idx == 1:
                return _FakeResponse(200, content=seg1)
            if idx == 2:
                return _FakeResponse(200, content=seg2)
            return _FakeResponse(200, content=b"")

        with mock.patch("custom.services.danmaku_bilibili.make_client", return_value=_FakeAsyncClient(handler)):
            items = asyncio.run(danmaku_bilibili.fetch_bilibili_danmaku("112233"))
        self.assertEqual(seen_indices, [1, 2, 3])
        self.assertEqual([item.text for item in items], ["Seg1", "Seg2"])


class BahamutDanmakuTests(unittest.TestCase):
    def test_parse_bahamut_inputs_and_html(self) -> None:
        self.assertEqual(
            danmaku_bahamut.parse_bahamut_input("https://ani.gamer.com.tw/animeVideo.php?sn=38123"),
            ("sn", "38123"),
        )
        self.assertEqual(
            danmaku_bahamut.parse_bahamut_input("https://ani.gamer.com.tw/animeRef.php?sn=99887"),
            ("ref_sn", "99887"),
        )
        self.assertEqual(
            danmaku_bahamut.parse_bahamut_input("ref:114196"),
            ("ref_sn", "114196"),
        )
        self.assertEqual(danmaku_bahamut.parse_bahamut_input("38123"), ("sn", "38123"))
        self.assertEqual(danmaku_bahamut.parse_bahamut_input("膽大黨"), ("keyword", "膽大黨"))

        ep_html = """
        <html><head><title>測試動畫 [1] 線上看 - 巴哈姆特動畫瘋</title></head>
        <body>
          <div class="anime_name"><h1>測試動畫</h1></div>
          <section class="season">
            <ul>
              <li><a href="?sn=1001" data-ani-video-sn="1001">1</a></li>
              <li><a href="?sn=1002" data-ani-video-sn="1002">2</a></li>
              <li><a href="?sn=1003">3.5</a></li>
            </ul>
          </section>
        </body></html>
        """
        parsed = danmaku_bahamut.parse_bahamut_episodes_html(ep_html, "1002")
        self.assertEqual(parsed["title"], "測試動畫")
        self.assertEqual(parsed["direct_episode_id"], "1002")
        self.assertEqual([e["episode_id"] for e in parsed["episodes"]], ["1001", "1002", "1003"])
        self.assertEqual([e["episode_num"] for e in parsed["episodes"]], [1.0, 2.0, 3.5])

        search_html = """
        <div class="theme-list-block">
          <a class="theme-list-main" href="animeRef.php?sn=44556">
            <img class="theme-img" data-src="https://p2.bahamut.com.tw/B/2KU/01.JPG" />
            <p class="theme-name">膽大黨</p>
            <p class="theme-time">年份：2024/10</p>
            <span class="theme-number">共12集</span>
          </a>
        </div>
        """
        results = danmaku_bahamut.parse_bahamut_search_html(search_html)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "ref:44556")
        self.assertEqual(results[0]["title"], "膽大黨")
        self.assertEqual(results[0]["episode_count"], 12)
        self.assertEqual(results[0]["subtitle"], "年份：2024/10")

    def test_bahamut_search_empty_does_not_scrape_sidebar_or_promo(self) -> None:
        html = """
        <html><body>
          <div class="big_content">
            <a class="a-mercy-d" href="https://ani.gamer.com.tw/animeVideo.php?sn=53395"></a>
          </div>
          <div class="animate-theme-list">
            <div class="theme-list-block"><p>沒有搜尋到動畫</p></div>
          </div>
          <aside class="sidebar">
            <a href="https://ani.gamer.com.tw/animeVideo.php?sn=48430">推薦動畫</a>
          </aside>
        </body></html>
        """
        self.assertEqual(danmaku_bahamut.parse_bahamut_search_html(html), [])
        self.assertEqual(danmaku_bahamut.parse_bahamut_search_html("<html><body><a href='animeVideo.php?sn=1'>x</a></body></html>"), [])

    def test_bahamut_search_auto_converts_simplified_to_traditional(self) -> None:
        seen_keywords: list[str] = []
        hit_html = """
        <div class="animate-theme-list"><div class="theme-list-block">
          <a class="theme-list-main" href="animeRef.php?sn=114196">
            <p class="theme-name">FX 戰士久留美</p>
            <p class="theme-time">年份：2026/10</p>
            <span class="theme-number">共12集</span>
          </a>
        </div></div>
        """
        empty_html = '<div class="animate-theme-list"><div class="theme-list-block">沒有搜尋到動畫</div></div>'

        def handler(method, url, params=None, data=None, headers=None):
            kw = (params or {}).get("keyword", "")
            seen_keywords.append(kw)
            if kw == "FX戰士久留美":
                return _FakeResponse(200, text=hit_html)
            return _FakeResponse(200, text=empty_html)

        with mock.patch("custom.services.danmaku_bahamut.make_client", return_value=_FakeAsyncClient(handler)):
            res = asyncio.run(danmaku_bahamut.search_bahamut("FX战士久留美"))
        self.assertEqual(seen_keywords, ["FX戰士久留美"])
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["id"], "ref:114196")
        self.assertEqual(res["items"][0]["title"], "FX 戰士久留美")

        # Space-collapsed retry when first query returns empty.
        seen_keywords.clear()
        def handler_retry(method, url, params=None, data=None, headers=None):
            kw = (params or {}).get("keyword", "")
            seen_keywords.append(kw)
            if kw == "FX戰士久留美":
                return _FakeResponse(200, text=hit_html)
            return _FakeResponse(200, text=empty_html)

        with mock.patch("custom.services.danmaku_bahamut.make_client", return_value=_FakeAsyncClient(handler_retry)):
            res2 = asyncio.run(danmaku_bahamut.search_bahamut("FX 战士久留美"))
        self.assertEqual(seen_keywords, ["FX 戰士久留美", "FX戰士久留美"])
        self.assertEqual(res2["items"][0]["id"], "ref:114196")

    def test_bahamut_animeref_follows_redirect_to_episodes(self) -> None:
        ep_html = """
        <html><head><title>FX 戰士久留美 [1] 線上看 - 巴哈姆特動畫瘋</title></head>
        <body>
          <div class="anime_name"><h1>FX 戰士久留美</h1></div>
          <section class="season"><ul>
            <li><a href="?sn=51705" data-ani-video-sn="51705">1</a></li>
            <li><a href="?sn=51706" data-ani-video-sn="51706">2</a></li>
          </ul></section>
        </body></html>
        """
        requested: list[tuple[str, dict | None]] = []

        class _RedirectResp(_FakeResponse):
            def __init__(self, status_code, text, final_url):
                super().__init__(status_code, text=text)
                self.url = final_url

        def handler(method, url, params=None, data=None, headers=None):
            requested.append((url, params))
            self.assertIn("animeRef.php", url)
            self.assertEqual(params, {"sn": "114196"})
            return _RedirectResp(200, ep_html, "https://ani.gamer.com.tw/animeVideo.php?sn=51705")

        with mock.patch("custom.services.danmaku_bahamut.make_client", return_value=_FakeAsyncClient(handler)):
            res = asyncio.run(danmaku_bahamut.get_bahamut_episodes("ref:114196"))
            res_url = asyncio.run(danmaku_bahamut.get_bahamut_episodes("https://ani.gamer.com.tw/animeRef.php?sn=114196"))
        self.assertEqual(len(requested), 2)
        self.assertEqual(res["title"], "FX 戰士久留美")
        self.assertEqual(res["direct_episode_id"], "51705")
        self.assertEqual([ep["episode_id"] for ep in res["episodes"]], ["51705", "51706"])
        self.assertEqual([ep["episode_id"] for ep in res_url["episodes"]], ["51705", "51706"])

    def test_bahamut_system_message_and_geoblock_raise_error_not_fake_episode(self) -> None:
        sys_html = """
        <html><head><title>巴哈姆特電玩資訊站 - 系統訊息</title></head>
        <body><div class="msg_box"><h3>訊息</h3><p>目前無此動畫或動畫授權已到期！</p><button>確定</button></div></body></html>
        """
        with self.assertRaises(DanmakuError) as ctx_sys:
            danmaku_bahamut.parse_bahamut_episodes_html(sys_html, "114196")
        self.assertEqual(ctx_sys.exception.status_code, 404)
        self.assertIn("目前無此動畫或動畫授權已到期", ctx_sys.exception.detail)

        geo_html = """
        <html><head><title>巴哈姆特電玩資訊站 - 系統訊息</title></head>
        <body><div class="msg_box"><p>很抱歉，您目前所在的地區無法觀看此影片</p></div></body></html>
        """
        with self.assertRaises(DanmakuError) as ctx_geo:
            danmaku_bahamut.parse_bahamut_episodes_html(geo_html, "51705")
        self.assertEqual(ctx_geo.exception.status_code, 403)
        self.assertIn("台灣節點代理", ctx_geo.exception.detail)

    def test_parse_both_bahamut_json_formats(self) -> None:
        # Format A: {text, color (#HEX), size (0/1/2), position (0=scroll,1=top,2=bottom), time (deciseconds)}
        fmt_a = {
            "data": {
                "danmu": [
                    {"text": "滾動彈幕", "color": "#FFFFFF", "size": 1, "position": 0, "time": 125},
                    {"text": "頂部紅字", "color": "#FF0000", "size": 2, "position": 1, "time": 50},
                    {"text": "底部小字", "color": "#00FF00", "size": 0, "position": 2, "time": 200},
                ]
            }
        }
        items_a = danmaku_bahamut.parse_bahamut_danmaku_json(fmt_a)
        self.assertEqual(len(items_a), 3)
        self.assertAlmostEqual(items_a[0].time_sec, 5.0)
        self.assertEqual(items_a[0].mode, 5)  # top
        self.assertEqual(items_a[0].font_size, 36)
        self.assertEqual(items_a[0].color_rgb, 0xFF0000)

        self.assertAlmostEqual(items_a[1].time_sec, 12.5)
        self.assertEqual(items_a[1].mode, 1)  # scroll
        self.assertEqual(items_a[1].font_size, 25)

        self.assertAlmostEqual(items_a[2].time_sec, 20.0)
        self.assertEqual(items_a[2].mode, 4)  # bottom
        self.assertEqual(items_a[2].font_size, 18)
        self.assertEqual(items_a[2].color_rgb, 0x00FF00)

        # Format B: {c: "time,mode,size,color,...", m: "text"}
        fmt_b = [
            {"c": "45.5,4,25,16776960,1700000000", "m": "FormatB 底部黃色"},
            {"c": "10.0,1,25,#3366FF", "m": "FormatB 藍色滾動"},
        ]
        items_b = danmaku_bahamut.parse_bahamut_danmaku_json(fmt_b)
        self.assertEqual(len(items_b), 2)
        self.assertAlmostEqual(items_b[0].time_sec, 10.0)
        self.assertEqual(items_b[0].mode, 1)
        self.assertEqual(items_b[0].color_rgb, 0x3366FF)
        self.assertAlmostEqual(items_b[1].time_sec, 45.5)
        self.assertEqual(items_b[1].mode, 4)
        self.assertEqual(items_b[1].color_rgb, 0xFFFF00)

    def test_bahamut_ajax_fallback_to_api_and_cloudflare_search(self) -> None:
        def handler(method, url, params=None, data=None, headers=None):
            if "danmuGet.php" in url:
                return _FakeResponse(403, text="<html>Just a moment... Cloudflare</html>")
            if "api.gamer.com.tw/anime/v1/danmu.php" in url:
                return _FakeResponse(
                    200,
                    json_data={"data": {"danmu": [{"text": "API Fallback", "color": "#FFFFFF", "size": 1, "position": 0, "time": 30}]}},
                )
            if "search.php" in url:
                return _FakeResponse(403, text="Attention Required! | Cloudflare")
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch("custom.services.danmaku_bahamut.make_client", return_value=_FakeAsyncClient(handler)):
            items = asyncio.run(danmaku_bahamut.fetch_bahamut_danmaku("38123"))
            self.assertEqual(len(items), 1)
            self.assertAlmostEqual(items[0].time_sec, 3.0)
            self.assertEqual(items[0].text, "API Fallback")

            with self.assertRaises(DanmakuError) as ctx:
                asyncio.run(danmaku_bahamut.search_bahamut("膽大黨"))
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("Cloudflare", ctx.exception.detail)


class DanmakuAssAndMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_collision_free_tracks_and_catchup_prevention(self) -> None:
        items = [
            # Simultaneous scrolling comments must get distinct Y tracks
            DanmakuItem(1.0, 1, 25, 0xFFFFFF, "第一條"),
            DanmakuItem(1.0, 1, 25, 0xFF0000, "第二條"),
            DanmakuItem(1.0, 1, 25, 0x00FF00, "第三條"),
            # Long fast comment arriving 1s after a short slow comment at t=20 must NOT reuse its track
            DanmakuItem(20.0, 1, 25, 0xFFFFFF, "短"),
            DanmakuItem(21.0, 1, 25, 0xFFFFFF, "這是一條非常長所以速度非常快的滾動彈幕避免追尾重疊測試內容"),
            # Simultaneous top and bottom fixed comments
            DanmakuItem(5.0, 5, 25, 0xFFFF00, "頂部1"),
            DanmakuItem(5.0, 5, 25, 0xFFFF00, "頂部2"),
            DanmakuItem(5.0, 4, 25, 0x00FFFF, "底部1"),
            DanmakuItem(5.0, 4, 25, 0x00FFFF, "底部2"),
        ]
        opts = DanmakuOptions(
            font_size=36,
            opacity=50,
            area_ratio=0.75,
            scroll_duration_sec=10.0,
            bottom_mode="keep",
        )
        ass_text, count = danmaku_ass.generate_ass(items, opts)
        self.assertEqual(count, len(items))
        self.assertIn("PlayResX: 1920", ass_text)
        self.assertIn("PlayResY: 1080", ass_text)
        self.assertIn("ScaledBorderAndShadow: yes", ass_text)
        self.assertIn("\\alpha&H80&", ass_text)
        self.assertIn("\\c&H0000FF&", ass_text)  # 0xFF0000 -> BGR &H0000FF&

        dialogues = [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]
        # Extract Y from the 3 simultaneous scrolling comments at t=1.0
        sim_scroll_y = []
        for line in dialogues:
            if any(tok in line for tok in ("第一條", "第二條", "第三條")):
                m = re.search(r"\\move\(\d+,(\d+),-\d+,\d+\)", line)
                self.assertIsNotNone(m)
                sim_scroll_y.append(int(m.group(1)))
        self.assertEqual(len(set(sim_scroll_y)), 3)

        # Verify catch-up prevention at t=20 / t=21
        y_short = int(re.search(r"\\move\(\d+,(\d+),", next(l for l in dialogues if l.endswith("短"))).group(1))
        y_long = int(re.search(r"\\move\(\d+,(\d+),", next(l for l in dialogues if "避免追尾重疊" in l)).group(1))
        self.assertNotEqual(y_short, y_long)

        # Verify top & bottom fixed tracks don't overlap
        top_ys = [
            int(re.search(r"\\an8\\pos\(\d+,(\d+)\)", l).group(1))
            for l in dialogues
            if "頂部1" in l or "頂部2" in l
        ]
        bot_ys = [
            int(re.search(r"\\an2\\pos\(\d+,(\d+)\)", l).group(1))
            for l in dialogues
            if "底部1" in l or "底部2" in l
        ]
        self.assertEqual(len(set(top_ys)), 2)
        self.assertEqual(len(set(bot_ys)), 2)

    def test_escaping_time_offset_max_density_and_utf8_bom(self) -> None:
        items = [
            DanmakuItem(1.0, 1, 25, 0xFFFFFF, "shifted out"),
            DanmakuItem(5.1, 1, 25, 0xFFFFFF, "A {\\pos(0,0)} \\N\r\nline2"),
            DanmakuItem(5.2, 1, 25, 0xFFFFFF, "B"),
            DanmakuItem(5.3, 1, 25, 0xFFFFFF, "C dropped by density"),
            DanmakuItem(6.1, 1, 25, 0xFFFFFF, "D next second"),
        ]
        opts = DanmakuOptions(time_offset_sec=-2.0, max_density=2)
        out_path = self.tmp_dir / "ep01.danmaku.ass"
        res = danmaku_ass.generate_ass_file(items, opts, out_path)
        self.assertEqual(res["count"], 3)

        raw = out_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "Output ASS must carry UTF-8 BOM for PotPlayer")
        text = raw.decode("utf-8-sig")
        self.assertNotIn("shifted out", text)
        self.assertNotIn("C dropped by density", text)
        self.assertIn("D next second", text)

        escaped_line = next(l for l in text.splitlines() if "line2" in l)
        # Strip our own leading override block `{...}` and verify zero raw `{`, `}`, `\`, `\r`, `\n` remain
        after_tag = re.sub(r"^Dialogue:[^}]*\}", "", escaped_line, count=1)
        self.assertNotIn("{", after_tag)
        self.assertNotIn("}", after_tag)
        self.assertNotIn("\\", after_tag)
        self.assertNotIn("\r", after_tag)
        self.assertNotIn("\n", after_tag)
        self.assertIn("0:00:03.10", escaped_line)  # 5.1 - 2.0 = 3.1s
        self.assertEqual(list(self.tmp_dir.glob("*.part")), [])

    def test_non_destructive_merge_preserves_original_and_scales_720p(self) -> None:
        dialogue_content = (
            "[Script Info]\n"
            "Title: Original Fansub\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1280\n"
            "PlayResY: 720\n"
            "\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Noto Sans CJK SC,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n"
            "Style: DmScroll,ExistingUserStyle,40,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n"
            "\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:04.00,Default,,0,0,0,,原字幕第一句，含逗號\n"
            "Dialogue: 15,0:00:05.00,0:00:08.00,Default,,0,0,0,,高層級字幕\n"
        )
        orig_path = self.tmp_dir / "Show - S01E01.chs.ass"
        orig_bytes = dialogue_content.encode("gb18030")
        orig_path.write_bytes(orig_bytes)
        orig_hash = hashlib.sha256(orig_bytes).hexdigest()

        merged_path = self.tmp_dir / "Show - S01E01.danmaku-merged.ass"
        items = [
            DanmakuItem(2.0, 1, 25, 0xFFFFFF, "滾動合併測試"),
            DanmakuItem(3.0, 5, 25, 0xFF0000, "頂部合併測試"),
        ]
        opts = DanmakuOptions(font_size=36, opacity=0.8)

        # Attempting to overwrite original dialogue ASS MUST raise ValueError!
        with self.assertRaises(ValueError):
            danmaku_ass.merge_ass_with_danmaku(orig_path, items, opts, orig_path)
        self.assertEqual(orig_path.read_bytes(), orig_bytes)

        meta = danmaku_ass.merge_ass_with_danmaku(orig_path, items, opts, merged_path)
        self.assertEqual(meta["play_res_x"], 1280)
        self.assertEqual(meta["play_res_y"], 720)
        self.assertEqual(meta["dialogue_encoding"], "gb18030")
        self.assertEqual(meta["count"], 2)

        # CRITICAL: original dialogue ASS is byte-for-byte unchanged!
        self.assertEqual(hashlib.sha256(orig_path.read_bytes()).hexdigest(), orig_hash)
        self.assertEqual(orig_path.read_bytes(), orig_bytes)

        merged_raw = merged_path.read_bytes()
        self.assertTrue(merged_raw.startswith(b"\xef\xbb\xbf"))
        merged_text = merged_raw.decode("utf-8-sig")

        # Existing DmScroll style is preserved; danmaku style got unique DmScroll_1 with 720p scaled font size 24
        self.assertIn("Style: DmScroll,ExistingUserStyle,", merged_text)
        self.assertIn("Style: DmScroll_1,Microsoft JhengHei,24,", merged_text)

        # Original dialogues elevated to Layer >= 10; existing Layer 15 preserved
        self.assertIn("Dialogue: 10,0:00:01.00,0:00:04.00,Default,,0,0,0,,原字幕第一句，含逗號", merged_text)
        self.assertIn("Dialogue: 15,0:00:05.00,0:00:08.00,Default,,0,0,0,,高層級字幕", merged_text)

        # Danmaku events are on Layer 0 with coordinates scaled to 1280x720
        scroll_line = next(l for l in merged_text.splitlines() if "滾動合併測試" in l)
        self.assertTrue(scroll_line.startswith("Dialogue: 0,"))
        self.assertIn("\\move(1280,", scroll_line)

        top_line = next(l for l in merged_text.splitlines() if "頂部合併測試" in l)
        self.assertTrue(top_line.startswith("Dialogue: 0,"))
        self.assertIn("\\an8\\pos(640,", top_line)

    def test_merge_utf16_dialogue_without_playres_defaults_to_1080p(self) -> None:
        dialogue_text = (
            "[Script Info]\nTitle: UTF16 Sub\nScriptType: v4.00+\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:02.00,0:00:05.00,Default,,0,0,0,,UTF-16 測試對白\n"
        )
        orig_path = self.tmp_dir / "utf16.ass"
        orig_bytes = dialogue_text.encode("utf-16")
        orig_path.write_bytes(orig_bytes)
        merged_path = self.tmp_dir / "utf16.danmaku-merged.ass"

        meta = danmaku_ass.merge_ass_with_danmaku(
            orig_path,
            [DanmakuItem(1.0, 1, 25, 0xFFFFFF, "彈幕")],
            DanmakuOptions(font_size=36),
            merged_path,
        )
        self.assertEqual(meta["dialogue_encoding"], "utf-16")
        self.assertEqual(meta["play_res_x"], 1920)
        self.assertEqual(meta["play_res_y"], 1080)
        self.assertEqual(orig_path.read_bytes(), orig_bytes)
        merged_text = merged_path.read_text(encoding="utf-8-sig")
        self.assertIn("PlayResX: 1920", merged_text)
        self.assertIn("Dialogue: 10,0:00:02.00,0:00:05.00,Default,,0,0,0,,UTF-16 測試對白", merged_text)

    def test_width_estimation_and_multilingual_catchup_prevention(self) -> None:
        w_ascii = danmaku_ass.estimate_text_width("abc123", 34, bold=False, outline=0.0)
        w_kana = danmaku_ass.estimate_text_width("あいうえお！", 34, bold=False, outline=0.0)
        w_emoji = danmaku_ass.estimate_text_width("🎉🔥😂", 34, bold=False, outline=0.0)
        w_bold = danmaku_ass.estimate_text_width("テスト漢字", 34, bold=True, outline=0.0)
        w_normal = danmaku_ass.estimate_text_width("テスト漢字", 34, bold=False, outline=0.0)
        w_outline = danmaku_ass.estimate_text_width("テスト漢字", 34, bold=True, outline=3.0)

        self.assertGreater(w_kana, w_ascii)
        self.assertGreater(w_emoji, 34 * 3)
        self.assertGreater(w_bold, w_normal)
        self.assertGreater(w_outline, w_bold)

        # Short slow comment followed by long fast CJK + Kana + Emoji comment must not catch up on same track
        short_text = "草"
        long_text = "これは非常に長い日本語と漢字とEmojiの弾幕テストです🎉🔥✨"
        opts = DanmakuOptions(
            font_name="Microsoft JhengHei",
            bold=True,
            font_size=34,
            outline=1.5,
            shadow=0.0,
            opacity=80,
            scroll_duration=14.0,
            screen_area=45,
            line_height_scale=1.25,
            horizontal_gap=60,
            margin_top=12,
            overflow_mode="drop",
        )
        ass_text, count = danmaku_ass.generate_ass(
            [
                DanmakuItem(10.0, 1, 25, 0xFFFFFF, short_text),
                DanmakuItem(11.5, 1, 25, 0xFFAA00, long_text),
            ],
            opts,
        )
        self.assertEqual(count, 2)
        dialogues = [l for l in ass_text.splitlines() if l.startswith("Dialogue:")]
        y_short = int(re.search(r"\\move\(\d+,(\d+),", next(l for l in dialogues if short_text in l)).group(1))
        y_long = int(re.search(r"\\move\(\d+,(\d+),", next(l for l in dialogues if long_text in l)).group(1))
        self.assertNotEqual(y_short, y_long)
        self.assertEqual(y_short, 12)  # starts at margin_top
        expected_line_height = 43  # ceil(34 * 1.25) = 43
        self.assertEqual(y_long, 12 + expected_line_height)

    def test_burst_overflow_drop_zero_overlap_and_density_thinning(self) -> None:
        opts_drop = DanmakuOptions(
            font_size=34,
            screen_area=45,
            line_height_scale=1.25,
            margin_top=12,
            overflow_mode="drop",
            density_percent=100,
            dedup_window_sec=0.0,
        )
        burst = [DanmakuItem(5.0, 1, 25, 0xFFFFFF, f"彈幕 #{i}") for i in range(60)]
        # usable_height = int(1080 * 0.45) - 12 = 474; line_height = ceil(34 * 1.25) = 43 -> 11 tracks
        expected_tracks = (int(1080 * 0.45) - 12) // 43
        ass_drop, count_drop = danmaku_ass.generate_ass(burst, opts_drop)
        self.assertEqual(count_drop, expected_tracks)
        ys = [
            int(re.search(r"\\move\(\d+,(\d+),", l).group(1))
            for l in ass_drop.splitlines()
            if l.startswith("Dialogue:")
        ]
        self.assertEqual(len(set(ys)), expected_tracks)

        opts_overlap = DanmakuOptions(
            font_size=34,
            screen_area=45,
            line_height_scale=1.25,
            margin_top=12,
            overflow_mode="overlap",
            density_percent=100,
            dedup_window_sec=0.0,
        )
        _, count_overlap = danmaku_ass.generate_ass(burst, opts_overlap)
        self.assertEqual(count_overlap, 60)

        # Top fixed burst also honors overflow_mode="drop"
        top_burst = [DanmakuItem(8.0, 5, 25, 0xFFFFFF, f"頂部 #{i}") for i in range(30)]
        ass_top, count_top = danmaku_ass.generate_ass(top_burst, opts_drop)
        self.assertEqual(count_top, expected_tracks)
        top_ys = [
            int(re.search(r"\\an8\\pos\(\d+,(\d+)\)", l).group(1))
            for l in ass_top.splitlines()
            if l.startswith("Dialogue:")
        ]
        self.assertEqual(len(set(top_ys)), expected_tracks)

        # density_percent=50 deterministic thinning across a 2-second window + sparse single-item preservation
        dense_items = [DanmakuItem(10.0 + i * 0.04, 1, 25, 0xFFFFFF, f"密度 {i}") for i in range(40)]
        dense_items.append(DanmakuItem(50.5, 1, 25, 0xFFFFFF, "稀疏單條"))
        opts_half = DanmakuOptions(
            font_size=20,
            screen_area=100,
            density_percent=50,
            dedup_window_sec=0.0,
            overflow_mode="overlap",
        )
        ass_1, count_1 = danmaku_ass.generate_ass(dense_items, opts_half)
        ass_2, count_2 = danmaku_ass.generate_ass(dense_items, opts_half)
        self.assertEqual(ass_1, ass_2)
        self.assertEqual(count_1, count_2)
        self.assertEqual(count_1, 21)  # 20 of 40 + 1 preserved sparse comment
        self.assertIn("稀疏單條", ass_1)

        # Sparse single-item preserved at density_percent=20 as well
        opts_20 = DanmakuOptions(density_percent=20, dedup_window_sec=0.0, overflow_mode="overlap")
        ass_20, count_20 = danmaku_ass.generate_ass([DanmakuItem(30.5, 1, 25, 0xFFFFFF, "僅有一條")], opts_20)
        self.assertEqual(count_20, 1)
        self.assertIn("僅有一條", ass_20)

    def test_modes_allow_color_dedup_and_blocked_keywords(self) -> None:
        base_items = [
            DanmakuItem(1.0, 4, 25, 0x00FF00, "底部彈幕A"),
            DanmakuItem(1.0, 5, 25, 0xFF0000, "頂部彈幕B"),
            DanmakuItem(2.0, 1, 25, 0x3366FF, "正常滾動C"),
            DanmakuItem(2.5, 1, 25, 0xFFFFFF, "刷屏!!!"),
            DanmakuItem(4.0, 1, 25, 0xFFFFFF, "刷屏!!!"),  # within 3.0s -> deduped
            DanmakuItem(6.0, 1, 25, 0xFFFFFF, "刷屏!!!"),  # > 3.0s after 2.5s -> kept
            DanmakuItem(7.0, 1, 25, 0xFFFFFF, "這句包含劇透內容"),
            DanmakuItem(7.5, 1, 25, 0xFFFFFF, "buy cheap spam now"),
        ]
        # Default bottom_mode="hide", top_mode="keep", allow_color=False, dedup=3.0, blocked=["劇透", "SPAM"]
        ass_hide, count_hide = danmaku_ass.generate_ass(
            base_items,
            DanmakuOptions(
                top_mode="keep",
                bottom_mode="hide",
                fixed_duration=5.0,
                allow_color=False,
                dedup_window_sec=3.0,
                blocked_keywords=["劇透", "SPAM"],
            ),
        )
        self.assertEqual(count_hide, 4)  # top B, scroll C, first 刷屏, 6.0s 刷屏
        self.assertNotIn("底部彈幕A", ass_hide)
        self.assertNotIn("劇透", ass_hide)
        self.assertNotIn("spam", ass_hide)
        self.assertNotIn("\\c&H", ass_hide)  # allow_color=False -> unified white
        self.assertEqual(ass_hide.count("刷屏!!!"), 2)
        top_line = next(l for l in ass_hide.splitlines() if "頂部彈幕B" in l)
        self.assertIn("\\an8\\pos(", top_line)
        self.assertIn("0:00:06.00", top_line)  # 1.0 + fixed_duration 5.0

        # bottom_mode="scroll" & top_mode="scroll" convert fixed comments into scrolling \move()
        ass_scroll, count_scroll = danmaku_ass.generate_ass(
            [DanmakuItem(1.0, 4, 25, 0x00FF00, "底轉滾"), DanmakuItem(1.2, 5, 25, 0xFF0000, "頂轉滾")],
            DanmakuOptions(top_mode="scroll", bottom_mode="scroll", allow_color=True),
        )
        self.assertEqual(count_scroll, 2)
        self.assertEqual(ass_scroll.count("\\an7\\move("), 2)
        self.assertIn("\\c&H00FF00&", ass_scroll)
        self.assertIn("\\c&H0000FF&", ass_scroll)

        # top_mode="hide" & bottom_mode="keep" & dedup_window_sec=0
        ass_bot, count_bot = danmaku_ass.generate_ass(
            [
                DanmakuItem(1.0, 4, 25, 0xFFFFFF, "保留底"),
                DanmakuItem(1.0, 5, 25, 0xFFFFFF, "隱藏頂"),
                DanmakuItem(2.0, 1, 25, 0xFFFFFF, "重複"),
                DanmakuItem(2.2, 1, 25, 0xFFFFFF, "重複"),
            ],
            DanmakuOptions(top_mode="hide", bottom_mode="keep", dedup_window_sec=0.0),
        )
        self.assertEqual(count_bot, 3)
        self.assertNotIn("隱藏頂", ass_bot)
        self.assertIn("\\an2\\pos(", ass_bot)
        self.assertEqual(ass_bot.count("重複"), 2)


class DanmakuRouterSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "library"
        self.cfg_path = Path(self._tmp.name) / "custom_settings.json"
        self.season_dir = self.root / "Frieren" / "Season 1"
        self.season_dir.mkdir(parents=True)

        self.video = self.season_dir / "Frieren - S01E03.mkv"
        self.video.write_bytes(b"fake-video")
        self.rel_path = "Frieren/Season 1/Frieren - S01E03.mkv"

        self.sub_orig = self.season_dir / "Frieren - S01E03.chs.ass"
        self.sub_orig_bytes = (
            "[Script Info]\nPlayResX: 1920\nPlayResY: 1080\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Microsoft YaHei,54,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,你好世界\n"
        ).encode("utf-8")
        self.sub_orig.write_bytes(self.sub_orig_bytes)

        # Already-generated danmaku files must be excluded from existing-subs
        (self.season_dir / "Frieren - S01E03.danmaku.ass").write_text("old", encoding="utf-8")
        (self.season_dir / "Frieren - S01E03.danmaku-merged.ass").write_text("old", encoding="utf-8")
        (self.season_dir / "other.ass").write_text("other", encoding="utf-8")

        # Isolated in-memory SQLite DB for get_library_root
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.db.add(models.AppSetting(key="library_root", value=str(self.root)))
        self.db.commit()

        self._env_patch = mock.patch.dict(os.environ, {"CUSTOM_SETTINGS_PATH": str(self.cfg_path)}, clear=False)
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self.db.close()
        self.engine.dispose()
        self._tmp.cleanup()

    def test_router_registers_all_endpoints(self) -> None:
        app = FastAPI()
        app.include_router(danmaku_router)
        paths = set(app.openapi()["paths"].keys())
        self.assertTrue(
            {
                "/custom/danmaku/context",
                "/custom/danmaku/batch-status",
                "/custom/danmaku/search",
                "/custom/danmaku/episodes",
                "/custom/danmaku/existing-subs",
                "/custom/danmaku/download",
            }.issubset(paths)
        )

    def test_existing_subs_filters_danmaku_and_rejects_traversal(self) -> None:
        res = asyncio.run(list_existing_subs(rel_path=self.rel_path, db=self.db))
        filenames = [item["filename"] for item in res["items"]]
        self.assertEqual(filenames, ["Frieren - S01E03.chs.ass", "other.ass"])
        self.assertTrue(res["items"][0]["matches_video"])
        self.assertFalse(res["items"][1]["matches_video"])

        for bad_path in ("../outside.mkv", "Frieren/../../escape.mkv", str(self.video)):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(list_existing_subs(rel_path=bad_path, db=self.db))
                self.assertIn(ctx.exception.status_code, (400, 403, 404))

    def test_download_rejects_path_traversal_and_long_filename(self) -> None:
        for bad_sub in ("../evil.ass", "sub/evil.ass", "sub\\evil.ass", "C:\\evil.ass", "Frieren - S01E03.danmaku.ass"):
            with self.subTest(merge_target_sub=bad_sub):
                req = DanmakuDownloadRequest(
                    rel_path=self.rel_path,
                    source="bilibili",
                    episode_id="12345",
                    mode="merged",
                    merge_target_sub=bad_sub,
                )
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(download_danmaku(req, db=self.db))
                self.assertIn(ctx.exception.status_code, (400, 403))

        # Path traversal in rel_path
        req_rel = DanmakuDownloadRequest(
            rel_path="../../outside.mkv",
            source="bilibili",
            episode_id="12345",
            mode="standalone",
        )
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(download_danmaku(req_rel, db=self.db))
        self.assertEqual(ctx.exception.status_code, 403)

        # Windows 255 UTF-16 char filename limit check
        long_stem = "A" * 245
        long_video = self.season_dir / f"{long_stem}.mkv"
        long_video.write_bytes(b"v")
        req_long = DanmakuDownloadRequest(
            rel_path=f"Frieren/Season 1/{long_stem}.mkv",
            source="bilibili",
            episode_id="12345",
            mode="merged",
            merge_target_sub="other.ass",
        )
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(download_danmaku(req_long, db=self.db))
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("255", ctx.exception.detail)

    def test_download_both_mode_end_to_end_and_episodes_automatch(self) -> None:
        mock_items = [
            DanmakuItem(5.0, 1, 25, 0xFFFFFF, "端到端彈幕測試"),
            DanmakuItem(8.0, 5, 25, 0xFF0000, "頂部測試"),
        ]
        with mock.patch("custom.services.danmaku_bilibili.fetch_bilibili_danmaku", new=mock.AsyncMock(return_value=mock_items)):
            req = DanmakuDownloadRequest(
                rel_path=self.rel_path,
                source="bilibili",
                episode_id="999001",
                mode="both",
                merge_target_sub="Frieren - S01E03.chs.ass",
                time_offset_sec=1.5,
            )
            res = asyncio.run(download_danmaku(req, db=self.db))

        self.assertEqual(res["total_fetched"], 2)
        self.assertEqual(res["rendered_count"], 2)
        self.assertEqual(len(res["files"]), 2)
        self.assertEqual(self.sub_orig.read_bytes(), self.sub_orig_bytes)

        standalone = self.season_dir / "Frieren - S01E03.danmaku.ass"
        merged = self.season_dir / "Frieren - S01E03.danmaku-merged.ass"
        self.assertTrue(standalone.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertTrue(merged.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertIn("Dialogue: 10,0:00:01.00,0:00:03.00,Default,,0,0,0,,你好世界", merged.read_text(encoding="utf-8-sig"))
        self.assertIn("端到端彈幕測試", merged.read_text(encoding="utf-8-sig"))

        # Verify episodes auto-matching using rel_path ("S01E03" -> episode_num 3.0)
        mock_ep_resp = {
            "title": "Frieren",
            "episodes": [
                {"episode_id": "101", "index": "1", "title": "第1话", "long_title": "", "episode_num": 1.0, "duration_sec": 1440.0},
                {"episode_id": "103", "index": "3", "title": "第3话", "long_title": "", "episode_num": 3.0, "duration_sec": 1440.0},
            ],
            "direct_episode_id": "101",
            "warning": None,
        }
        with mock.patch("custom.services.danmaku_bilibili.get_bilibili_episodes", new=mock.AsyncMock(return_value=mock_ep_resp)):
            ep_res = asyncio.run(list_danmaku_episodes(source="bilibili", id="ep101", rel_path=self.rel_path))
        self.assertEqual(ep_res["episode_hint"], 3.0)
        self.assertEqual(ep_res["matched_episode_id"], "103")

        # Verify search router endpoint delegates cleanly
        mock_search = {"items": [{"source": "bahamut", "id": "38123", "title": "Test", "cover": None, "episode_count": 12, "subtitle": "sn=38123", "direct": False}], "warning": None}
        with mock.patch("custom.services.danmaku_bahamut.search_bahamut", new=mock.AsyncMock(return_value=mock_search)):
            s_res = asyncio.run(search_danmaku(DanmakuSearchRequest(source="bahamut", query="Test")))
        self.assertEqual(s_res["source"], "bahamut")
        self.assertEqual(len(s_res["items"]), 1)

    def test_download_persists_mapping_and_context_returns_it(self) -> None:
        danmaku_titles.clear_cache()
        mock_items = [DanmakuItem(2.0, 1, 25, 0xFFFFFF, "記憶測試")]
        with mock.patch("custom.services.danmaku_bahamut.fetch_bahamut_danmaku", new=mock.AsyncMock(return_value=mock_items)):
            req = DanmakuDownloadRequest(
                rel_path=self.rel_path,
                source="bahamut",
                episode_id="51705",
                mode="standalone",
                bgm_id=400602,
                season="Season 1",
                folder_name="Frieren",
                work_id="ref:114196",
                work_title="葬送的芙莉蓮",
                work_episode_count=28,
            )
            asyncio.run(download_danmaku(req, db=self.db))

        with (
            mock.patch.object(danmaku_titles, "_resolve_tmdb_target", new=mock.AsyncMock(return_value=None)),
            mock.patch.object(danmaku_titles.bangumi_client, "get_subject_detail", new=mock.AsyncMock(return_value={})),
        ):
            ctx = asyncio.run(
                get_danmaku_context(
                    folder_name="Frieren",
                    season="Season 1",
                    bgm_id=400602,
                    title="葬送的芙莉莲",
                    db=self.db,
                )
            )
        self.assertIsNotNone(ctx["remembered"])
        self.assertEqual(ctx["remembered"]["last_source"], "bahamut")
        self.assertEqual(ctx["remembered"]["sources"]["bahamut"]["work_id"], "ref:114196")
        self.assertEqual(ctx["remembered"]["sources"]["bahamut"]["title"], "葬送的芙莉蓮")

    def test_batch_status_endpoint(self) -> None:
        ep4 = self.season_dir / "Frieren - S01E04.mp4"
        ep4.write_bytes(b"mp4")
        with mock.patch("custom.services.danmaku_ass.detect_mkv_sub_tools", return_value={"tool": "ffmpeg", "ffprobe": "ffprobe", "ffmpeg": "ffmpeg", "mkvmerge": None, "mkvextract": None}):
            res = batch_danmaku_status(
                DanmakuBatchStatusRequest(rel_paths=[self.rel_path, "Frieren/Season 1/Frieren - S01E04.mp4"]),
                db=self.db,
            )
        self.assertEqual(res["embedded_sub_tool"], "ffmpeg")
        self.assertEqual(len(res["items"]), 2)
        first, second = res["items"]
        self.assertEqual(first["episode_num"], 3.0)
        self.assertTrue(first["has_danmaku_ass"])
        self.assertTrue(first["has_merged_ass"])
        self.assertEqual(first["best_merge_sub"], "Frieren - S01E03.chs.ass")
        self.assertTrue(first["is_mkv"])
        self.assertEqual(second["episode_num"], 4.0)
        self.assertFalse(second["has_danmaku_ass"])
        self.assertIsNone(second["best_merge_sub"])
        self.assertFalse(second["is_mkv"])

    def test_mkv_embedded_merge_and_graceful_fallback(self) -> None:
        mkv_video = self.season_dir / "Frieren - S01E05.mkv"
        mkv_bytes = b"original-mkv-bytes"
        mkv_video.write_bytes(mkv_bytes)
        mkv_rel = "Frieren/Season 1/Frieren - S01E05.mkv"
        mock_items = [DanmakuItem(4.0, 1, 25, 0xFFFFFF, "內封合併彈幕")]

        extracted_ass_content = (
            "[Script Info]\nPlayResX: 1920\nPlayResY: 1080\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Microsoft YaHei,54,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,MKV 內封對白\n"
        )

        def fake_extract(
            video_path: Path,
            dest_dir: Path,
            preferred_sub_lang: str = "cht",
            stream_index: int | None = None,
        ):
            out = dest_dir / "extracted.ass"
            out.write_text(extracted_ass_content, encoding="utf-8")
            idx = stream_index if stream_index is not None else 2
            return out, {
                "stream_index": idx,
                "index": idx,
                "codec": "ass",
                "language": "chi",
                "label": "繁中 · chi · ASS",
            }

        with (
            mock.patch("custom.services.danmaku_bilibili.fetch_bilibili_danmaku", new=mock.AsyncMock(return_value=mock_items)),
            mock.patch("custom.services.danmaku_ass.extract_embedded_chinese_ass", side_effect=fake_extract),
        ):
            res = asyncio.run(
                download_danmaku(
                    DanmakuDownloadRequest(
                        rel_path=mkv_rel,
                        source="bilibili",
                        episode_id="555",
                        mode="merged",
                    ),
                    db=self.db,
                )
            )
        self.assertFalse(res["fallback_to_standalone"])
        self.assertEqual(res["files"][0]["kind"], "merged")
        self.assertIn("MKV 內封軌 #2", res["files"][0]["merged_from"])
        self.assertEqual(mkv_video.read_bytes(), mkv_bytes)
        merged_file = self.season_dir / "Frieren - S01E05.danmaku-merged.ass"
        merged_text = merged_file.read_text(encoding="utf-8-sig")
        self.assertIn("MKV 內封對白", merged_text)
        self.assertIn("內封合併彈幕", merged_text)

        # Graceful fallback when tool missing / bitmap-only
        with (
            mock.patch("custom.services.danmaku_bilibili.fetch_bilibili_danmaku", new=mock.AsyncMock(return_value=mock_items)),
            mock.patch("custom.services.danmaku_ass.extract_embedded_chinese_ass", side_effect=RuntimeError("本機未安裝 ffmpeg/ffprobe")),
        ):
            fb_res = asyncio.run(
                download_danmaku(
                    DanmakuDownloadRequest(
                        rel_path=mkv_rel,
                        source="bilibili",
                        episode_id="555",
                        mode="merged",
                    ),
                    db=self.db,
                )
            )
        self.assertTrue(fb_res["fallback_to_standalone"])
        self.assertEqual(fb_res["files"][0]["kind"], "standalone")
        self.assertIn("本機未安裝 ffmpeg/ffprobe", fb_res["warning"])
        self.assertTrue((self.season_dir / "Frieren - S01E05.danmaku.ass").is_file())

    def test_legacy_custom_settings_max_density_per_sec_compatibility(self) -> None:
        from custom.config import load_custom_settings
        from custom.routers.custom_settings import get_settings

        # Legacy flat JSON containing only max_density_per_sec
        self.cfg_path.write_text('{"max_density_per_sec": 15}', encoding="utf-8")
        loaded = load_custom_settings()
        self.assertEqual(loaded["danmaku_style"]["density_percent"], 100)
        self.assertEqual(loaded["danmaku_style"]["overflow_mode"], "drop")
        self.assertEqual(loaded["danmaku_style"]["bottom_mode"], "hide")

        pub = get_settings()
        self.assertEqual(pub["danmaku_style"]["font_name"], "Microsoft JhengHei")
        self.assertEqual(pub["danmaku_style"]["font_size"], 34)

        # Nested legacy max_density_per_sec + legacy fraction opacity
        self.cfg_path.write_text(
            '{"danmaku_opacity": 0.7, "danmaku_area": 0.4, "danmaku_style": {"max_density_per_sec": 10}}',
            encoding="utf-8",
        )
        pub2 = get_settings()
        self.assertEqual(pub2["danmaku_style"]["opacity"], 70)
        self.assertEqual(pub2["danmaku_style"]["screen_area"], 40)
        self.assertEqual(pub2["danmaku_style"]["density_percent"], 100)

        mock_items = [DanmakuItem(5.0, 1, 25, 0xFFFFFF, "相容測試")]
        with mock.patch("custom.services.danmaku_bilibili.fetch_bilibili_danmaku", new=mock.AsyncMock(return_value=mock_items)):
            res = asyncio.run(
                download_danmaku(
                    DanmakuDownloadRequest(
                        rel_path=self.rel_path,
                        source="bilibili",
                        episode_id="777",
                        mode="standalone",
                    ),
                    db=self.db,
                )
            )
        self.assertEqual(res["rendered_count"], 1)

    def test_existing_subs_and_batch_status_return_embedded_tracks_and_preference(self) -> None:
        danmaku_ass.clear_mkv_probe_cache()
        mkv_no_ext = self.season_dir / "Frieren - S01E06.mkv"
        mkv_no_ext.write_bytes(b"fake-mkv-no-ext")
        mkv_rel = "Frieren/Season 1/Frieren - S01E06.mkv"

        ffprobe_json = json.dumps(
            {
                "streams": [
                    {
                        "index": 2,
                        "codec_name": "ass",
                        "disposition": {"default": 1, "forced": 0},
                        "tags": {"language": "chi", "title": "简体中文"},
                    },
                    {
                        "index": 3,
                        "codec_name": "ass",
                        "disposition": {"default": 0, "forced": 0},
                        "tags": {"language": "chi", "title": "繁體中文"},
                    },
                    {
                        "index": 4,
                        "codec_name": "hdmv_pgs_subtitle",
                        "disposition": {"default": 0, "forced": 0},
                        "tags": {"language": "jpn", "title": "PGS"},
                    },
                ]
            }
        )
        fake_tools = {
            "tool": "ffmpeg",
            "ffprobe": "ffprobe",
            "ffmpeg": "ffmpeg",
            "mkvmerge": None,
            "mkvextract": None,
        }
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if cmd[0] == "ffprobe":
                return mock.Mock(returncode=0, stdout=ffprobe_json, stderr="")
            raise AssertionError(f"Unexpected command: {cmd}")

        with (
            mock.patch("custom.services.danmaku_ass.detect_mkv_sub_tools", return_value=fake_tools),
            mock.patch("custom.services.danmaku_ass.subprocess.run", side_effect=fake_run),
        ):
            res_cht = asyncio.run(list_existing_subs(rel_path=mkv_rel, preferred_sub_lang=None, db=self.db))
            self.assertEqual(res_cht["preferred_sub_lang"], "cht")
            self.assertEqual(len(res_cht["embedded_tracks"]), 3)
            self.assertEqual(res_cht["embedded_best_track"]["stream_index"], 3)
            pgs_track = next(t for t in res_cht["embedded_tracks"] if t["stream_index"] == 4)
            self.assertFalse(pgs_track["supported"])
            self.assertIn("PGS", pgs_track["unsupported_reason"])

            res_chs = asyncio.run(list_existing_subs(rel_path=mkv_rel, preferred_sub_lang="chs", db=self.db))
            self.assertEqual(res_chs["preferred_sub_lang"], "chs")
            self.assertEqual(res_chs["embedded_best_track"]["stream_index"], 2)

            res_default = asyncio.run(list_existing_subs(rel_path=mkv_rel, preferred_sub_lang="default", db=self.db))
            self.assertEqual(res_default["embedded_best_track"]["stream_index"], 2)

            # Batch status reflects preferred_sub_lang for MKVs without external ASS
            batch_cht = batch_danmaku_status(
                DanmakuBatchStatusRequest(rel_paths=[mkv_rel], preferred_sub_lang="cht"),
                db=self.db,
            )
            self.assertEqual(batch_cht["preferred_sub_lang"], "cht")
            self.assertEqual(batch_cht["items"][0]["embedded_best_track"]["stream_index"], 3)

            batch_chs = batch_danmaku_status(
                DanmakuBatchStatusRequest(rel_paths=[mkv_rel], preferred_sub_lang="chs"),
                db=self.db,
            )
            self.assertEqual(batch_chs["items"][0]["embedded_best_track"]["stream_index"], 2)

            # Probe cache prevents redundant ffprobe invocations across preference switches
            self.assertEqual(len(calls), 1)
        danmaku_ass.clear_mkv_probe_cache()

    def test_download_explicit_embedded_track_overrides_default_and_external(self) -> None:
        captured: dict[str, object] = {}
        mock_items = [DanmakuItem(3.0, 1, 25, 0xFFFFFF, "指定軌測試")]
        extracted_ass = (
            "[Script Info]\nPlayResX: 1920\nPlayResY: 1080\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Microsoft YaHei,54,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,1,2,20,20,20,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,简体對白軌2\n"
        )

        def fake_extract(
            video_path: Path,
            dest_dir: Path,
            preferred_sub_lang: str = "cht",
            stream_index: int | None = None,
        ):
            captured["preferred_sub_lang"] = preferred_sub_lang
            captured["stream_index"] = stream_index
            out = dest_dir / "extracted.ass"
            out.write_text(extracted_ass, encoding="utf-8")
            idx = stream_index if stream_index is not None else 3
            return out, {
                "stream_index": idx,
                "index": idx,
                "codec": "ass",
                "language": "chi",
                "label": "简体中文 · chi · ASS",
            }

        # Even though self.rel_path has matching Frieren - S01E03.chs.ass and preferred_sub_lang="cht",
        # embedded_track_index=2 MUST force extraction of MKV track #2.
        with (
            mock.patch("custom.services.danmaku_bilibili.fetch_bilibili_danmaku", new=mock.AsyncMock(return_value=mock_items)),
            mock.patch("custom.services.danmaku_ass.extract_embedded_chinese_ass", side_effect=fake_extract),
        ):
            res = asyncio.run(
                download_danmaku(
                    DanmakuDownloadRequest(
                        rel_path=self.rel_path,
                        source="bilibili",
                        episode_id="888",
                        mode="merged",
                        preferred_sub_lang="cht",
                        embedded_track_index=2,
                    ),
                    db=self.db,
                )
            )
        self.assertEqual(captured["preferred_sub_lang"], "cht")
        self.assertEqual(captured["stream_index"], 2)
        self.assertFalse(res["fallback_to_standalone"])
        self.assertIn("MKV 內封軌 #2", res["files"][0]["merged_from"])
        merged_text = (self.season_dir / "Frieren - S01E03.danmaku-merged.ass").read_text(encoding="utf-8-sig")
        self.assertIn("简体對白軌2", merged_text)
        self.assertNotIn("你好世界", merged_text)

        # Reject specifying both merge_target_sub and embedded_track_index
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                download_danmaku(
                    DanmakuDownloadRequest(
                        rel_path=self.rel_path,
                        source="bilibili",
                        episode_id="888",
                        mode="merged",
                        merge_target_sub="Frieren - S01E03.chs.ass",
                        embedded_track_index=2,
                    ),
                    db=self.db,
                )
            )
        self.assertEqual(ctx.exception.status_code, 400)


class TaiwanTitleAndMkvSubTests(unittest.TestCase):
    def setUp(self) -> None:
        danmaku_titles.clear_cache()

    def test_strip_subtitle_preserves_short_colon_prefix(self) -> None:
        self.assertEqual(danmaku_titles.strip_subtitle("輝夜姬想讓人告白～天才們的戀愛頭腦戰～"), "輝夜姬想讓人告白")
        self.assertEqual(danmaku_titles.strip_subtitle("輝夜姬想讓人告白？～天才們的戀愛頭腦戰～"), "輝夜姬想讓人告白")
        self.assertEqual(danmaku_titles.strip_subtitle("關於我轉生變成史萊姆這檔事：第二季"), "關於我轉生變成史萊姆這檔事")
        self.assertEqual(danmaku_titles.strip_subtitle("SPY×FAMILY 間諜家家酒 - Part 2"), "SPY×FAMILY 間諜家家酒")
        self.assertEqual(danmaku_titles.strip_subtitle("Re:從零開始的異世界生活"), "")
        self.assertEqual(danmaku_titles.strip_subtitle("葬送的芙莉蓮"), "")

    def test_taiwan_title_resolution_priority_and_cache(self) -> None:
        tmdb_payload = {
            "name": "輝夜姬想讓人告白～天才們的戀愛頭腦戰～",
            "original_name": "かぐや様は告らせたい～天才たちの恋愛頭脳戦～",
            "alternative_titles": {
                "results": [{"iso_3166_1": "TW", "title": "輝夜姬想讓人告白"}]
            },
        }
        calls = {"tmdb": 0}

        def handler(method, url, params=None, data=None, headers=None):
            calls["tmdb"] += 1
            self.assertEqual((params or {}).get("language"), "zh-TW")
            return _FakeResponse(200, json_data=tmdb_payload)

        with (
            mock.patch.object(danmaku_titles.id_mapping_cache, "lookup", new=mock.AsyncMock(return_value={"tmdb_id": "tv/83121/season/1"})),
            mock.patch.object(danmaku_titles, "make_client", return_value=_FakeAsyncClient(handler)),
            mock.patch.object(danmaku_titles.bangumi_client, "get_subject_detail", new=mock.AsyncMock(return_value={})),
        ):
            res1 = asyncio.run(danmaku_titles.resolve_taiwan_title_candidates(None, 248175, "辉夜大小姐想让我告白～天才们的恋爱头脑战～"))
            res2 = asyncio.run(danmaku_titles.resolve_taiwan_title_candidates(None, 248175, "辉夜大小姐想让我告白～天才们的恋爱头脑战～"))
        self.assertEqual(calls["tmdb"], 1)
        self.assertEqual(res1, res2)
        self.assertEqual(res1["taiwan_title"], "輝夜姬想讓人告白")
        self.assertEqual(res1["candidates"][0]["source"], "tmdb_tw")

        # Fallback to Bangumi TW alias when TMDB unavailable
        danmaku_titles.clear_cache()
        bgm_subject = {
            "name_cn": "辉夜大小姐想让我告白",
            "infobox": [
                {
                    "key": "别名",
                    "value": [
                        {"k": "台湾译名", "v": "輝夜姬想讓人告白"},
                        {"v": "Kaguya-sama"},
                    ],
                }
            ],
        }
        with (
            mock.patch.object(danmaku_titles, "_resolve_tmdb_target", new=mock.AsyncMock(return_value=None)),
            mock.patch.object(danmaku_titles.bangumi_client, "get_subject_detail", new=mock.AsyncMock(return_value=bgm_subject)),
        ):
            res_bgm = asyncio.run(danmaku_titles.resolve_taiwan_title_candidates(None, 999001, "辉夜大小姐想让我告白"))
        self.assertEqual(res_bgm["taiwan_title"], "輝夜姬想讓人告白")
        self.assertEqual(res_bgm["candidates"][0]["source"], "bangumi_tw")

        # Fallback to S2T when both TMDB and Bangumi fail
        danmaku_titles.clear_cache()
        with (
            mock.patch.object(danmaku_titles, "_resolve_tmdb_target", new=mock.AsyncMock(return_value=None)),
            mock.patch.object(danmaku_titles.bangumi_client, "get_subject_detail", new=mock.AsyncMock(side_effect=RuntimeError("offline"))),
        ):
            res_s2t = asyncio.run(danmaku_titles.resolve_taiwan_title_candidates(None, 999002, "FX战士久留美"))
        self.assertEqual(res_s2t["taiwan_title"], "FX戰士久留美")
        self.assertEqual(res_s2t["candidates"][0]["source"], "s2t")

    def test_bahamut_search_retries_stripped_subtitle(self) -> None:
        seen: list[str] = []
        hit_html = """
        <div class="animate-theme-list"><div class="theme-list-block">
          <a class="theme-list-main" href="animeRef.php?sn=99999">
            <p class="theme-name">輝夜姬想讓人告白</p>
          </a>
        </div></div>
        """
        empty_html = '<div class="animate-theme-list"><div class="theme-list-block">沒有搜尋到動畫</div></div>'

        def handler(method, url, params=None, data=None, headers=None):
            kw = (params or {}).get("keyword", "")
            seen.append(kw)
            return _FakeResponse(200, text=hit_html if kw == "輝夜姬想讓人告白" else empty_html)

        with mock.patch("custom.services.danmaku_bahamut.make_client", return_value=_FakeAsyncClient(handler)):
            res = asyncio.run(danmaku_bahamut.search_bahamut("輝夜姬想讓人告白～天才們的戀愛頭腦戰～"))
        self.assertEqual(seen, ["輝夜姬想讓人告白～天才們的戀愛頭腦戰～", "輝夜姬想讓人告白"])
        self.assertEqual(res["matched_query"], "輝夜姬想讓人告白")
        self.assertEqual(res["items"][0]["title"], "輝夜姬想讓人告白")

    def test_pick_best_chinese_sub_track_and_srt_to_ass(self) -> None:
        tracks = [
            {"index": 1, "codec": "ass", "language": "eng", "title": "English", "default": True, "forced": False},
            {"index": 2, "codec": "hdmv_pgs_subtitle", "language": "chi", "title": "繁中 PGS", "default": False, "forced": False},
            {"index": 3, "codec": "subrip", "language": "chi", "title": "簡中 SRT", "default": False, "forced": False},
            {"index": 4, "codec": "ass", "language": "chi", "title": "Signs & Songs", "default": False, "forced": True},
            {"index": 5, "codec": "ass", "language": "chi", "title": "繁中 Dialogue", "default": True, "forced": False},
        ]
        best, reason = danmaku_ass.pick_best_chinese_sub_track(tracks)
        self.assertIsNone(reason)
        self.assertEqual(best["index"], 5)

        und_best, _ = danmaku_ass.pick_best_chinese_sub_track(
            [{"index": 1, "codec": "ass", "language": "und", "title": "", "default": True, "forced": False}]
        )
        self.assertEqual(und_best["index"], 1)

        pgs_best, pgs_reason = danmaku_ass.pick_best_chinese_sub_track(
            [{"index": 1, "codec": "hdmv_pgs_subtitle", "language": "chi", "title": "PGS", "default": True, "forced": False}]
        )
        self.assertIsNone(pgs_best)
        self.assertIn("PGS", pgs_reason)

        ass_doc = danmaku_ass.srt_to_ass_text(
            "1\n00:00:01,500 --> 00:00:04,250\n<i>第一行</i>\n第二行\n"
        )
        self.assertIn("PlayResX: 1920", ass_doc)
        self.assertIn("Dialogue: 0,0:00:01.50,0:00:04.25,Default,,0,0,0,,第一行\\N第二行", ass_doc)

    def test_lolihouse_dual_tracks_preference_and_explicit_extract(self) -> None:
        lolihouse_tracks = [
            {"index": 2, "codec": "ass", "language": "chi", "title": "简体中文", "default": True, "forced": False},
            {"index": 3, "codec": "ass", "language": "chi", "title": "繁體中文", "default": False, "forced": False},
            {"index": 4, "codec": "hdmv_pgs_subtitle", "language": "chi", "title": "PGS 繁中", "default": False, "forced": False},
        ]
        best_cht, reason_cht = danmaku_ass.pick_best_chinese_sub_track(lolihouse_tracks, preferred_sub_lang="cht")
        self.assertIsNone(reason_cht)
        self.assertEqual(best_cht["stream_index"], 3)
        self.assertEqual(best_cht["script_variant"], "cht")

        best_chs, reason_chs = danmaku_ass.pick_best_chinese_sub_track(lolihouse_tracks, preferred_sub_lang="chs")
        self.assertIsNone(reason_chs)
        self.assertEqual(best_chs["stream_index"], 2)
        self.assertEqual(best_chs["script_variant"], "chs")

        best_def, reason_def = danmaku_ass.pick_best_chinese_sub_track(lolihouse_tracks, preferred_sub_lang="default")
        self.assertIsNone(reason_def)
        self.assertEqual(best_def["stream_index"], 2)

        # Verify signs & songs track with Chinese prefix still receives penalty
        signs_tracks = [
            {"index": 1, "codec": "ass", "language": "chi", "title": "繁中 Signs & Songs", "default": True, "forced": False},
            {"index": 2, "codec": "ass", "language": "chi", "title": "简体中文", "default": False, "forced": False},
        ]
        signs_best, _ = danmaku_ass.pick_best_chinese_sub_track(signs_tracks, preferred_sub_lang="cht")
        self.assertEqual(signs_best["stream_index"], 2)

        # Verify extract_embedded_chinese_ass respects explicit stream_index=2 via -map 0:2
        danmaku_ass.clear_mkv_probe_cache()
        ffprobe_json = json.dumps(
            {
                "streams": [
                    {
                        "index": 2,
                        "codec_name": "ass",
                        "disposition": {"default": 1, "forced": 0},
                        "tags": {"language": "chi", "title": "简体中文"},
                    },
                    {
                        "index": 3,
                        "codec_name": "ass",
                        "disposition": {"default": 0, "forced": 0},
                        "tags": {"language": "chi", "title": "繁體中文"},
                    },
                    {
                        "index": 4,
                        "codec_name": "hdmv_pgs_subtitle",
                        "disposition": {"default": 0, "forced": 0},
                        "tags": {"language": "chi", "title": "PGS"},
                    },
                ]
            }
        )
        fake_tools = {
            "tool": "ffmpeg",
            "ffprobe": "ffprobe",
            "ffmpeg": "ffmpeg",
            "mkvmerge": None,
            "mkvextract": None,
        }
        ffmpeg_cmds: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            if cmd[0] == "ffprobe":
                return mock.Mock(returncode=0, stdout=ffprobe_json, stderr="")
            if cmd[0] == "ffmpeg":
                ffmpeg_cmds.append(list(cmd))
                Path(cmd[-1]).write_text("[Script Info]\nTitle: extracted\n", encoding="utf-8")
                return mock.Mock(returncode=0, stdout="", stderr="")
            raise AssertionError(f"Unexpected cmd: {cmd}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            video = tmp_path / "show.mkv"
            video.write_bytes(b"mkv")
            with (
                mock.patch("custom.services.danmaku_ass.detect_mkv_sub_tools", return_value=fake_tools),
                mock.patch("custom.services.danmaku_ass.subprocess.run", side_effect=fake_run),
            ):
                out_ass, selected = danmaku_ass.extract_embedded_chinese_ass(
                    video,
                    tmp_path / "out",
                    preferred_sub_lang="cht",
                    stream_index=2,
                )
                self.assertTrue(out_ass.is_file())
                self.assertEqual(selected["stream_index"], 2)
                self.assertIn("0:2", ffmpeg_cmds[0])

                with self.assertRaises(RuntimeError) as ctx:
                    danmaku_ass.extract_embedded_chinese_ass(
                        video,
                        tmp_path / "out2",
                        preferred_sub_lang="cht",
                        stream_index=4,
                    )
                self.assertIn("PGS", str(ctx.exception))
        danmaku_ass.clear_mkv_probe_cache()


if __name__ == "__main__":
    unittest.main()
