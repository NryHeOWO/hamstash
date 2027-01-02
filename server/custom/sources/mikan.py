"""蜜柑計畫 (Mikan) source adapter.

搜索: HTML 爬 /Home/Search?searchstr=... (無分頁, page > 1 直接回空結果)。
RSS: /RSS/Search?searchstr=..., 若 <enclosure url="..."> 含 40-hex info hash
(如 /Download/YYYYMMDD/<40hex>.torrent) 則拼成磁力連結, 避免依賴 .torrent 下載。
"""
from __future__ import annotations

import re
from urllib.parse import urlencode, urljoin
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from services.rss_season_complete import torrent_hash_of
from sources.base import (
    ResourceItem,
    SearchCriteria,
    SearchResult,
    SourceAdapter,
    build_effective_keyword,
    build_magnet_from_hash,
    configured_url,
    extra_query_terms,
    extract_fansub_name,
    http_get,
    parse_size_text,
    strip_query_quotes,
)

DEFAULT_SEARCH_URL = "https://mikanani.me/Home/Search"
DEFAULT_RSS_URL = "https://mikanani.me/RSS/Search"

_HEX40_RE = re.compile(r"([a-fA-F0-9]{40})")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


class MikanAdapter(SourceAdapter):
    id = "mikan"
    label = "蜜柑計畫 (Mikan)"
    supports_subject = False
    rate_limit_cooldown_ms = None
    rss_window_cap = 100
    URL_FIELDS = [
        ("search_url", "搜索頁地址", DEFAULT_SEARCH_URL),
        ("rss_url", "RSS 地址", DEFAULT_RSS_URL),
    ]

    def _search_url(self) -> str:
        return configured_url(self.id, "search_url", DEFAULT_SEARCH_URL)

    def _rss_url(self) -> str:
        return configured_url(self.id, "rss_url", DEFAULT_RSS_URL)

    def _parse_page(self, html: str) -> list[ResourceItem]:
        soup = BeautifulSoup(html, "html.parser")
        base_url = self._search_url()
        results: list[ResourceItem] = []
        seen_rows: set[int] = set()

        for row in soup.select("tr.js-episode, table.yz-table tbody tr, tr.js-search-results-row, table.table tbody tr"):
            row_id = id(row)
            if row_id in seen_rows:
                continue
            seen_rows.add(row_id)

            title_link = row.select_one('a.yz-table__name, a.magnet-link-wrap, a[href*="/Home/Episode/"]')
            if title_link is None:
                continue

            title = title_link.get_text(" ", strip=True)
            href = (title_link.get("href") or "").strip()
            detail_url = urljoin(base_url, href) if href else None

            magnet = (row.get("data-magnet") or "").strip()
            if not magnet.startswith("magnet:"):
                magnet_el = row.select_one(".js-magnet[data-clipboard-text]")
                magnet = magnet_el.get("data-clipboard-text", "").strip() if magnet_el else ""
            if not magnet.startswith("magnet:"):
                href_el = row.select_one('a[href^="magnet:"]')
                magnet = href_el.get("href", "").strip() if href_el else ""

            row_hash_raw = (row.get("data-episode-hash") or "").strip()
            row_hash_match = _HEX40_RE.fullmatch(row_hash_raw)
            row_hash = row_hash_match.group(1).lower() if row_hash_match else None

            if not magnet.startswith("magnet:"):
                fallback_hash = row_hash
                if not fallback_hash and href:
                    href_hash_match = _HEX40_RE.search(href)
                    if href_hash_match:
                        fallback_hash = href_hash_match.group(1).lower()
                if not fallback_hash:
                    torrent_el = row.select_one('a[href*=".torrent"]')
                    torrent_href = (torrent_el.get("href") or "").strip() if torrent_el else ""
                    torrent_hash_match = _HEX40_RE.search(torrent_href)
                    if torrent_hash_match:
                        fallback_hash = torrent_hash_match.group(1).lower()
                if fallback_hash:
                    magnet = build_magnet_from_hash(fallback_hash, title)
            if not magnet.startswith("magnet:"):
                continue

            size_el = row.select_one(".yz-table__size")
            size = parse_size_text(size_el.get_text(strip=True)) if size_el else None
            time_el = row.select_one(".yz-table__time")
            created_at = time_el.get_text(strip=True) if time_el else None
            if created_at == "":
                created_at = None

            tds = row.find_all("td")
            if size is None:
                if len(tds) > 1:
                    size = parse_size_text(tds[1].get_text(strip=True))
                if size is None:
                    for td in tds[1:]:
                        parsed = parse_size_text(td.get_text(strip=True))
                        if parsed is not None:
                            size = parsed
                            break
            if created_at is None and len(tds) > 2:
                cand = tds[2].get_text(strip=True)
                if cand and parse_size_text(cand) is None:
                    created_at = cand

            info_hash = torrent_hash_of(None, magnet) or row_hash

            results.append(
                ResourceItem(
                    source=self.id,
                    provider=self.id,
                    title=title,
                    fansub_name=extract_fansub_name(title),
                    magnet=magnet,
                    size=size,
                    created_at=created_at,
                    bgm_id=None,
                    detail_url=detail_url,
                    info_hash=info_hash,
                )
            )
        return results

    async def search(self, criteria: SearchCriteria, bgm_id: int | None, page: int) -> SearchResult:
        # Mikan search page has no pagination.
        if page > 1:
            return SearchResult(results=[], has_more=False)
        extra_terms = extra_query_terms(criteria.quality, criteria.format)
        effective_keyword = build_effective_keyword(criteria.keyword or "", extra_terms, criteria.fansub_name)
        resp = await http_get(self._search_url(), params={"searchstr": effective_keyword})
        return SearchResult(results=self._parse_page(resp.text), has_more=False)

    def build_rss_urls(self, rule) -> list[str]:
        query = urlencode({"searchstr": strip_query_quotes(rule.keyword or "")})
        return [f"{self._rss_url()}?{query}"]

    def parse_feed(self, xml_bytes: bytes) -> list[ResourceItem]:
        root = ElementTree.fromstring(xml_bytes)
        items: list[ResourceItem] = []

        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            if not title:
                continue

            enclosure_el = item.find("enclosure")
            enclosure_url = (enclosure_el.get("url") or "").strip() if enclosure_el is not None else ""
            enclosure_length = (enclosure_el.get("length") or "").strip() if enclosure_el is not None else ""

            link_text = (item.findtext("link") or "").strip()
            detail_url = link_text if link_text.startswith(("http://", "https://")) else None
            guid_text = (item.findtext("guid") or "").strip()

            magnet = None
            info_hash = None
            if enclosure_url.startswith("magnet:"):
                magnet = enclosure_url
                info_hash = torrent_hash_of(None, magnet)
            elif enclosure_url:
                hash_match = _HEX40_RE.search(enclosure_url)
                if hash_match:
                    info_hash = hash_match.group(1).lower()
                    magnet = build_magnet_from_hash(info_hash, title)
            if not magnet:
                continue

            size = int(enclosure_length) if enclosure_length.isdigit() else None
            created_at = (item.findtext("pubDate") or "").strip() or None

            for child in item:
                if _local_name(child.tag) == "torrent":
                    for sub in child:
                        sub_name = _local_name(sub.tag)
                        sub_text = (sub.text or "").strip()
                        if sub_name == "contentLength" and size is None and sub_text.isdigit():
                            size = int(sub_text)
                        elif sub_name == "pubDate" and created_at is None and sub_text:
                            created_at = sub_text
                        elif sub_name == "link" and detail_url is None and sub_text.startswith(("http://", "https://")):
                            detail_url = sub_text

            items.append(
                ResourceItem(
                    source=self.id,
                    provider=self.id,
                    title=title,
                    fansub_name=extract_fansub_name(title),
                    magnet=magnet,
                    size=size,
                    created_at=created_at,
                    detail_url=detail_url,
                    guid=guid_text or detail_url or magnet,
                    info_hash=info_hash,
                )
            )
        return items
