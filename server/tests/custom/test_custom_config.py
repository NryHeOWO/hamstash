"""Unit tests for HamStash Fork custom config, router, and override precedence."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from pydantic import ValidationError

from custom.config import (
    DEFAULTS,
    get_custom_setting,
    load_custom_settings,
    save_custom_settings,
)
from custom.routers.custom_settings import (
    CustomSettingsPatch,
    get_settings,
    router as custom_settings_router,
    update_settings,
)
from fastapi import HTTPException
from services import changelog
import tmdb_client


class CustomConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg_path = Path(self._tmp.name) / "custom_settings.json"
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "CUSTOM_SETTINGS_PATH": str(self.cfg_path),
            },
            clear=False,
        )
        self._env_patch.start()
        os.environ.pop("HAMSTASH_CHANGELOG_URL", None)
        os.environ.pop("TMDB_API_KEY", None)

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_defaults_and_persistence(self) -> None:
        initial = load_custom_settings()
        self.assertEqual(initial, DEFAULTS)
        self.assertFalse(self.cfg_path.exists())

        updated = save_custom_settings({"danmaku_font_size": 42, "bilibili_cookie": "SESSDATA=abcdef123456"})
        self.assertTrue(self.cfg_path.exists())
        self.assertEqual(updated["danmaku_font_size"], 42)
        self.assertEqual(get_custom_setting("danmaku_font_size"), 42)
        self.assertEqual(get_custom_setting("missing_key", "fallback"), "fallback")

        # Subsequent patch merges without clobbering existing values.
        updated2 = save_custom_settings({"danmaku_opacity": 0.6})
        self.assertEqual(updated2["danmaku_font_size"], 42)
        self.assertEqual(updated2["danmaku_opacity"], 0.6)
        self.assertEqual(updated2["bilibili_cookie"], "SESSDATA=abcdef123456")

    def test_corrupt_json_falls_back_to_defaults(self) -> None:
        self.cfg_path.write_text("{not-valid-json", encoding="utf-8")
        self.assertEqual(load_custom_settings(), DEFAULTS)

    def test_router_masks_secrets_and_supports_clear(self) -> None:
        res = update_settings(
            CustomSettingsPatch(
                tmdb_api_key="my-secret-tmdb-key-9999",
                bilibili_cookie="SESSDATA=xyz12345",
                changelog_url="https://example.com/CHANGELOG.fork.md",
                danmaku_font_size=40,
            )
        )
        self.assertTrue(res["has_tmdb_api_key"])
        self.assertEqual(res["tmdb_api_key_preview"], "****9999")
        self.assertNotIn("my-secret-tmdb-key-9999", str(res))
        self.assertTrue(res["has_bilibili_cookie"])
        self.assertEqual(res["bilibili_cookie_preview"], "****2345")
        self.assertEqual(res["changelog_url"], "https://example.com/CHANGELOG.fork.md")

        # Empty secret string without clear_* keeps existing value intact.
        res2 = update_settings(CustomSettingsPatch(tmdb_api_key="   "))
        self.assertTrue(res2["has_tmdb_api_key"])
        self.assertEqual(get_custom_setting("tmdb_api_key"), "my-secret-tmdb-key-9999")

        # Explicit clear_* removes the secret.
        res3 = update_settings(CustomSettingsPatch(clear_tmdb_api_key=True, clear_bilibili_cookie=True))
        self.assertFalse(res3["has_tmdb_api_key"])
        self.assertEqual(res3["tmdb_api_key_preview"], "")
        self.assertFalse(res3["has_bilibili_cookie"])
        self.assertEqual(get_settings()["has_bilibili_cookie"], False)

    def test_router_validation_errors(self) -> None:
        with self.assertRaises(ValidationError):
            CustomSettingsPatch(danmaku_font_size=5)
        with self.assertRaises(ValidationError):
            CustomSettingsPatch(danmaku_opacity=1.5)
        with self.assertRaises(ValidationError):
            CustomSettingsPatch(danmaku_area=0.0)
        with self.assertRaises(ValidationError):
            CustomSettingsPatch(danmaku_speed_sec=1.0)
        with self.assertRaises(ValidationError):
            CustomSettingsPatch(danmaku_max_density=-1)
        with self.assertRaises(HTTPException) as ctx:
            update_settings(CustomSettingsPatch(changelog_url="ftp://invalid.example/file"))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_changelog_url_precedence(self) -> None:
        self.assertEqual(changelog._resolve_changelog_url(), changelog.CHANGELOG_URL)
        save_custom_settings({"changelog_url": "https://custom.example/CHANGELOG.fork.md"})
        self.assertEqual(changelog._resolve_changelog_url(), "https://custom.example/CHANGELOG.fork.md")
        with mock.patch.dict(os.environ, {"HAMSTASH_CHANGELOG_URL": "https://env.example/CHANGELOG.fork.md"}):
            self.assertEqual(changelog._resolve_changelog_url(), "https://env.example/CHANGELOG.fork.md")

    def test_tmdb_api_key_precedence(self) -> None:
        self.assertEqual(tmdb_client.get_tmdb_api_key(), tmdb_client.TMDB_API_KEY)
        save_custom_settings({"tmdb_api_key": "custom-key-123"})
        self.assertEqual(tmdb_client.get_tmdb_api_key(), "custom-key-123")
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": "env-key-456"}):
            self.assertEqual(tmdb_client.get_tmdb_api_key(), "env-key-456")

    def test_router_registers_on_fastapi_app(self) -> None:
        app = FastAPI()
        app.include_router(custom_settings_router)
        self.assertIn("/custom/settings", app.openapi()["paths"])

    def test_preferred_sub_lang_default_persistence_and_validation(self) -> None:
        self.assertEqual(get_settings()["preferred_sub_lang"], "cht")
        self.assertEqual(load_custom_settings()["preferred_sub_lang"], "cht")

        updated_chs = update_settings(CustomSettingsPatch(preferred_sub_lang="chs"))
        self.assertEqual(updated_chs["preferred_sub_lang"], "chs")
        self.assertEqual(get_custom_setting("preferred_sub_lang"), "chs")

        updated_def = update_settings(CustomSettingsPatch(preferred_sub_lang="default"))
        self.assertEqual(updated_def["preferred_sub_lang"], "default")
        self.assertEqual(get_settings()["preferred_sub_lang"], "default")

        with self.assertRaises(ValidationError):
            CustomSettingsPatch.model_validate({"preferred_sub_lang": "jpn"})


if __name__ == "__main__":
    unittest.main()
