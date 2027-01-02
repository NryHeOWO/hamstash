"""Unit tests for custom source adapters (Mikan, ACG.RIP) and multi-source search."""
from __future__ import annotations

import asyncio
import base64
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from custom.services.multi_search import search_multiple_sources
from custom.sources.acgrip import AcgRipAdapter
from custom.sources.mikan import MikanAdapter
from sources.base import ResourceItem, SearchCriteria, SearchResult
from sources.registry import all_sources, get_source

HEX_HASH = "0123456789abcdef0123456789abcdef01234567"
B32_HASH = base64.b32encode(bytes.fromhex(HEX_HASH)).decode("ascii")


class MikanAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = MikanAdapter()

    def test_parse_search_html(self):
        html = f"""
        <table class="table table-striped tbl-subscribe fadeIn">
          <tbody>
            <tr class="js-search-results-row">
              <td>
                <a class="magnet-link-wrap" href="/Home/Episode/{HEX_HASH}" target="_blank">
                  [ANi] 芙莉蓮 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]
                </a>
                <a class="js-magnet magnet-link" data-clipboard-text="magnet:?xt=urn:btih:{HEX_HASH}&amp;tr=http://example.com">[複製磁連]</a>
              </td>
              <td>512.5 MB</td>
              <td>2026/01/02 23:00</td>
              <td><a href="/Download/20260102/{HEX_HASH}.torrent">DL</a></td>
            </tr>
          </tbody>
        </table>
        """
        items = self.adapter._parse_page(html)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.source, "mikan")
        self.assertEqual(item.fansub_name, "ANi")
        self.assertTrue(item.magnet.startswith(f"magnet:?xt=urn:btih:{HEX_HASH}"))
        self.assertEqual(item.size, int(512.5 * 1024 * 1024))
        self.assertEqual(item.created_at, "2026/01/02 23:00")
        self.assertEqual(item.detail_url, f"https://mikanani.me/Home/Episode/{HEX_HASH}")
        self.assertEqual(item.info_hash, HEX_HASH)

    def test_parse_new_yz_table_html_and_ignore_mobile_duplicates(self):
        hash_fallback = "fedcba9876543210fedcba9876543210fedcba98"
        html = f"""
        <table class="yz-table">
          <tbody>
            <tr class="js-episode"
                data-bangumi-id="4064"
                data-episode-hash="{HEX_HASH}"
                data-magnet="magnet:?xt=urn:btih:{HEX_HASH}&amp;tr=http://example.com">
              <td class="yz-table__check"><input type="checkbox" class="yz-check js-table-check" /></td>
              <td>
                <a class="yz-table__name" href="/Home/Episode/{HEX_HASH}" target="_blank">
                  [云光字幕组] 学生会也有洞！ Seitokai ni mo Ana wa Aru! [11][简体双语][1080p]
                </a>
              </td>
              <td class="yz-table__size">380.5MB</td>
              <td class="yz-table__time"><time>2026/12/30 15:52</time></td>
              <td class="yz-table__ops">
                <button class="js-magnet yz-table__magnet" data-clipboard-text="magnet:?xt=urn:btih:{HEX_HASH}&amp;tr=http://example.com">磁链</button>
              </td>
            </tr>
            <tr class="js-episode" data-bangumi-id="4064" data-episode-hash="{hash_fallback}">
              <td class="yz-table__check"><input type="checkbox" /></td>
              <td>
                <a class="yz-table__name" href="/Home/Episode/{hash_fallback}">
                  [ANi] 学生会也有洞！ - 12 [1080P][MP4]
                </a>
              </td>
              <td class="yz-table__size">410.0MB</td>
              <td class="yz-table__time"><time>2026/12/31 12:00</time></td>
            </tr>
          </tbody>
        </table>
        <ul class="yz-mres-list">
          <li class="yz-mres js-sort-item" data-index="0" hidden="">
            <div class="yz-mres__text">
              <a class="yz-mres__name" href="/Home/Episode/{HEX_HASH}">
                [云光字幕组] 学生会也有洞！ Seitokai ni mo Ana wa Aru! [11][简体双语][1080p]
              </a>
              <time class="yz-mres__date">2026/12/30 15:52 发布</time>
            </div>
            <a class="yz-mres__download" href="magnet:?xt=urn:btih:{HEX_HASH}">磁链</a>
          </li>
        </ul>
        """
        items = self.adapter._parse_page(html)
        self.assertEqual(len(items), 2)

        first = items[0]
        self.assertEqual(first.source, "mikan")
        self.assertEqual(first.fansub_name, "云光字幕组")
        self.assertIn("学生会也有洞！", first.title)
        self.assertTrue(first.magnet.startswith(f"magnet:?xt=urn:btih:{HEX_HASH}"))
        self.assertEqual(first.size, int(380.5 * 1024 * 1024))
        self.assertEqual(first.created_at, "2026/12/30 15:52")
        self.assertEqual(first.detail_url, f"https://mikanani.me/Home/Episode/{HEX_HASH}")
        self.assertEqual(first.info_hash, HEX_HASH)

        second = items[1]
        self.assertEqual(second.fansub_name, "ANi")
        self.assertEqual(second.info_hash, hash_fallback)
        self.assertTrue(second.magnet.startswith(f"magnet:?xt=urn:btih:{hash_fallback}&dn="))
        self.assertEqual(second.size, int(410.0 * 1024 * 1024))
        self.assertEqual(second.created_at, "2026/12/31 12:00")
        self.assertEqual(second.detail_url, f"https://mikanani.me/Home/Episode/{hash_fallback}")

    async def test_search_page_gt_1_returns_empty(self):
        with patch("custom.sources.mikan.http_get", new=AsyncMock()) as mock_get:
            res = await self.adapter.search(SearchCriteria(keyword="芙莉蓮"), None, page=2)
            mock_get.assert_not_awaited()
        self.assertEqual(res.results, [])
        self.assertFalse(res.has_more)

    def test_build_rss_urls(self):
        rule = SimpleNamespace(keyword='"葬送的芙莉蓮"')
        self.assertEqual(
            self.adapter.build_rss_urls(rule),
            ["https://mikanani.me/RSS/Search?searchstr=%E8%91%AC%E9%80%81%E7%9A%84%E8%8A%99%E8%8E%89%E8%93%AE"],
        )

    def test_parse_feed_torrent_hash_to_magnet_and_direct_magnet(self):
        xml = f"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0">
          <channel>
            <item>
              <guid>mikan-1</guid>
              <link>https://mikanani.me/Home/Episode/{HEX_HASH}</link>
              <title>[LoliHouse] 芙莉蓮 - 01 [1080p][简繁]</title>
              <torrent xmlns="https://mikanani.me/0.1/">
                <contentLength>652423168</contentLength>
                <pubDate>2026-01-02T12:00:00</pubDate>
              </torrent>
              <enclosure type="application/x-bittorrent" url="https://mikanani.me/Download/20260102/{HEX_HASH}.torrent" />
            </item>
            <item>
              <guid>mikan-2</guid>
              <title>[Subs] Test - 02 [1080p]</title>
              <pubDate>Fri, 02 Jan 2026 13:00:00 +0000</pubDate>
              <enclosure type="application/x-bittorrent" url="magnet:?xt=urn:btih:{'b' * 40}" />
            </item>
          </channel>
        </rss>
        """.encode("utf-8")
        items = self.adapter.parse_feed(xml)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].info_hash, HEX_HASH)
        self.assertTrue(items[0].magnet.startswith(f"magnet:?xt=urn:btih:{HEX_HASH}&dn="))
        self.assertEqual(items[0].size, 652423168)
        self.assertEqual(items[0].created_at, "2026-01-02T12:00:00")
        self.assertEqual(items[0].fansub_name, "LoliHouse")
        self.assertEqual(items[1].info_hash, "b" * 40)
        self.assertEqual(items[1].magnet, f"magnet:?xt=urn:btih:{'b' * 40}")


class AcgRipAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = AcgRipAdapter()

    def test_parse_search_html(self):
        html = """
        <table class="table post-index">
          <tbody>
            <tr>
              <td class="date"><time datetime="2026-01-03T10:00:00Z">2026-01-03</time></td>
              <td class="title">
                <span class="title"><a href="/t/123456">[SweetSub] 芙莉蓮 - 01 [1080p][CHS]</a></span>
              </td>
              <td class="action"><a href="/t/123456.torrent">DL</a></td>
              <td class="size">1.2 GB</td>
            </tr>
          </tbody>
        </table>
        """
        items = self.adapter._parse_page(html)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.source, "acgrip")
        self.assertEqual(item.fansub_name, "SweetSub")
        self.assertEqual(item.magnet, "https://acg.rip/t/123456.torrent")
        self.assertEqual(item.detail_url, "https://acg.rip/t/123456")
        self.assertEqual(item.size, int(1.2 * 1024 ** 3))
        self.assertEqual(item.created_at, "2026-01-03T10:00:00Z")

    def test_build_rss_urls(self):
        rule = SimpleNamespace(keyword='"Frieren"')
        self.assertEqual(self.adapter.build_rss_urls(rule), ["https://acg.rip/.xml?term=Frieren"])

    def test_parse_feed_torrent_and_magnet(self):
        xml = f"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0">
          <channel>
            <item>
              <title>[SweetSub] 芙莉蓮 - 01 [1080p]</title>
              <guid>https://acg.rip/t/123456</guid>
              <link>https://acg.rip/t/123456</link>
              <pubDate>Sat, 03 Jan 2026 10:00:00 +0000</pubDate>
              <enclosure url="https://acg.rip/t/123456.torrent" length="1288490188" type="application/x-bittorrent" />
            </item>
            <item>
              <title>[Group] 芙莉蓮 - 02 [1080p]</title>
              <guid>https://acg.rip/t/123457</guid>
              <link>https://acg.rip/t/123457</link>
              <pubDate>Sat, 03 Jan 2026 11:00:00 +0000</pubDate>
              <enclosure url="magnet:?xt=urn:btih:{HEX_HASH}" type="application/x-bittorrent" />
            </item>
          </channel>
        </rss>
        """.encode("utf-8")
        items = self.adapter.parse_feed(xml)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].magnet, "https://acg.rip/t/123456.torrent")
        self.assertEqual(items[0].size, 1288490188)
        self.assertEqual(items[1].info_hash, HEX_HASH)


