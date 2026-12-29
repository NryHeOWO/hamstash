"""Unit tests for read-only AnimeThemes client and router."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from custom.routers.themes_download import router as themes_router
from custom.services import animethemes_client

SAMPLE_PAYLOAD = {
    "anime": [
        {
            "id": 1,
            "name": "Bakemonogatari",
            "slug": "bakemonogatari",
            "year": 2009,
            "season": "Summer",
            "animethemes": [
                {
                    "type": "ED",
                    "sequence": 1,
                    "slug": "Bakemonogatari-ED1",
                    "song": {
                        "title": "Kimi no Shiranai Monogatari",
                        "artists": [{"name": "supercell"}],
                    },
                    "animethemeentries": [
                        {
                            "version": 1,
                            "episodes": "1-",
                            "nsfw": False,
                            "spoiler": False,
                        }
                    ],
                },
                {
                    "type": "OP",
                    "sequence": 1,
                    "slug": "Bakemonogatari-OP1",
                    "song": {
                        "title": "staple stable",
                        "artists": [{"name": "Chiwa Saitou"}],
                    },
                    "animethemeentries": [
                        {
                            "version": 1,
                            "episodes": "2-",
                            "nsfw": False,
                            "spoiler": True,
                        },
                        {
                            "version": 2,
                            "episodes": "2-",
                            "nsfw": False,
                            "spoiler": False,
                        },
                        {
                            "version": 3,
                            "episodes": "12",
                            "nsfw": False,
                            "spoiler": False,
                        },
                    ],
                },
            ],
        }
    ]
}

SEARCH_MULTI_PAYLOAD = {
    "anime": [
        SAMPLE_PAYLOAD["anime"][0],
        {
            "id": 2,
            "name": "Nisemonogatari",
            "slug": "nisemonogatari",
            "year": 2012,
            "season": "Winter",
            "animethemes": [
                {
                    "type": "OP",
                    "sequence": 4,
                    "slug": "Nisemonogatari-OP4",
                    "song": {
                        "title": "Platinum Disco",
                        "artists": [{"name": "Yuka Iguchi"}],
                    },
                    "animethemeentries": [{"episodes": "8-11"}],
                }
            ],
        },
    ]
}


class _FakeAsyncClient:
    def __init__(self, handler) -> None:
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def get(self, url, params=None, headers=None):
        return await self._handler("GET", url, params=params, headers=headers)

    async def post(self, url, json=None, headers=None):
        return await self._handler("POST", url, json=json, headers=headers)


class _FakeDB:
    def __init__(self, meta_row=None) -> None:
        self._meta_row = meta_row

    def query(self, _model):
        return self

    def filter_by(self, **_kwargs):
        return self

    def first(self):
        return self._meta_row


def _fake_response(status_code: int, payload: dict) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=payload,
        request=httpx.Request("GET", "https://example.test"),
    )


class AnimeThemesClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        animethemes_client.clear_cache()

    def test_normalize_anime_response_returns_song_metadata_only(self) -> None:
        normalized = animethemes_client.normalize_anime_response(SAMPLE_PAYLOAD, "MyAnimeList")
        self.assertIsNotNone(normalized)
        assert normalized is not None
        self.assertEqual(normalized["anime_name"], "Bakemonogatari")
        self.assertEqual(normalized["anime_slug"], "bakemonogatari")
        self.assertEqual(normalized["year"], 2009)
        self.assertEqual(normalized["season"], "Summer")
        self.assertEqual(normalized["match_method"], "MyAnimeList")
        self.assertEqual([t["type"] for t in normalized["themes"]], ["OP", "ED"])

        op = normalized["themes"][0]
        self.assertEqual(op["label"], "OP1")
        self.assertEqual(op["song_title"], "staple stable")
        self.assertEqual(op["artists"], ["Chiwa Saitou"])
        self.assertEqual(op["episodes"], "2-, 12")
        self.assertNotIn("entries", op)
        self.assertNotIn("videos", op)

        ed = normalized["themes"][1]
        self.assertEqual(ed["label"], "ED1")
        self.assertEqual(ed["song_title"], "Kimi no Shiranai Monogatari")
        self.assertEqual(ed["artists"], ["supercell"])
        self.assertEqual(ed["episodes"], "1-")
        self.assertNotIn("entries", ed)

    def test_normalize_empty_payload_returns_none(self) -> None:
        self.assertIsNone(animethemes_client.normalize_anime_response({"anime": []}, "title"))
        self.assertIsNone(animethemes_client.normalize_anime_response({}, "title"))

    async def test_lookup_falls_back_mal_anilist_anidb_then_title(self) -> None:
        calls: list[tuple[dict, str]] = []

        async def fake_fetch(params: dict, match_method: str):
            calls.append((params, match_method))
            if match_method == "AniDB":
                return animethemes_client.normalize_anime_response(SAMPLE_PAYLOAD, match_method), None
            return None, None

        with (
            mock.patch.object(
                animethemes_client.id_mapping_cache,
                "lookup",
                new=mock.AsyncMock(return_value={"anidb_id": 6327, "mal_id": 5081}),
            ),
            mock.patch.object(
                animethemes_client.arm_client,
                "query_by_anidb",
                new=mock.AsyncMock(return_value={"anilist": 5081, "myanimelist": 5081, "anidb": 6327}),
            ),
            mock.patch.object(animethemes_client, "_fetch_anime", side_effect=fake_fetch),
        ):
            res = await animethemes_client.lookup_anime_themes(bgm_id=1671, title="Bakemonogatari")
            self.assertIsNotNone(res)
            self.assertEqual([m for _, m in calls], ["MyAnimeList", "AniList", "AniDB"])
            # Cached call should not trigger another _fetch_anime.
            res2 = await animethemes_client.lookup_anime_themes(bgm_id=1671, title="Bakemonogatari")
            self.assertEqual(res, res2)
            self.assertEqual(len(calls), 3)

    def test_parse_mal_theme_string_edge_cases(self) -> None:
        op = animethemes_client.parse_mal_theme_string(
            '"Love Dramatic feat. Rikka Ihara (ラブ・ドラマティック feat.伊原六花)" by Masayuki Suzuki (鈴木雅之) (eps 1-12)',
            "OP",
            1,
        )
        self.assertEqual(
            op,
            {
                "slug": "OP1",
                "type": "OP",
                "sequence": 1,
                "label": "OP1",
                "song_title": "Love Dramatic feat. Rikka Ihara (ラブ・ドラマティック feat.伊原六花)",
                "artists": ["Masayuki Suzuki (鈴木雅之)"],
                "episodes": "1-12",
            },
        )

        ed1 = animethemes_client.parse_mal_theme_string(
            '1: "Sentimental Crisis (センチメンタルクライシス)" by halca (eps 1-2,4-12)',
            "ED",
            9,
        )
        self.assertEqual(ed1["sequence"], 1)
        self.assertEqual(ed1["label"], "ED1")
        self.assertEqual(ed1["artists"], ["halca"])
        self.assertEqual(ed1["episodes"], "1-2,4-12")

        ed2 = animethemes_client.parse_mal_theme_string(
            '2: "Chikatto Chika Chika♡ (チカっとチカ千花っ♡)" by Chika Fujiwara (CV: Konomi Kohara) (eps 3)',
            "ED",
            9,
        )
        self.assertEqual(ed2["artists"], ["Chika Fujiwara (CV: Konomi Kohara)"])
        self.assertEqual(ed2["episodes"], "3")

        no_eps = animethemes_client.parse_mal_theme_string('3: "Gurenge" by LiSA', "OP", 1)
        self.assertEqual(no_eps["sequence"], 3)
        self.assertEqual(no_eps["episodes"], "")
        self.assertEqual(no_eps["artists"], ["LiSA"])

        unquoted = animethemes_client.parse_mal_theme_string("1: Song Title by Artist A (CV: X, Y), Artist B (ep 1)", "OP", 1)
        self.assertEqual(unquoted["song_title"], "Song Title")
        self.assertEqual(unquoted["artists"], ["Artist A (CV: X, Y)", "Artist B"])
        self.assertEqual(unquoted["episodes"], "1")

    def test_parse_mal_anime_html_skips_popup_rows(self) -> None:
        html = """
        <html><body>
          <h1 class="title-name">Kaguya-sama wa Kokurasetai</h1>
          <div class="theme-songs opnening"><table>
            <tr><td><div class="oped-popup-button">Spotify</div></td></tr>
            <tr><td width="84%">"Love Dramatic feat. Rikka Ihara" <span class="theme-song-artist">by Masayuki Suzuki</span> <span class="theme-song-episode">(eps 1-12)</span><input type="hidden" value="ignored"/></td></tr>
          </table></div>
          <div class="theme-songs ending"><table>
            <tr><td width="84%"><span class="theme-song-index">1:</span> "Sentimental Crisis" <span class="theme-song-artist">by halca</span> <span class="theme-song-episode">(eps 1-2,4-12)</span></td></tr>
            <tr><td width="84%"><span class="theme-song-index">2:</span> "Chikatto Chika Chika♡" <span class="theme-song-artist">by Chika Fujiwara (CV: Konomi Kohara)</span> <span class="theme-song-episode">(eps 3)</span></td></tr>
          </table></div>
        </body></html>
        """
        parsed = animethemes_client._parse_mal_anime_html(html, 37999)
        self.assertEqual(parsed["data_source"], "mal")
        self.assertEqual(parsed["anime_name"], "Kaguya-sama wa Kokurasetai")
        self.assertEqual([t["label"] for t in parsed["themes"]], ["OP1", "ED1", "ED2"])
        self.assertEqual(parsed["themes"][0]["episodes"], "1-12")
        self.assertEqual(parsed["themes"][2]["artists"], ["Chika Fujiwara (CV: Konomi Kohara)"])

    async def test_lookup_503_short_circuits_and_falls_back_to_jikan(self) -> None:
        at_calls = 0

        async def fake_at(_params: dict, match_method: str):
            nonlocal at_calls
            at_calls += 1
            return None, (503, "AnimeThemes.moe 服務暫時不可用（HTTP 503）")

        jikan_result = animethemes_client.normalize_jikan_themes_response(
            {"openings": ['"Love Dramatic" by Masayuki Suzuki (eps 1-12)'], "endings": []},
            mal_id=37999,
            anime_name="Kaguya-sama",
            data_source="jikan",
        )
        with (
            mock.patch.object(animethemes_client, "_fetch_anime", side_effect=fake_at),
            mock.patch.object(
                animethemes_client,
                "_fetch_jikan_themes",
                new=mock.AsyncMock(return_value=(jikan_result, None)),
            ) as mock_jikan,
        ):
            res = await animethemes_client.lookup_anime_themes(mal_id=37999, title="Kaguya-sama")

        self.assertEqual(at_calls, 1)
        mock_jikan.assert_awaited_once()
        self.assertIsNotNone(res)
        self.assertEqual(res["data_source"], "jikan")
        self.assertEqual(res["themes"][0]["song_title"], "Love Dramatic")

    async def test_search_503_falls_back_to_jikan_and_then_mal(self) -> None:
        jikan_payload = {
            "data": [
                {"mal_id": 37999, "title": "Kaguya-sama: Love is War", "year": 2019, "season": "winter"},
                {"mal_id": 40591, "title": "Kaguya-sama: Love is War Season 2", "year": 2020, "season": "spring"},
            ]
        }
        jikan_themes_payload = {
            "data": {
                "openings": ['"Love Dramatic" by Masayuki Suzuki (eps 1-12)'],
                "endings": ['1: "Sentimental Crisis" by halca (eps 1-2,4-12)'],
            }
        }

        async def handler_jikan(method: str, url: str, params=None, headers=None, json=None):
            if "api.animethemes.moe" in url:
                return httpx.Response(503, text="503", request=httpx.Request("GET", url))
            if url.endswith("/v4/anime"):
                return _fake_response(200, jikan_payload)
            if url.endswith("/v4/anime/37999/themes"):
                return _fake_response(200, jikan_themes_payload)
            raise AssertionError(f"Unexpected URL: {url}")

        with (
            mock.patch.object(animethemes_client.asyncio, "sleep", new=mock.AsyncMock()),
            mock.patch.object(
                animethemes_client,
                "make_client",
                side_effect=lambda *_a, **_kw: _FakeAsyncClient(handler_jikan),
            ),
        ):
            items = await animethemes_client.search_anime_themes("Kaguya-sama")

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["data_source"], "jikan")
        self.assertTrue(items[0]["themes_loaded"])
        self.assertEqual(items[0]["themes"][0]["song_title"], "Love Dramatic")
        self.assertFalse(items[1]["themes_loaded"])

        # Jikan timeout falls back to MAL direct
        animethemes_client.clear_cache()

        async def handler_mal(method: str, url: str, params=None, headers=None, json=None):
            if "api.animethemes.moe" in url:
                return httpx.Response(503, text="503", request=httpx.Request("GET", url))
            if "api.jikan.moe" in url:
                raise httpx.ConnectTimeout("timeout")
            if "search/prefix.json" in url:
                return _fake_response(
                    200,
                    {
                        "categories": [
                            {
                                "type": "anime",
                                "items": [{"id": 37999, "name": "Kaguya-sama", "payload": {"start_year": 2019}}],
                            }
                        ]
                    },
                )
            if "myanimelist.net/anime/37999" in url:
                return httpx.Response(
                    200,
                    text='<h1 class="title-name">Kaguya-sama</h1><div class="theme-songs opnening"><table><tr><td>"Love Dramatic" <span class="theme-song-artist">by Masayuki Suzuki</span> (eps 1-12)</td></tr></table></div>',
                    request=httpx.Request("GET", url),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with (
            mock.patch.object(animethemes_client.asyncio, "sleep", new=mock.AsyncMock()),
            mock.patch.object(
                animethemes_client,
                "make_client",
                side_effect=lambda *_a, **_kw: _FakeAsyncClient(handler_mal),
            ),
        ):
            mal_items = await animethemes_client.search_anime_themes("Kaguya-sama")

        self.assertEqual(len(mal_items), 1)
        self.assertEqual(mal_items[0]["data_source"], "mal")
        self.assertEqual(mal_items[0]["themes"][0]["song_title"], "Love Dramatic")

    async def test_all_providers_fail_raises_error_and_router_surfaces_it(self) -> None:
        from custom.routers.themes_download import get_db

        async def fail_all(method: str, url: str, params=None, headers=None, json=None):
            if "api.animethemes.moe" in url:
                return httpx.Response(503, text="503", request=httpx.Request("GET", url))
            raise httpx.ConnectTimeout("timeout")

        with (
            mock.patch.object(animethemes_client.asyncio, "sleep", new=mock.AsyncMock()),
            mock.patch.object(
                animethemes_client,
                "make_client",
                side_effect=lambda *_a, **_kw: _FakeAsyncClient(fail_all),
            ),
        ):
            with self.assertRaises(animethemes_client.AnimeThemesError) as ctx:
                await animethemes_client.search_anime_themes("Kaguya-sama")
            self.assertEqual(ctx.exception.status_code, 503)
            self.assertIn("503", ctx.exception.detail)

        app = FastAPI()
        app.include_router(themes_router)
        app.dependency_overrides[get_db] = lambda: _FakeDB()
        client = TestClient(app)

        with (
            mock.patch(
                "custom.routers.themes_download.lookup_anime_themes",
                new=mock.AsyncMock(side_effect=animethemes_client.AnimeThemesError(503, "AnimeThemes.moe 服務暫時不可用（HTTP 503）")),
            ),
            mock.patch(
                "custom.routers.themes_download.resolve_title_candidates",
                new=mock.AsyncMock(return_value=[{"query": "Kaguya-sama", "label": "英文", "source": "anilist_en"}]),
            ),
        ):
            r_lookup = client.get("/custom/animethemes/lookup", params={"mal_id": 37999})
        self.assertEqual(r_lookup.status_code, 200)
        self.assertIsNone(r_lookup.json()["result"])
        self.assertIn("503", r_lookup.json()["error"])

        with mock.patch(
            "custom.routers.themes_download.search_anime_themes",
            new=mock.AsyncMock(side_effect=animethemes_client.AnimeThemesError(503, "AnimeThemes.moe 服務暫時不可用（HTTP 503）")),
        ):
            r_search = client.get("/custom/animethemes/search", params={"q": "Kaguya-sama"})
        self.assertEqual(r_search.status_code, 503)
        self.assertIn("503", r_search.json()["detail"])

    async def test_search_anime_themes_normalizes_multiple_entries_and_caches(self) -> None:
        calls = 0

        async def handler(method: str, url: str, params=None, headers=None, json=None):
            nonlocal calls
            calls += 1
            self.assertEqual(method, "GET")
            self.assertEqual(url, animethemes_client.API_BASE)
            self.assertEqual(params["q"], "monogatari")
            self.assertEqual(params["include"], animethemes_client.INCLUDE_PARAM)
            return _fake_response(200, SEARCH_MULTI_PAYLOAD)

        with mock.patch.object(
            animethemes_client,
            "make_client",
            side_effect=lambda *_a, **_kw: _FakeAsyncClient(handler),
        ):
            items = await animethemes_client.search_anime_themes("monogatari")
            items_cached = await animethemes_client.search_anime_themes("Monogatari")

        self.assertEqual(calls, 1)
        self.assertEqual(items, items_cached)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["anime_slug"], "bakemonogatari")
        self.assertEqual(items[0]["year"], 2009)
        self.assertEqual(items[0]["season"], "Summer")
        self.assertEqual(items[0]["match_method"], "search")
        self.assertEqual(len(items[0]["themes"]), 2)
        self.assertEqual(items[1]["anime_slug"], "nisemonogatari")
        self.assertEqual(items[1]["year"], 2012)
        self.assertEqual(items[1]["season"], "Winter")
        self.assertEqual(items[1]["themes"][0]["song_title"], "Platinum Disco")

    async def test_resolve_title_candidates_sources_dedup_and_cache(self) -> None:
        http_calls: list[str] = []

        async def handler(method: str, url: str, params=None, headers=None, json=None):
            http_calls.append(f"{method} {url}")
            if url == animethemes_client.ANILIST_GRAPHQL_URL:
                return _fake_response(
                    200,
                    {
                        "data": {
                            "Media": {
                                "title": {
                                    "english": "Bakemonogatari",
                                    "romaji": "Bakemonogatari",
                                    "native": "化物語",
                                }
                            }
                        }
                    },
                )
            if "/tv/46195" in url:
                self.assertEqual(params["language"], "en-US")
                return _fake_response(200, {"name": "Monogatari Series"})
            raise AssertionError(f"Unexpected call: {method} {url}")

        db = _FakeDB(meta_row=SimpleNamespace(tmdb_id=46195, media_type="tv"))
        bgm_detail = {
            "name": "化物語",
            "infobox": [
                {"key": "英文名", "value": "Ghostory"},
                {"key": "English", "value": [{"v": "bakemonogatari"}]},  # dup case-insensitive
                {
                    "key": "别名",
                    "value": [
                        {"v": "化物语"},
                        {"v": "ばけものがたり"},
                        {"v": "Bake Monogatari"},
                    ],
                },
            ],
        }

        with (
            mock.patch.object(
                animethemes_client,
                "resolve_external_ids",
                new=mock.AsyncMock(return_value={"anilist_id": 5081, "mal_id": 5081, "anidb_id": 6327}),
            ),
            mock.patch.object(
                animethemes_client,
                "make_client",
                side_effect=lambda *_a, **_kw: _FakeAsyncClient(handler),
            ),
            mock.patch.object(
                animethemes_client.tmdb_client,
                "get_tmdb_api_key",
                return_value="test-key",
            ),
            mock.patch.object(
                animethemes_client.bangumi_client,
                "get_subject_detail",
                new=mock.AsyncMock(return_value=bgm_detail),
            ) as mock_bgm,
        ):
            candidates = await animethemes_client.resolve_title_candidates(
                db=db,
                bgm_id=1671,
                fallback_title="化物語",
            )
            candidates_cached = await animethemes_client.resolve_title_candidates(
                db=db,
                bgm_id=1671,
                fallback_title="化物語",
            )

        self.assertEqual(candidates, candidates_cached)
        self.assertEqual(len(http_calls), 2)
        self.assertEqual(mock_bgm.await_count, 1)
        self.assertEqual(
            candidates,
            [
                {"query": "Bakemonogatari", "label": "英文", "source": "anilist_en"},
                {"query": "Monogatari Series", "label": "英文", "source": "tmdb_en"},
                {"query": "Ghostory", "label": "英文", "source": "bangumi_en"},
                {"query": "Bake Monogatari", "label": "英文", "source": "bangumi_en"},
                {"query": "化物語", "label": "原名", "source": "bangumi_native"},
            ],
        )

    async def test_resolve_title_candidates_emits_romaji_and_degrades_on_failure(self) -> None:
        async def failing_handler(method: str, url: str, params=None, headers=None, json=None):
            if url == animethemes_client.ANILIST_GRAPHQL_URL:
                return _fake_response(
                    200,
                    {
                        "data": {
                            "Media": {
                                "title": {
                                    "english": "Frieren: Beyond Journey's End",
                                    "romaji": "Sousou no Frieren",
                                }
                            }
                        }
                    },
                )
            raise httpx.ConnectError("offline")

        db = _FakeDB(meta_row=SimpleNamespace(tmdb_id=209867, media_type="tv"))
        with (
            mock.patch.object(
                animethemes_client,
                "resolve_external_ids",
                new=mock.AsyncMock(return_value={"anilist_id": None, "mal_id": 52991, "anidb_id": None}),
            ),
            mock.patch.object(
                animethemes_client,
                "make_client",
                side_effect=lambda *_a, **_kw: _FakeAsyncClient(failing_handler),
            ),
            mock.patch.object(
                animethemes_client.bangumi_client,
                "get_subject_detail",
                new=mock.AsyncMock(side_effect=httpx.ConnectError("bgm down")),
            ),
        ):
            candidates = await animethemes_client.resolve_title_candidates(
                db=db,
                bgm_id=400602,
                fallback_title="葬送的芙莉蓮",
            )

        self.assertEqual(
            candidates,
            [
                {"query": "Frieren: Beyond Journey's End", "label": "英文", "source": "anilist_en"},
                {"query": "Sousou no Frieren", "label": "羅馬音", "source": "anilist_romaji"},
                {"query": "葬送的芙莉蓮", "label": "原名", "source": "fallback"},
            ],
        )

    def test_router_exposes_lookup_and_search_only(self) -> None:
        app = FastAPI()
        app.include_router(themes_router)
        paths = app.openapi()["paths"]
        self.assertIn("/custom/animethemes/lookup", paths)
        self.assertIn("/custom/animethemes/search", paths)
        self.assertNotIn("/custom/animethemes/local", paths)
        self.assertNotIn("/custom/animethemes/download", paths)

    def test_router_lookup_returns_result_and_title_candidates(self) -> None:
        from custom.routers.themes_download import get_db

        app = FastAPI()
        app.include_router(themes_router)
        fake_db = _FakeDB()
        app.dependency_overrides[get_db] = lambda: fake_db
        client = TestClient(app)

        sample_result = {"anime_name": "Bakemonogatari", "anime_slug": "bakemonogatari", "themes": []}
        sample_candidates = [{"query": "Bakemonogatari", "label": "英文", "source": "anilist_en"}]

        with (
            mock.patch(
                "custom.routers.themes_download.lookup_anime_themes",
                new=mock.AsyncMock(return_value=sample_result),
            ) as mock_lookup,
            mock.patch(
                "custom.routers.themes_download.resolve_title_candidates",
                new=mock.AsyncMock(return_value=sample_candidates),
            ) as mock_candidates,
        ):
            resp = client.get("/custom/animethemes/lookup", params={"bgm_id": 1671, "title": "化物語"})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"result": sample_result, "title_candidates": sample_candidates, "error": None})
        mock_lookup.assert_awaited_once_with(bgm_id=1671, title="化物語", mal_id=None)
        mock_candidates.assert_awaited_once_with(db=fake_db, bgm_id=1671, fallback_title="化物語")

    def test_router_search_validates_query_and_returns_items(self) -> None:
        app = FastAPI()
        app.include_router(themes_router)
        client = TestClient(app)

        self.assertEqual(client.get("/custom/animethemes/search").status_code, 422)
        self.assertEqual(client.get("/custom/animethemes/search", params={"q": ""}).status_code, 422)
        self.assertEqual(client.get("/custom/animethemes/search", params={"q": "   "}).status_code, 400)

        with mock.patch(
            "custom.routers.themes_download.search_anime_themes",
            new=mock.AsyncMock(return_value=[{"anime_slug": "bakemonogatari"}]),
        ) as mock_search:
            resp = client.get("/custom/animethemes/search", params={"q": "  bakemonogatari  "})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"items": [{"anime_slug": "bakemonogatari"}]})
        mock_search.assert_awaited_once_with("bakemonogatari")


if __name__ == "__main__":
    unittest.main()
