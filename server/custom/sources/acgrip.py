"""ACG.RIP source adapter.

搜索: HTML 爬 /page/{page}?term=...。ACG.RIP 列表頁與 RSS 僅提供 .torrent 連結
(/t/{id}.torrent) 而無內嵌 magnet:, 因此保留絕對 .torrent URL 傳給 qBittorrent
(qbittorrent_client.add_torrent 以 urls 欄位提交, 官方支援 http/https .torrent URL)。
"""
from __future__ import annotations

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
    configured_url,
    extra_query_terms,
    extract_fansub_name,
    http_get,
    parse_size_text,
    strip_query_quotes,
)

DEFAULT_BASE_URL = "https://acg.rip"


class AcgRipAdapter(SourceAdapter):
    id = "acgrip"
    label = "ACG.RIP"
    supports_subject = False
    rate_limit_cooldown_ms = None
    rss_window_cap = 50
    URL_FIELDS = [
        ("base_url", "站點地址", DEFAULT_BASE_URL),
    ]

    def _base_url(self) -> str:
        return configured_url(self.id, "base_url", DEFAULT_BASE_URL).rstrip("/")

    def _parse_page(self, html: str) -> list[ResourceItem]:
        soup = BeautifulSoup(html, "html.parser")
        base_root = self._base_url() + "/"
        results: list[ResourceItem] = []

        for row in soup.select("table.post-index tr"):
            title_link = row.select_one('td.title span.title a[href^="/t/"]') or row.select_one(
                'td.title a[href^="/t/"]'
            )
            if title_link is None:
                continue

            dl_link = (
                row.select_one('td.action a[href^="magnet:"]')
                or row.select_one('td.action a[href$=".torrent"]')
                or row.select_one('a[href^="magnet:"]')
                or row.select_one('a[href$=".torrent"]')
            )
            if dl_link is None:
                continue

            raw_dl = (dl_link.get("href") or "").strip()
            if not raw_dl:
                continue

            if raw_dl.startswith("magnet:"):
                magnet = raw_dl
                info_hash = torrent_hash_of(None, magnet)
            else:
                magnet = urljoin(base_root, raw_dl)
                info_hash = None

            title = title_link.get_text(" ", strip=True)
            detail_href = (title_link.get("href") or "").strip()
            detail_url = urljoin(base_root, detail_href) if detail_href else None

            size_td = row.select_one("td.size")
            size = parse_size_text(size_td.get_text(strip=True)) if size_td else None

            date_time = row.select_one("td.date time")
            if date_time is not None:
                created_at = (date_time.get("datetime") or date_time.get_text(strip=True) or "").strip() or None
            else:
                date_td = row.select_one("td.date")
                created_at = date_td.get_text(strip=True) or None if date_td else None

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
        extra_terms = extra_query_terms(criteria.quality, criteria.format)
        effective_keyword = build_effective_keyword(criteria.keyword or "", extra_terms, criteria.fansub_name)
        resp = await http_get(
            f"{self._base_url()}/page/{page}",
            params={"term": effective_keyword},
        )
        results = self._parse_page(resp.text)
        return SearchResult(results=results, has_more=len(results) > 0)

    def build_rss_urls(self, rule) -> list[str]:
        query = urlencode({"term": strip_query_quotes(rule.keyword or "")})
        return [f"{self._base_url()}/.xml?{query}"]

    def parse_feed(self, xml_bytes: bytes) -> list[ResourceItem]:
        root = ElementTree.fromstring(xml_bytes)
        base_root = self._base_url() + "/"
        items: list[ResourceItem] = []

        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            if not title:
                continue

            enclosure_el = item.find("enclosure")
            enclosure_url = (enclosure_el.get("url") or "").strip() if enclosure_el is not None else ""
            enclosure_length = (enclosure_el.get("length") or "").strip() if enclosure_el is not None else ""
            if not enclosure_url:
                continue

            if enclosure_url.startswith("magnet:"):
                magnet = enclosure_url
                info_hash = torrent_hash_of(None, magnet)
            else:
                magnet = urljoin(base_root, enclosure_url)
                info_hash = None

            link_text = (item.findtext("link") or "").strip()
            detail_url = urljoin(base_root, link_text) if link_text else None
            guid_text = (item.findtext("guid") or "").strip()
            created_at = (item.findtext("pubDate") or "").strip() or None
            size = int(enclosure_length) if enclosure_length.isdigit() else None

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
