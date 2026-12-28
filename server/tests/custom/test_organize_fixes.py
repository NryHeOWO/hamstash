import asyncio
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, patch

import qbittorrent_client
from routers import download_tasks
from services import organize
from services.staging import ORGANIZE_TAG, UNKNOWN_TAG


class OrganizeFixesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        organize._last_logged_unknown_hashes = frozenset()
        organize._organize_wake_event = None

    def test_get_default_category_env_and_fallback(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QBIT_CATEGORY", None)
            self.assertEqual(qbittorrent_client.get_default_category(), "anime-hub")
        with patch.dict(os.environ, {"QBIT_CATEGORY": "  anime-hub-dev  "}, clear=False):
            self.assertEqual(qbittorrent_client.get_default_category(), "anime-hub-dev")
        with patch.dict(os.environ, {"QBIT_CATEGORY": "   "}, clear=False):
            self.assertEqual(qbittorrent_client.get_default_category(), "anime-hub")

    def test_map_status_distinguishes_unknown_tag(self):
        self.assertEqual(
            download_tasks._map_status({"tags": ORGANIZE_TAG, "state": "stalledUP"}),
            "已整理",
        )
        self.assertEqual(
            download_tasks._map_status({"tags": UNKNOWN_TAG, "state": "stalledUP"}),
            "未识别",
        )
        self.assertEqual(
            download_tasks._map_status({"tags": f"{ORGANIZE_TAG}, {UNKNOWN_TAG}", "state": "stalledUP"}),
            "已整理",
        )
        self.assertEqual(
            download_tasks._map_status({"tags": "", "state": "stalledUP"}),
            "已完成",
        )

    async def test_trigger_organize_now_wakes_loop_immediately(self):
        calls = []
        second_call_event = asyncio.Event()

        async def fake_organize(triggered: bool = False):
            calls.append(triggered)
            if len(calls) >= 2:
                second_call_event.set()

        with patch.object(organize, "_organize_completed_torrents", side_effect=fake_organize), \
             patch.object(organize, "get_setting", return_value="300"), \
             patch.object(organize, "SessionLocal"):
            task = asyncio.create_task(organize.organize_loop())
            try:
                for _ in range(20):
                    if calls and organize._organize_wake_event is not None:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(calls, [False])
                organize.trigger_organize_now()
                await asyncio.wait_for(second_call_event.wait(), timeout=0.5)
                self.assertEqual(calls[:2], [False, True])
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

    async def test_unknown_skipped_logged_once_per_hash_set_and_completion_logged(self):
        unknown_torrent = {"hash": "abc123", "tags": UNKNOWN_TAG, "state": "stalledUP"}
        buf1 = io.StringIO()
        buf2 = io.StringIO()

        with patch.dict(os.environ, {"QBIT_CATEGORY": "anime-hub-dev"}), \
             patch.object(qbittorrent_client, "test_connection", new=AsyncMock(return_value=True)), \
             patch.object(qbittorrent_client, "get_completed_torrents", new=AsyncMock(return_value=[unknown_torrent])) as mock_get, \
             patch.object(organize, "SessionLocal"):
            with redirect_stdout(buf1):
                await organize._organize_completed_torrents(triggered=True)
            with redirect_stdout(buf2):
                await organize._organize_completed_torrents(triggered=False)

        mock_get.assert_awaited_with("anime-hub-dev", ORGANIZE_TAG)
        self.assertIn("hub-unknown", buf1.getvalue())
        self.assertIn("abc123", buf1.getvalue())
        self.assertIn("QBIT_CATEGORY", buf1.getvalue())
        self.assertEqual(buf2.getvalue(), "")

        ready_torrent = {
            "hash": "def456",
            "tags": "",
            "state": "stalledUP",
            "save_path": r"C:\tmp\staging\Anime",
        }
        fake_folder = type("Folder", (), {
            "auto_rename": False,
            "staging_folder": r"C:\tmp\staging\Anime",
            "anime_title": "TestAnime",
            "main_bgm_id": 1,
            "season_bgm_id": 1,
        })()
        ctx = {
            "folder": fake_folder,
            "library_root": r"C:\tmp\library",
            "target_root": r"C:\tmp\library\TestAnime [bgm-1]",
            "already_at_target": True,
        }
        buf3 = io.StringIO()
        with patch.object(organize, "_resolve_organize_context", new=AsyncMock(return_value=ctx)), \
             patch.object(organize, "_move_to_library", new=AsyncMock(return_value=True)), \
             patch.object(qbittorrent_client, "get_torrent_files", new=AsyncMock(return_value=[])), \
             patch.object(organize, "_refresh_episode_count", return_value=True), \
             patch.object(organize, "_finish_torrent", new=AsyncMock()):
            with redirect_stdout(buf3):
                await organize._organize_single_torrent(object(), ready_torrent)
        self.assertIn("整理完成", buf3.getvalue())
        self.assertIn("def456", buf3.getvalue())


if __name__ == "__main__":
    unittest.main()
