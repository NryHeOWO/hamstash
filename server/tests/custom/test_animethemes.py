"""Unit tests for read-only AnimeThemes client and router."""
from __future__ import annotations

import unittest
from unittest import mock

from fastapi import FastAPI

from custom.routers.themes_download import router as themes_router
from custom.services import animethemes_client

SAMPLE_PAYLOAD = {
    "anime": [
        {
            "id": 1,
            "name": "Bakemonogatari",
            "slug": "bakemonogatari",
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


class AnimeThemesClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        animethemes_client.clear_cache()

    def test_normalize_anime_response_returns_song_metadata_only(self) -> None:
        normalized = animethemes_client.normalize_anime_response(SAMPLE_PAYLOAD, "MyAnimeList")
        self.assertIsNotNone(normalized)
        assert normalized is not None
        self.assertEqual(normalized["anime_name"], "Bakemonogatari")
        self.assertEqual(normalized["anime_slug"], "bakemonogatari")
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
                return animethemes_client.normalize_anime_response(SAMPLE_PAYLOAD, match_method)
            return None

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

    def test_router_exposes_only_lookup_endpoint(self) -> None:
        app = FastAPI()
        app.include_router(themes_router)
        paths = app.openapi()["paths"]
        self.assertIn("/custom/animethemes/lookup", paths)
        self.assertNotIn("/custom/animethemes/local", paths)
        self.assertNotIn("/custom/animethemes/download", paths)


if __name__ == "__main__":
    unittest.main()