class RegistryAndMultiSearchTests(unittest.IsolatedAsyncioTestCase):
    def test_registry_registers_custom_sources_alongside_upstream(self):
        ids = {s.id for s in all_sources()}
        self.assertTrue({"dmhy", "animegarden", "nyaa", "mikan", "acgrip"}.issubset(ids))
        self.assertIsInstance(get_source("mikan"), MikanAdapter)
        self.assertIsInstance(get_source("acgrip"), AcgRipAdapter)

    async def test_multi_search_dedup_hex_and_base32_and_fallback_and_partial_failure(self):
        item_hex_sparse = ResourceItem(
            source="animegarden",
            provider="dmhy",
            title="[ANi] Test - 01 [1080p][CHS]",
            magnet=f"magnet:?xt=urn:btih:{HEX_HASH}",
            size=None,
            detail_url=None,
        )
        item_b32_rich = ResourceItem(
            source="dmhy",
            provider="dmhy",
            title="[ANi] Test - 01 [1080p][CHS]",
            magnet=f"magnet:?xt=urn:btih:{B32_HASH}",
            size=500 * 1024 * 1024,
            detail_url="https://dmhy.org/topics/view/1",
        )
        item_torrent_a = ResourceItem(
            source="acgrip",
            provider="acgrip",
            title="[SweetSub] Test - 02 [1080p][CHS]",
            magnet="https://acg.rip/t/999.torrent",
            size=600 * 1024 * 1024,
            detail_url="https://acg.rip/t/999",
        )
        item_filtered_out = ResourceItem(
            source="dmhy",
            provider="dmhy",
            title="[Other] Unrelated - 01 [720p]",
            magnet=f"magnet:?xt=urn:btih:{'c' * 40}",
            size=300 * 1024 * 1024,
        )

        a_ag = SimpleNamespace(
            id="animegarden", label="AnimeGarden", rate_limit_cooldown_ms=None,
            search=AsyncMock(return_value=SearchResult([item_hex_sparse], has_more=False)),
        )
        a_dmhy = SimpleNamespace(
            id="dmhy", label="dmhy", rate_limit_cooldown_ms=5000,
            search=AsyncMock(return_value=SearchResult([item_b32_rich, item_filtered_out], has_more=True)),
        )
        a_acgrip = SimpleNamespace(
            id="acgrip", label="ACG.RIP", rate_limit_cooldown_ms=None,
            search=AsyncMock(return_value=SearchResult([item_torrent_a], has_more=False)),
        )
        a_nyaa = SimpleNamespace(
            id="nyaa", label="nyaa.si", rate_limit_cooldown_ms=None,
            search=AsyncMock(side_effect=RuntimeError("network down")),
        )

        with patch(
            "custom.services.multi_search.enabled_sources",
            return_value=[a_ag, a_dmhy, a_acgrip, a_nyaa],
        ):
            payload = await search_multiple_sources(
                keyword="Test",
                quality="1080p",
                sources=["animegarden", "dmhy", "acgrip", "nyaa"],
            )

        self.assertTrue(payload["has_more"])
        statuses = {s["id"]: s for s in payload["source_statuses"]}
        self.assertTrue(statuses["animegarden"]["ok"])
        self.assertEqual(statuses["dmhy"]["count"], 1)
        self.assertEqual(statuses["dmhy"]["rate_limit_cooldown_ms"], 5000)
        self.assertFalse(statuses["nyaa"]["ok"])
        self.assertIn("network down", statuses["nyaa"]["error"])

        results = payload["results"]
        self.assertEqual(len(results), 2)
        # First entry merged hex + base32 and kept richer dmhy item
        first = results[0]
        self.assertEqual(first["source"], "dmhy")
        self.assertEqual(first["detail_url"], "https://dmhy.org/topics/view/1")
        self.assertEqual(first["also_in"], ["animegarden"])
        # Second entry kept acgrip .torrent item
        self.assertEqual(results[1]["source"], "acgrip")
        self.assertEqual(results[1]["also_in"], [])


if __name__ == "__main__":
    unittest.main()
