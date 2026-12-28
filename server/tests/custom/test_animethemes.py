"""Unit and integration tests for AnimeThemes client, downloader, router, and library hooks."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models
from custom.routers.themes_download import router as themes_router
from custom.services import animethemes_client, animethemes_downloader
from routers import library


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
                            "videos": [
                                {
                                    "basename": "Bakemonogatari-ED1.webm",
                                    "filename": "Bakemonogatari-ED1",
                                    "resolution": 1080,
                                    "nc": True,
                                    "subbed": False,
                                    "source": "BD",
                                    "overlap": "None",
                                    "size": 12345678,
                                    "link": "https://v.animethemes.moe/Bakemonogatari-ED1.webm",
                                    "audio": {
                                        "link": "https://a.animethemes.moe/Bakemonogatari-ED1.ogg",
                                    },
                                }
                            ],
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
                            "videos": [
                                {
                                    "basename": "Bakemonogatari-OP1.webm",
                                    "filename": "Bakemonogatari-OP1",
                                    "resolution": 720,
                                    "nc": True,
                                    "subbed": True,
                                    "source": "BD",
                                    "overlap": "None",
                                    "size": 9876543,
                                    "link": "https://v.animethemes.moe/Bakemonogatari-OP1.webm",
                                    "audio": {
                                        "link": "https://a.animethemes.moe/Bakemonogatari-OP1.ogg",
                                    },
                                }
                            ],
                        }
                    ],
                },
            ],
        }
    ]
}


class _FakeStreamResponse:
    def __init__(
        self,
        status_code: int,
        chunks: list[bytes],
        headers: dict[str, str] | None = None,
        stream_error: Exception | None = None,
    ):
        self.status_code = status_code
        self._chunks = chunks
        self.headers = headers or {}
        self._stream_error = stream_error

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            req = httpx.Request("GET", "https://v.animethemes.moe/test.webm")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=req, response=resp)

    async def aiter_bytes(self, chunk_size: int = 65536):
        for chunk in self._chunks:
            yield chunk
        if self._stream_error is not None:
            raise self._stream_error


class _FakeAsyncClient:
    def __init__(self, handler):
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def stream(self, method: str, url: str):
        return self._handler(method, url)


class AnimeThemesClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        animethemes_client.clear_cache()

    def test_normalize_anime_response_sorts_op_before_ed(self) -> None:
        normalized = animethemes_client.normalize_anime_response(SAMPLE_PAYLOAD, "MyAnimeList")
        self.assertIsNotNone(normalized)
        assert normalized is not None
        self.assertEqual(normalized["anime_name"], "Bakemonogatari")
        self.assertEqual(normalized["anime_slug"], "bakemonogatari")
        self.assertEqual(normalized["match_method"], "MyAnimeList")
        self.assertEqual([t["type"] for t in normalized["themes"]], ["OP", "ED"])
        op_video = normalized["themes"][0]["entries"][0]["videos"][0]
        self.assertEqual(op_video["link"], "https://v.animethemes.moe/Bakemonogatari-OP1.webm")
        self.assertEqual(op_video["audio_link"], "https://a.animethemes.moe/Bakemonogatari-OP1.ogg")
        self.assertEqual(op_video["resolution"], 720)
        self.assertTrue(op_video["nc"])
        self.assertTrue(op_video["subbed"])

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

    def test_router_registers_on_fastapi_app(self) -> None:
        app = FastAPI()
        app.include_router(themes_router)
        paths = app.openapi()["paths"]
        self.assertIn("/custom/animethemes/lookup", paths)
        self.assertIn("/custom/animethemes/local", paths)
        self.assertIn("/custom/animethemes/download", paths)


class AnimeThemesDownloaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "library"
        self.folder = "TestAnime"
        (self.root / self.folder).mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_filename_sanitization_illegal_chars_trailing_dot_and_long_title(self) -> None:
        name = animethemes_downloader.build_theme_filename(
            slug="Bakemonogatari-OP1",
            song_title='a<b>c:d"e/f\\g|h?i*j...\x01  ',
            tags=["NC", "BD", "1080p"],
            kind="video",
        )
        self.assertEqual(name, "OP1 - a b c d e f g h i j [NC BD 1080p].webm")

        audio_name = animethemes_downloader.build_theme_filename(
            slug="Bakemonogatari-ED1",
            song_title="Ending Song...",
            tags=["NC", "BD"],
            kind="audio",
        )
        self.assertEqual(audio_name, "ED1 - Ending Song [NC BD].ogg")

        long_name = animethemes_downloader.build_theme_filename(
            slug="Show-OP1",
            song_title="🎵" * 200,
            tags=["NC", "BD", "1080p"],
            kind="video",
        )
        utf16_units = len(long_name.encode("utf-16-le")) // 2
        self.assertLessEqual(utf16_units, 255)
        self.assertTrue(long_name.endswith(" [NC BD 1080p].webm"))

        reserved = animethemes_downloader.build_theme_filename(slug="CON", song_title="", kind="video")
        self.assertEqual(reserved, "_CON.webm")

    def test_ssrf_host_allowlist_rejection(self) -> None:
        self.assertEqual(
            animethemes_downloader.validate_media_url("https://v.animethemes.moe/Test-OP1.webm"),
            "https://v.animethemes.moe/Test-OP1.webm",
        )
        self.assertEqual(
            animethemes_downloader.validate_media_url("https://a.animethemes.moe/Test-OP1.ogg"),
            "https://a.animethemes.moe/Test-OP1.ogg",
        )
        for bad_url in (
            "http://v.animethemes.moe/Test-OP1.webm",
            "https://evil.example.com/Test-OP1.webm",
            "https://127.0.0.1:8080/secret",
            "https://v.animethemes.moe.evil.com/x.webm",
            "https://user:pass@v.animethemes.moe/x.webm",
            "file:///etc/passwd",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(ValueError):
                    animethemes_downloader.validate_media_url(bad_url)

    def test_path_traversal_rejection(self) -> None:
        for bad_folder in ("..", "../outside", "a/b", "a\\b", "C:\\Windows", "C:rel", ""):
            with self.subTest(folder=bad_folder):
                with self.assertRaises(ValueError):
                    animethemes_downloader.resolve_themes_dir(self.root, bad_folder)

        for bad_file in ("..", "../secret.mkv", "sub/file.webm", "a\\b.webm", "C:\\x.webm", ""):
            with self.subTest(filename=bad_file):
                with self.assertRaises(ValueError):
                    animethemes_downloader.delete_local_theme(self.root, self.folder, bad_file)

    async def test_atomic_download_list_and_delete(self) -> None:
        def handler(method: str, url: str):
            self.assertEqual(method, "GET")
            return _FakeStreamResponse(200, [b"webm-", b"data"], {"content-length": "9"})

        with mock.patch.object(
            animethemes_downloader,
            "make_client",
            side_effect=lambda *a, **kw: _FakeAsyncClient(handler),
        ):
            info = await animethemes_downloader.download_theme(
                library_root=self.root,
                folder_name=self.folder,
                slug="Test-OP1",
                song_title="Open Sky",
                url="https://v.animethemes.moe/Test-OP1.webm",
                tags=["NC", "BD", "1080p"],
                kind="video",
            )

        self.assertEqual(info["filename"], "OP1 - Open Sky [NC BD 1080p].webm")
        self.assertEqual(info["size_bytes"], 9)
        self.assertEqual(info["kind"], "video")

        # Leftover .part files must be hidden from list_local_themes.
        themes_dir = self.root / self.folder / "Themes"
        (themes_dir / "incomplete.webm.part").write_bytes(b"partial")

        items = animethemes_downloader.list_local_themes(self.root, self.folder)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["filename"], "OP1 - Open Sky [NC BD 1080p].webm")
        self.assertEqual(items[0]["rel_path"], "TestAnime/Themes/OP1 - Open Sky [NC BD 1080p].webm")

        deleted = animethemes_downloader.delete_local_theme(
            self.root, self.folder, "OP1 - Open Sky [NC BD 1080p].webm"
        )
        self.assertEqual(deleted["deleted"], "OP1 - Open Sky [NC BD 1080p].webm")
        self.assertEqual(animethemes_downloader.list_local_themes(self.root, self.folder), [])

    async def test_failed_download_cleans_up_part_file(self) -> None:
        resp = _FakeStreamResponse(
            200,
            [b"start"],
            stream_error=httpx.ReadError("connection reset"),
        )

        with mock.patch.object(
            animethemes_downloader,
            "make_client",
            side_effect=lambda *a, **kw: _FakeAsyncClient(lambda m, u: resp),
        ):
            with self.assertRaises(httpx.ReadError):
                await animethemes_downloader.download_theme(
                    library_root=self.root,
                    folder_name=self.folder,
                    slug="Test-OP1",
                    song_title="Broken",
                    url="https://v.animethemes.moe/Test-OP1.webm",
                    kind="video",
                )

        themes_dir = self.root / self.folder / "Themes"
        self.assertEqual(list(themes_dir.iterdir()), [])

    async def test_redirect_to_disallowed_host_rejected(self) -> None:
        def handler(method: str, url: str):
            return _FakeStreamResponse(302, [], {"location": "https://evil.example.com/pwn.webm"})

        with mock.patch.object(
            animethemes_downloader,
            "make_client",
            side_effect=lambda *a, **kw: _FakeAsyncClient(handler),
        ):
            with self.assertRaises(ValueError):
                await animethemes_downloader.download_theme(
                    library_root=self.root,
                    folder_name=self.folder,
                    slug="Test-OP1",
                    song_title="Redirect",
                    url="https://v.animethemes.moe/Test-OP1.webm",
                    kind="video",
                )


class LibraryThemesIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "library"
        self.folder = "SampleAnime"
        self.season = self.root / self.folder / "Season 01"
        self.themes = self.root / self.folder / "Themes"
        self.season.mkdir(parents=True)
        self.themes.mkdir(parents=True)
        (self.season / "Sample - S01E01.mkv").write_bytes(b"ep")
        (self.themes / "OP1 - Opening [NC BD 1080p].webm").write_bytes(b"op")

        self.engine = create_engine(
            "sqlite:///" + str(Path(self._tmp.name) / "test.db"),
            connect_args={"check_same_thread": False},
        )
        models.Base.metadata.create_all(self.engine)
        Session = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = Session()
        self.db.add(models.AppSetting(key="library_root", value=str(self.root)))
        self.db.add(
            models.LocalMedia(
                folder_name=self.folder,
                episode_file_count=1,
                watched_episode_count=0,
            )
        )
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()
        self._tmp.cleanup()

    def test_scan_local_folder_structure_skips_themes_dir(self) -> None:
        structure = library.scan_local_folder_structure(self.root / self.folder, self.root)
        self.assertEqual(list(structure.keys()), ["Season 01"])
        self.assertEqual([ep["filename"] for ep in structure["Season 01"]], ["Sample - S01E01.mkv"])

    def test_mark_as_watched_ignores_themes_path(self) -> None:
        for rel_path in (
            f"{self.folder}/Themes/OP1 - Opening [NC BD 1080p].webm",
            f"{self.folder}\\themes\\OP1 - Opening [NC BD 1080p].webm",
        ):
            res = library.mark_as_watched(
                library.WatchedRequest(
                    folder_name=self.folder,
                    filename="OP1 - Opening [NC BD 1080p].webm",
                    rel_path=rel_path,
                ),
                self.db,
            )
            self.assertEqual(res, {"status": "ignored", "message": "Themes excluded"})
        self.assertEqual(self.db.query(models.PlaybackRecord).count(), 0)
        media = self.db.query(models.LocalMedia).filter_by(folder_name=self.folder).one()
        self.assertEqual(media.watched_episode_count, 0)


if __name__ == "__main__":
    unittest.main()
