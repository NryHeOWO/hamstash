"""Bahamut AniGamer (ani.gamer.com.tw) danmaku search, episode parsing, and fetcher."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import re
import sys
from typing import Any
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup
import httpx

from custom.services.danmaku_titles import strip_subtitle
from custom.services.danmaku_types import DanmakuError, DanmakuItem
from services import subtitles
from services.proxy import get_proxy_url, make_client

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

BASE_URL = "https://ani.gamer.com.tw"
SEARCH_URL = f"{BASE_URL}/search.php"
REF_URL = f"{BASE_URL}/animeRef.php"
VIDEO_URL = f"{BASE_URL}/animeVideo.php"
DANMU_AJAX_URL = f"{BASE_URL}/ajax/danmuGet.php"
DANMU_API_URL = "https://api.gamer.com.tw/anime/v1/danmu.php"

_LCMAP_TRADITIONAL_CHINESE = 0x04000000
_S2T_PHRASE_FIXES = (
    ("關于", "關於"),
    ("對于", "對於"),
    ("屬于", "屬於"),
    ("終于", "終於"),
    ("由于", "由於"),
    ("基于", "基於"),
    ("至于", "至於"),
)
_FALLBACK_S2T_SRC = (
    "战国龙进击莲术间谍灭电锯独摇滚关转变这档圆胆党剑圣骑师学园恋爱恶兽灵异游戏录传说记剧场终极无敌双樱蓝红银风云飞机动画猫犬鸟鱼梦实验东亚华丽万岁时节号边线网络乐团队长门开启杀伤残响效应让请谁们个为与从来过还达运连选总结约绘继续绿维编缘缩罗罚听职联胜脑脸舰艺苍苏药获萤补装复见观视觉览触计认讨训议讲许论设访证评识词译试诗话该详语误诱诸诺读课调谈谋谢谨谱贝负贡财责贤败货质贩贪贫购贯贱贴贵贷贸费贺贼贾贿资赏赐赔赖赚赛赞赠赢赶赵趋跃践踪车轨轩轮软轰轻载较辅辆辈辉辑输辖辞辩农迅违远迟迹适逊递逻遗遥邓邮邻郑乡酿释里鉴针钉钓钟钢钦钱钻铁铃铅铭银销锁锅锋错锦锡键锤镇镜闪闭问闯闰闲闷闹闻阁阀阅阳阴阵阶际陆陈险随隐隶难雏雕雾霁韦韩韵页顶顷项顺须顽顾顿颁颂预领颇颈颊频颗题颜额颠类飘饥饭饮饰饱饲饶饺饼饿馆马驭驯驰驱驳驴驻驹驾骂骄骆骇验骗骚骤鲜鲸鸡鸣鸥鸦鸭鸿鸽鹅鹊鹏鹤鹰麦黄点齐齿龄龟"
)
_FALLBACK_S2T_DST = (
    "戰國龍進擊蓮術間諜滅電鋸獨搖滾關轉變這檔圓膽黨劍聖騎師學園戀愛惡獸靈異遊戲錄傳說記劇場終極無敵雙櫻藍紅銀風雲飛機動畫貓犬鳥魚夢實驗東亞華麗萬歲時節號邊線網絡樂團隊長門開啟殺傷殘響效應讓請誰們個為與從來過還達運連選總結約繪繼續綠維編緣縮羅罰聽職聯勝腦臉艦藝蒼蘇藥獲螢補裝複見觀視覺覽觸計認討訓議講許論設訪證評識詞譯試詩話該詳語誤誘諸諾讀課調談謀謝謹譜貝負貢財責賢敗貨質販貪貧購貫賤貼貴貸貿費賀賊賈賄資賞賜賠賴賺賽讚贈贏趕趙趨躍踐蹤車軌軒輪軟轟輕載較輔輛輩輝輯輸轄辭辯農迅違遠遲跡適遜遞邏遺遙鄧郵鄰鄭鄉釀釋裡鑑針釘釣鐘鋼欽錢鑽鐵鈴鉛銘銀銷鎖鍋鋒錯錦錫鍵錘鎮鏡閃閉問闖閏閒悶鬧聞閣閥閱陽陰陣階際陸陳險隨隱隸難雛雕霧霽韋韓韻頁頂頃項順須頑顧頓頒頌預領頗頸頰頻顆題顏額顛類飄饑飯飲飾飽飼饒餃餅餓館馬馭馴馳驅駁驢駐駒駕罵驕駱駭驗騙騷驟鮮鯨雞鳴鷗鴉鴨鴻鴿鵝鵲鵬鶴鷹麥黃點齊齒齡龜"
)
_FALLBACK_S2T_TABLE = str.maketrans(_FALLBACK_S2T_SRC, _FALLBACK_S2T_DST)

_REF_SN_RE = re.compile(r"(?:animeRef\.php\?[^#\s]*\bsn=|^ref:)(\d+)", re.I)
_VIDEO_SN_RE = re.compile(r"(?:animeVideo\.php\?[^#\s]*\bsn=|^sn[=:\s]?)(\d+)", re.I)
_GEO_ERROR_MARKERS = ("目前所在的地區無法觀看", "所在地區無法觀看", "僅限台灣", "地區限制")
_ACCESS_ERROR_MARKERS = ("年滿 18", "年滿18", "未滿18", "請先登入", "年齡驗證")
_BODY_ERROR_MARKERS = (
    "目前無此動畫",
    "動畫授權已到期",
    "無法觀看",
    *_GEO_ERROR_MARKERS,
    *_ACCESS_ERROR_MARKERS,
)

_CLOUDFLARE_MSG = (
    "巴哈姆特動畫瘋觸發 Cloudflare 防護（403），關鍵字搜尋暫時無法使用。"
    "請直接貼上動畫瘋影片連結或 sn 編號（例如 https://ani.gamer.com.tw/animeVideo.php?sn=12345 "
    "或直接輸入 12345），並確認網路／代理可連線台灣節點。"
)

_SN_IN_TEXT_RE = re.compile(r"(?:anime(?:Video|Ref)\.php\?[^#\s]*\bsn=|^sn[=:\s]?)(\d+)", re.I)
_DIGITS_RE = re.compile(r"^(\d{2,12})$")
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

# Bahamut position: 0 = scroll, 1 = top fixed, 2 = bottom fixed -> internal ASS mode
_BAHAMUT_POS_TO_MODE = {0: 1, 1: 5, 2: 4}
# Bahamut size: 0 = small, 1 = normal, 2 = large -> standard pixel scale
_BAHAMUT_SIZE_TO_PX = {0: 18, 1: 25, 2: 36}


def _build_headers(referer: str = f"{BASE_URL}/") -> dict[str, str]:
    return {
        "User-Agent": USER_AGENT,
        "Referer": referer,
        "Origin": BASE_URL,
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }


def _is_cloudflare_block(status_code: int, text: str) -> bool:
    if status_code in (403, 503):
        return True
    sample = text[:4096].lower()
    markers = (
        "just a moment...",
        "cf-browser-verification",
        "challenge-platform",
        "attention required! | cloudflare",
        "checking your browser before accessing",
    )
    return any(marker in sample for marker in markers)


def simplified_to_traditional(text: str) -> str:
    """Convert Simplified Chinese to Traditional Chinese without extra dependencies."""
    if not text:
        return text
    converted = text
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32
            lcmap = kernel32.LCMapStringEx
            lcmap.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.LPCWSTR,
                ctypes.c_int,
                wintypes.LPWSTR,
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.LPARAM,
            ]
            lcmap.restype = ctypes.c_int
            needed = lcmap("zh-TW", _LCMAP_TRADITIONAL_CHINESE, text, -1, None, 0, None, None, 0)
            if needed > 0:
                buf = ctypes.create_unicode_buffer(needed)
                if lcmap("zh-TW", _LCMAP_TRADITIONAL_CHINESE, text, -1, buf, needed, None, None, 0) > 0:
                    converted = buf.value
        except Exception:
            converted = text.translate(_FALLBACK_S2T_TABLE)
    else:
        converted = text.translate(_FALLBACK_S2T_TABLE)
    for src, dst in _S2T_PHRASE_FIXES:
        converted = converted.replace(src, dst)
    return converted


def parse_bahamut_input(raw: str) -> tuple[str, str]:
    """Parse user query into ("ref_sn", digits), ("sn", digits), or ("keyword", text)."""
    text = raw.strip()
    if not text:
        return ("keyword", "")
    if m := _REF_SN_RE.search(text):
        return ("ref_sn", m.group(1))
    if m := _VIDEO_SN_RE.search(text):
        return ("sn", m.group(1))
    if "ani.gamer.com.tw" in text.lower():
        parsed = urlparse(text)
        sn_vals = parse_qs(parsed.query).get("sn")
        if sn_vals and sn_vals[0].isdigit():
            kind = "ref_sn" if "animeref.php" in parsed.path.lower() else "sn"
            return (kind, sn_vals[0])
    if m := _DIGITS_RE.match(text):
        return ("sn", m.group(1))
    return ("keyword", text)


def _extract_sn_from_href(href: str) -> str | None:
    if not href:
        return None
    m = re.search(r"[?&]sn=(\d+)", href)
    return m.group(1) if m else None


def parse_bahamut_search_html(html_text: str) -> list[dict[str, Any]]:
    """Parse ani.gamer.com.tw/search.php HTML strictly within the search result container."""
    soup = BeautifulSoup(html_text, "html.parser")
    container = (
        soup.select_one(".animate-theme-list .theme-list-block")
        or soup.select_one(".animate-theme-list")
        or soup.select_one(".theme-list-block")
    )
    if container is None:
        return []
    anchors = container.select("a.theme-list-main")
    if not anchors:
        return []

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for anchor in anchors:
        href = str(anchor.get("href") or "")
        sn = _extract_sn_from_href(href)
        if not sn:
            continue
        is_ref = "animeref.php" in href.lower()
        item_id = f"ref:{sn}" if is_ref else sn
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)

        title_el = anchor.select_one(".theme-name")
        title = title_el.get_text(" ", strip=True) if title_el else anchor.get_text(" ", strip=True)
        img = anchor.select_one("img")
        cover = None
        if img:
            raw_cover = str(img.get("data-src") or img.get("src") or "").strip()
            if raw_cover.startswith("//"):
                raw_cover = f"https:{raw_cover}"
            if raw_cover.startswith(("http://", "https://")):
                cover = raw_cover
            if not title and img.get("alt"):
                title = str(img.get("alt")).strip()

        time_el = anchor.select_one(".theme-time")
        num_el = anchor.select_one(".theme-number")
        ep_count = None
        if num_el:
            m = re.search(r"(\d+)", num_el.get_text())
            if m:
                ep_count = int(m.group(1))

        time_text = time_el.get_text(" ", strip=True) if time_el else ""
        if time_text:
            subtitle = time_text
        elif ep_count is None and num_el and num_el.get_text(" ", strip=True):
            subtitle = num_el.get_text(" ", strip=True)
        else:
            subtitle = item_id if is_ref else f"sn={sn}"

        items.append(
            {
                "source": "bahamut",
                "id": item_id,
                "title": title or (item_id if is_ref else f"sn={sn}"),
                "cover": cover,
                "episode_count": ep_count,
                "subtitle": subtitle,
                "direct": False,
            }
        )
    return items


def _extract_system_message(soup: BeautifulSoup, page_title: str) -> str:
    msg_el = (
        soup.select_one(".msg_box")
        or soup.select_one(".error-msg")
        or soup.select_one(".dialogify")
        or soup.select_one("main")
    )
    raw = msg_el.get_text(" ", strip=True) if msg_el else ""
    if not raw and soup.body:
        raw = soup.body.get_text(" ", strip=True)
    cleaned = " ".join(raw.split())
    if page_title and cleaned.startswith(page_title):
        cleaned = cleaned[len(page_title):].strip()
    cleaned = re.sub(r"^(?:系統)?訊息\s*", "", cleaned).strip()
    cleaned = re.sub(r"\s*(?:確定|返回上一頁|返回)$", "", cleaned).strip()
    return cleaned[:200] or page_title or "動畫瘋回傳系統訊息頁"


def _raise_for_bahamut_message(msg: str) -> None:
    if any(marker in msg for marker in _GEO_ERROR_MARKERS):
        raise DanmakuError(403, f"巴哈姆特動畫瘋地區限制：{msg}（請確認網路或設定台灣節點代理後重試）")
    if any(marker in msg for marker in _ACCESS_ERROR_MARKERS):
        raise DanmakuError(403, f"巴哈姆特動畫瘋存取受限：{msg}（可能需要年齡驗證或登入，無法自動取得分集）")
    raise DanmakuError(404, f"巴哈姆特動畫瘋系統訊息：{msg}（請確認番劇仍在上架中，或確認網路／台灣節點代理設定）")


def parse_bahamut_episodes_html(
    html_text: str,
    fallback_sn: str,
    *,
    final_url: str | None = None,
) -> dict[str, Any]:
    """Extract episode list and title from ani.gamer.com.tw/animeVideo.php HTML."""
    soup = BeautifulSoup(html_text, "html.parser")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    has_anime_marker = soup.select_one("div.anime_name, .anime_name, #ani_video, .anime-title") is not None
    has_season = soup.select_one("section.season, .season") is not None

    is_system_title = (
        "系統訊息" in page_title
        or "錯誤" in page_title
        or ("巴哈姆特電玩資訊站" in page_title and "動畫瘋" not in page_title and not has_anime_marker and not has_season)
    )
    if is_system_title:
        _raise_for_bahamut_message(_extract_system_message(soup, page_title))

    if not has_anime_marker and not has_season:
        body_text = " ".join((soup.body.get_text(" ", strip=True) if soup.body else "").split())
        if any(marker in body_text for marker in _BODY_ERROR_MARKERS):
            _raise_for_bahamut_message(_extract_system_message(soup, page_title))

    title_el = soup.select_one("div.anime_name h1") or soup.select_one(".anime_name h1") or soup.select_one("title")
    anime_title = title_el.get_text(" ", strip=True) if title_el else f"sn={fallback_sn}"
    anime_title = re.sub(r"\s*-\s*巴哈姆特動畫瘋.*$", "", anime_title).strip()

    anchors = soup.select('section.season a[data-ani-video-sn], section.season a[href*="?sn="]')
    if not anchors:
        anchors = soup.select('.season a[href*="sn="]')

    episodes: list[dict[str, Any]] = []
    seen_sns: set[str] = set()
    for anchor in anchors:
        ep_sn = str(anchor.get("data-ani-video-sn") or "").strip()
        if not ep_sn:
            ep_sn = _extract_sn_from_href(str(anchor.get("href") or "")) or ""
        if not ep_sn.isdigit() or ep_sn in seen_sns:
            continue
        seen_sns.add(ep_sn)

        label = anchor.get_text(" ", strip=True) or ep_sn
        ep_num: float | None = None
        if re.fullmatch(r"\d+(?:\.\d+)?", label):
            ep_num = float(label)
        else:
            ep_num = subtitles.episode_number(label)

        display_title = f"第{label}話" if re.fullmatch(r"\d+(?:\.\d+)?", label) else label
        episodes.append(
            {
                "episode_id": ep_sn,
                "index": label,
                "title": display_title,
                "long_title": "",
                "badge": "",
                "episode_num": ep_num,
                "duration_sec": None,
            }
        )

    if not episodes:
        is_ref_url = final_url is not None and "animeref.php" in final_url.lower()
        if fallback_sn.isdigit() and not is_ref_url and has_anime_marker:
            episodes.append(
                {
                    "episode_id": fallback_sn,
                    "index": "1",
                    "title": anime_title or f"sn={fallback_sn}",
                    "long_title": "",
                    "badge": "",
                    "episode_num": None,
                    "duration_sec": None,
                }
            )
        else:
            raise DanmakuError(
                502,
                "無法解析巴哈姆特動畫瘋分集清單（頁面未包含分集列表，可能因地區限制或頁面異常，請確認台灣節點代理或直接貼上單集 animeVideo.php?sn= 連結）",
            )

    direct_match = fallback_sn if any(ep["episode_id"] == fallback_sn for ep in episodes) else None
    return {
        "title": anime_title or f"sn={fallback_sn}",
        "episodes": episodes,
        "direct_episode_id": direct_match,
        "warning": None,
    }


def _build_search_candidates(
    keyword: str,
    extra_candidates: list[str] | None = None,
) -> list[str]:
    trad = simplified_to_traditional(keyword).strip()
    stripped_trad = strip_subtitle(trad)
    compact = re.sub(r"\s+", "", trad)
    compact_stripped = re.sub(r"\s+", "", stripped_trad) if stripped_trad else ""

    raw_pool: list[str] = [trad, stripped_trad, compact, compact_stripped, keyword.strip()]
    for extra in extra_candidates or []:
        extra_clean = (extra or "").strip()
        if not extra_clean:
            continue
        extra_trad = simplified_to_traditional(extra_clean).strip()
        raw_pool.append(extra_trad)
        raw_pool.append(strip_subtitle(extra_trad))

    candidates: list[str] = []
    seen_cf: set[str] = set()
    for cand in raw_pool:
        if not cand:
            continue
        cf = cand.casefold()
        if cf in seen_cf:
            continue
        seen_cf.add(cf)
        candidates.append(cand)
        if len(candidates) >= 5:
            break
    return candidates


async def search_bahamut(
    query: str,
    extra_candidates: list[str] | None = None,
) -> dict[str, Any]:
    """Search Bahamut AniGamer by keyword (auto S2T + subtitle stripping) or resolve direct sn/ref URL input."""
    kind, value = parse_bahamut_input(query)
    if not value:
        raise DanmakuError(400, "請輸入關鍵字或巴哈姆特動畫瘋連結 / sn 編號")

    headers = _build_headers()
    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            if kind in ("sn", "ref_sn"):
                is_ref = kind == "ref_sn"
                target_url = REF_URL if is_ref else VIDEO_URL
                item_id = f"ref:{value}" if is_ref else value
                title = f"巴哈姆特動畫瘋 ({item_id})"
                ep_count = None
                warning = None
                try:
                    resp = await client.get(target_url, params={"sn": value})
                    if resp.status_code == 200 and not _is_cloudflare_block(resp.status_code, resp.text):
                        final_url = str(resp.url)
                        resolved_sn = (
                            _extract_sn_from_href(final_url) or value
                            if "animevideo.php" in final_url.lower()
                            else value
                        )
                        parsed = parse_bahamut_episodes_html(resp.text, resolved_sn, final_url=final_url)
                        title = parsed["title"]
                        ep_count = len(parsed["episodes"]) or None
                        if is_ref and "animevideo.php" in final_url.lower():
                            item_id = resolved_sn
                    elif _is_cloudflare_block(resp.status_code, resp.text):
                        if is_ref:
                            raise DanmakuError(403, _CLOUDFLARE_MSG)
                        warning = "動畫瘋網頁觸發 Cloudflare，已直接鎖定目前 sn，仍可嘗試透過 API 下載彈幕。"
                except DanmakuError:
                    raise
                except httpx.HTTPError:
                    pass
                return {
                    "items": [
                        {
                            "source": "bahamut",
                            "id": item_id,
                            "title": title,
                            "cover": None,
                            "episode_count": ep_count,
                            "subtitle": f"sn={item_id}" if not item_id.startswith("ref:") else item_id,
                            "direct": True,
                        }
                    ],
                    "warning": warning,
                    "matched_query": value,
                }

            for candidate in _build_search_candidates(value, extra_candidates):
                resp = await client.get(SEARCH_URL, params={"keyword": candidate})
                if _is_cloudflare_block(resp.status_code, resp.text):
                    raise DanmakuError(403, _CLOUDFLARE_MSG)
                resp.raise_for_status()
                items = parse_bahamut_search_html(resp.text)
                if items:
                    return {"items": items, "warning": None, "matched_query": candidate}
            return {"items": [], "warning": None, "matched_query": None}
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        raise DanmakuError(502, f"連線巴哈姆特動畫瘋失敗，請檢查網路或代理設定（{exc.__class__.__name__}）") from exc


async def get_bahamut_episodes(target_id: str) -> dict[str, Any]:
    """Fetch episode list via animeRef.php (for ref: IDs) or animeVideo.php (for episode SNs)."""
    kind, sn = parse_bahamut_input(target_id)
    if kind not in ("sn", "ref_sn") or not sn.isdigit():
        raise DanmakuError(400, "無效的動畫瘋 sn 編號")

    is_ref = kind == "ref_sn"
    target_url = REF_URL if is_ref else VIDEO_URL
    headers = _build_headers()
    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(target_url, params={"sn": sn})
            if _is_cloudflare_block(resp.status_code, resp.text):
                if is_ref:
                    raise DanmakuError(403, _CLOUDFLARE_MSG)
                return {
                    "title": f"sn={sn}",
                    "episodes": [
                        {
                            "episode_id": sn,
                            "index": "1",
                            "title": f"sn={sn}",
                            "long_title": "",
                            "badge": "",
                            "episode_num": None,
                            "duration_sec": None,
                        }
                    ],
                    "direct_episode_id": sn,
                    "warning": "無法取得劇集列表（Cloudflare 阻擋），已直接使用目前 sn，仍可嘗試下載該集彈幕。",
                }
            resp.raise_for_status()
            final_url = str(resp.url)
            resolved_sn = (
                _extract_sn_from_href(final_url) or sn
                if "animevideo.php" in final_url.lower()
                else sn
            )
            return parse_bahamut_episodes_html(resp.text, resolved_sn, final_url=final_url)
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        raise DanmakuError(502, f"取得動畫瘋劇集列表失敗（{exc.__class__.__name__}）") from exc


def _parse_color_rgb(raw: Any) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw & 0xFFFFFF
    s = str(raw or "").strip()
    if not s:
        return 0xFFFFFF
    if s.startswith("#") or (len(s) == 6 and any(c in "abcdefABCDEF" for c in s)):
        if m := _HEX_COLOR_RE.match(s):
            return int(m.group(1), 16)
    if s.lower().startswith("0x"):
        try:
            return int(s, 16) & 0xFFFFFF
        except ValueError:
            return 0xFFFFFF
    if s.isdigit():
        return int(s) & 0xFFFFFF
    if m := _HEX_COLOR_RE.match(s):
        return int(m.group(1), 16)
    return 0xFFFFFF


def _parse_size_px(raw: Any) -> int:
    try:
        val = int(float(raw))
    except (TypeError, ValueError):
        return 25
    if val in _BAHAMUT_SIZE_TO_PX:
        return _BAHAMUT_SIZE_TO_PX[val]
    return val if val > 0 else 25


def _unwrap_danmu_entries(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("danmu"), list):
            return data["danmu"]
        if isinstance(data, list):
            return data
        if isinstance(payload.get("danmu"), list):
            return payload["danmu"]
    return []


def parse_bahamut_danmaku_json(payload: Any) -> list[DanmakuItem]:
    """Defensively parse both Bahamut danmaku JSON shapes into DanmakuItem list.

    Format A (official ani.gamer.com.tw / api.gamer.com.tw):
      {"text": "...", "color": "#FFFFFF", "size": 1, "position": 0, "time": 125}
      (time is in 0.1s deciseconds; position: 0=scroll, 1=top, 2=bottom)

    Format B (compact comma-delimited string):
      {"c": "time,mode,size,color,...", "m": "text"}
    """
    entries = _unwrap_danmu_entries(payload)
    items: list[DanmakuItem] = []

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        if "text" in entry:
            text = str(entry.get("text") or "").strip()
            if not text:
                continue
            try:
                time_sec = float(entry.get("time", 0)) / 10.0
            except (TypeError, ValueError):
                continue
            if not math.isfinite(time_sec) or time_sec < 0:
                continue
            try:
                pos = int(entry.get("position", 0))
            except (TypeError, ValueError):
                pos = 0
            mode = _BAHAMUT_POS_TO_MODE.get(pos, 1)
            font_size = _parse_size_px(entry.get("size", 1))
            color_rgb = _parse_color_rgb(entry.get("color", "#FFFFFF"))
            items.append(
                DanmakuItem(
                    time_sec=time_sec,
                    mode=mode,
                    font_size=font_size,
                    color_rgb=color_rgb,
                    text=text,
                )
            )
            continue

        if "c" in entry and "m" in entry:
            text = str(entry.get("m") or "").strip()
            if not text:
                continue
            parts = [part.strip() for part in str(entry.get("c") or "").split(",")]
            if len(parts) < 4:
                continue
            try:
                time_sec = float(parts[0])
                raw_mode = int(parts[1])
            except ValueError:
                continue
            if not math.isfinite(time_sec) or time_sec < 0:
                continue
            if raw_mode == 0:
                mode = 1
            elif raw_mode in (1, 2, 3, 4, 5):
                mode = raw_mode
            else:
                continue
            font_size = _parse_size_px(parts[2])
            color_rgb = _parse_color_rgb(parts[3])
            items.append(
                DanmakuItem(
                    time_sec=time_sec,
                    mode=mode,
                    font_size=font_size,
                    color_rgb=color_rgb,
                    text=text,
                )
            )

    items.sort(key=lambda item: item.time_sec)
    return items


async def fetch_bahamut_danmaku(sn: str | int) -> list[DanmakuItem]:
    """Fetch Bahamut AniGamer danmaku via ajax/danmuGet.php with api.gamer.com.tw fallback."""
    kind, sn_str = parse_bahamut_input(str(sn))
    if kind != "sn" or not sn_str.isdigit():
        raise DanmakuError(400, f"無效的動畫瘋 sn 編號：{sn}")

    headers = _build_headers(referer=f"{VIDEO_URL}?sn={sn_str}")
    last_error: str | None = None

    try:
        async with make_client(get_proxy_url(), timeout=20.0, follow_redirects=True, headers=headers) as client:
            # Primary: POST https://ani.gamer.com.tw/ajax/danmuGet.php
            try:
                resp = await client.post(
                    DANMU_AJAX_URL,
                    data={"sn": sn_str},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                if resp.status_code == 200 and not _is_cloudflare_block(resp.status_code, resp.text):
                    payload = resp.json()
                    if isinstance(payload, (list, dict)) and not (isinstance(payload, dict) and payload.get("error")):
                        return parse_bahamut_danmaku_json(payload)
                elif _is_cloudflare_block(resp.status_code, resp.text):
                    last_error = "主介面觸發 Cloudflare 防護"
            except (httpx.HTTPError, ValueError) as exc:
                last_error = str(exc)

            # Fallback: GET https://api.gamer.com.tw/anime/v1/danmu.php?videoSn={sn}&geo=TW,HK
            api_resp = await client.get(
                DANMU_API_URL,
                params={"videoSn": sn_str, "geo": "TW,HK"},
            )
            if _is_cloudflare_block(api_resp.status_code, api_resp.text):
                raise DanmakuError(403, _CLOUDFLARE_MSG)
            api_resp.raise_for_status()
            try:
                api_payload = api_resp.json()
            except ValueError as exc:
                raise DanmakuError(502, "動畫瘋彈幕 API 回傳格式無效") from exc
            if isinstance(api_payload, dict) and api_payload.get("error"):
                err_obj = api_payload["error"]
                msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                raise DanmakuError(502, f"動畫瘋彈幕 API 回傳錯誤：{msg}")
            return parse_bahamut_danmaku_json(api_payload)
    except DanmakuError:
        raise
    except httpx.HTTPError as exc:
        detail = f"下載巴哈姆特動畫瘋彈幕失敗（{last_error or exc.__class__.__name__}），請確認網路或台灣代理節點"
        raise DanmakuError(502, detail) from exc
