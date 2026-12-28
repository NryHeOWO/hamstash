"""Unit tests for the read-only Home Statistics Dashboard service and router."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import models
from custom.routers.dashboard import router as dashboard_router
from custom.services.dashboard_stats import get_dashboard_summary
from database import Base
from schemas import SettingsUpdate


class DashboardStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_dashboard.db"
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()
        self._tmp.cleanup()

    def _row_counts(self) -> dict[str, int]:
        tables = [
            models.AnimeCatalog,
            models.LocalMedia,
            models.PlaybackRecord,
            models.AnimeMetaCache,
            models.StandaloneMedia,
            models.SubscriptionRule,
            models.DownloadTask,
            models.RssMatchedItem,
        ]
        return {tbl.__tablename__: self.db.query(tbl).count() for tbl in tables}

    def test_empty_db_returns_zeroed_summary(self) -> None:
        today = date(2026, 5, 10)
        summary = get_dashboard_summary(self.db, today=today)

        self.assertEqual(
            summary["overview"],
            {
                "total_anime": 0,
                "bound_anime": 0,
                "unbound_anime": 0,
                "standalone_movies": 0,
                "total_episodes": 0,
                "watched_episodes": 0,
                "unwatched_episodes": 0,
                "completion_rate": 0.0,
                "total_size_bytes": 0,
                "active_subscriptions": 0,
                "completed_season_subscriptions": 0,
                "rss_error_subscriptions": 0,
                "total_download_tasks": 0,
                "meta_resolved_count": 0,
                "meta_coverage_rate": 0.0,
            },
        )
        self.assertEqual(
            summary["watch_status_distribution"],
            {"unwatched": 0, "watching": 0, "completed": 0, "unknown": 0},
        )
        trend = summary["daily_watch_trend"]
        self.assertEqual(len(trend), 30)
        self.assertEqual(trend[0], {"date": "2026-04-11", "count": 0})
        self.assertEqual(trend[-1], {"date": "2026-05-10", "count": 0})
        self.assertEqual(summary["watched_last_7_days"], 0)
        self.assertEqual(summary["watched_last_30_days"], 0)
        self.assertEqual(summary["current_streak_days"], 0)
        self.assertEqual(summary["recent_watched"], [])
        self.assertEqual(summary["continue_watching"], [])
        self.assertEqual(summary["top_genres"], [])
        self.assertEqual(summary["top_studios"], [])
        self.assertEqual(summary["content_ratings"], [])
        self.assertEqual(summary["recent_rss_matches"], {"added": 0, "failed": 0, "skipped": 0})

    def test_populated_db_aggregation_and_read_only(self) -> None:
        today = date.today()
        now_local = datetime.combine(today, datetime.min.time()).replace(hour=12)
        now_utc = datetime.now(timezone.utc)

        # Catalog entries (including cover override target)
        self.db.add_all(
            [
                models.AnimeCatalog(bgm_id=101, title="Frieren", cover_url="https://img/101.jpg"),
                models.AnimeCatalog(bgm_id=102, title="Frieren S2", cover_url="https://img/102.jpg"),
                models.AnimeCatalog(bgm_id=201, title="Dungeon Meshi", cover_url="https://img/201.jpg"),
                models.AnimeCatalog(bgm_id=301, title="Bocchi", cover_url="https://img/301.jpg"),
            ]
        )

        # Library entries covering all 4 watch statuses + unbound + cover_bgm_id override
        self.db.add_all(
            [
                models.LocalMedia(
                    folder_name="frieren",
                    bgm_id=101,
                    cover_bgm_id=102,
                    episode_file_count=12,
                    watched_episode_count=6,
                    folder_size_bytes=1000,
                    latest_activity_at=now_local - timedelta(days=5),
                ),
                models.LocalMedia(
                    folder_name="meshi",
                    bgm_id=201,
                    episode_file_count=10,
                    watched_episode_count=10,
                    folder_size_bytes=2000,
                ),
                models.LocalMedia(
                    folder_name="bocchi",
                    bgm_id=301,
                    episode_file_count=12,
                    watched_episode_count=0,
                    folder_size_bytes=500,
                ),
                models.LocalMedia(
                    folder_name="unknown_folder",
                    bgm_id=None,
                    episode_file_count=None,
                    watched_episode_count=None,
                    folder_size_bytes=300,
                ),
                models.LocalMedia(
                    folder_name="extra_wip",
                    bgm_id=None,
                    episode_file_count=8,
                    watched_episode_count=2,
                    folder_size_bytes=400,
                    latest_activity_at=now_local - timedelta(days=1),
                ),
            ]
        )

        # Metadata cache (note Chinese comma + duplicate genre within one row)
        self.db.add_all(
            [
                models.AnimeMetaCache(
                    bgm_id=101,
                    status="resolved",
                    genres="Fantasy, Adventure，Fantasy",
                    studios="Madhouse",
                    content_rating="TV-14",
                ),
                models.AnimeMetaCache(
                    bgm_id=201,
                    status="resolved",
                    genres="Fantasy, Comedy",
                    studios="Trigger",
                    content_rating="TV-14",
                ),
                models.AnimeMetaCache(
                    bgm_id=301,
                    status="unresolved_retry",
                    genres="Comedy, Music",
                    studios="CloverWorks",
                    content_rating="TV-PG",
                ),
            ]
        )

        # Standalone media: 2 rows for same bgm_id should count as 1 card, plus 1 separate movie
        self.db.add_all(
            [
                models.StandaloneMedia(
                    library_folder="frieren", rel_path="frieren/OVA/01.mkv", filename="01.mkv", bgm_id=901
                ),
                models.StandaloneMedia(
                    library_folder="frieren", rel_path="frieren/OVA/02.mkv", filename="02.mkv", bgm_id=901
                ),
                models.StandaloneMedia(
                    library_folder="bocchi", rel_path="bocchi/Movie/m.mkv", filename="m.mkv", bgm_id=902
                ),
            ]
        )

        # Subscriptions
        sub1 = models.SubscriptionRule(
            anime_title="Frieren",
            keyword="Frieren",
            enabled=True,
            season_complete=False,
            last_error="timeout",
        )
        sub2 = models.SubscriptionRule(
            anime_title="Bocchi",
            keyword="Bocchi",
            enabled=False,
            season_complete=True,
            last_error="   ",
        )
        sub3 = models.SubscriptionRule(
            anime_title="Meshi",
            keyword="Meshi",
            enabled=True,
            season_complete=True,
            last_error=None,
        )
        self.db.add_all([sub1, sub2, sub3])
        self.db.flush()

        # Download tasks
        self.db.add_all(
            [
                models.DownloadTask(anime_title="Frieren", original_title="ep1", magnet="magnet:?1"),
                models.DownloadTask(anime_title="Meshi", original_title="ep2", magnet="magnet:?2"),
            ]
        )

        # Playback records: 3-day streak ending today, plus stale record that MUST be excluded
        self.db.add_all(
            [
                models.PlaybackRecord(
                    folder_name="frieren", filename="S01E06.mkv", watched_at=now_local, is_stale=False
                ),
                models.PlaybackRecord(
                    folder_name="frieren",
                    filename="S01E05.mkv",
                    watched_at=now_local - timedelta(days=1),
                    is_stale=False,
                ),
                models.PlaybackRecord(
                    folder_name="meshi",
                    filename="S01E10.mkv",
                    watched_at=now_local - timedelta(days=2),
                    is_stale=False,
                ),
                # Outside 7-day window, inside 30-day window
                models.PlaybackRecord(
                    folder_name="meshi",
                    filename="S01E09.mkv",
                    watched_at=now_local - timedelta(days=10),
                    is_stale=False,
                ),
                # Stale record with newest timestamp — must NOT appear or affect streak/order
                models.PlaybackRecord(
                    folder_name="extra_wip",
                    filename="stale.mkv",
                    watched_at=now_local + timedelta(hours=2),
                    is_stale=True,
                ),
            ]
        )

        # RSS matched items: 3 recent (mix aware/naive) + 1 expired (>7 days)
        self.db.add_all(
            [
                models.RssMatchedItem(
                    subscription_id=sub1.id,
                    guid="g1",
                    title="t1",
                    download_status="added",
                    matched_at=now_utc - timedelta(days=1),
                ),
                models.RssMatchedItem(
                    subscription_id=sub1.id,
                    guid="g2",
                    title="t2",
                    download_status="failed",
                    matched_at=now_utc.replace(tzinfo=None) - timedelta(days=2),
                ),
                models.RssMatchedItem(
                    subscription_id=sub1.id,
                    guid="g3",
                    title="t3",
                    download_status="skipped",
                    matched_at=now_utc - timedelta(days=6),
                ),
                models.RssMatchedItem(
                    subscription_id=sub1.id,
                    guid="g4",
                    title="old",
                    download_status="added",
                    matched_at=now_utc - timedelta(days=10),
                ),
            ]
        )
        self.db.commit()

        before_counts = self._row_counts()
        executed_sql: list[str] = []

        def _record_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
            executed_sql.append(statement.lstrip().upper())

        event.listen(self.engine, "before_cursor_execute", _record_sql)
        try:
            summary = get_dashboard_summary(self.db, today=today)
        finally:
            event.remove(self.engine, "before_cursor_execute", _record_sql)

        # Verify strictly read-only
        self.assertEqual(self._row_counts(), before_counts)
        for stmt in executed_sql:
            self.assertTrue(stmt.startswith("SELECT"), f"Non-SELECT query executed: {stmt}")

        overview = summary["overview"]
        self.assertEqual(overview["total_anime"], 5)
        self.assertEqual(overview["bound_anime"], 3)
        self.assertEqual(overview["unbound_anime"], 2)
        self.assertEqual(overview["standalone_movies"], 2)
        self.assertEqual(overview["total_episodes"], 42)
        self.assertEqual(overview["watched_episodes"], 18)
        self.assertEqual(overview["unwatched_episodes"], 24)
        self.assertEqual(overview["completion_rate"], 42.9)
        self.assertEqual(overview["total_size_bytes"], 4200)
        self.assertEqual(overview["active_subscriptions"], 2)
        self.assertEqual(overview["completed_season_subscriptions"], 2)
        self.assertEqual(overview["rss_error_subscriptions"], 1)
        self.assertEqual(overview["total_download_tasks"], 2)
        self.assertEqual(overview["meta_resolved_count"], 2)
        self.assertEqual(overview["meta_coverage_rate"], 66.7)

        self.assertEqual(
            summary["watch_status_distribution"],
            {"unwatched": 1, "watching": 2, "completed": 1, "unknown": 1},
        )
        self.assertEqual(summary["watched_last_7_days"], 3)
        self.assertEqual(summary["watched_last_30_days"], 4)
        self.assertEqual(summary["current_streak_days"], 3)

        # Recent watched excludes stale record and uses cover_bgm_id override for Frieren
        recent = summary["recent_watched"]
        self.assertEqual(len(recent), 4)
        self.assertEqual(recent[0]["filename"], "S01E06.mkv")
        self.assertEqual(recent[0]["display_title"], "Frieren")
        self.assertEqual(recent[0]["cover_url"], "https://img/102.jpg")
        self.assertNotIn("stale.mkv", [item["filename"] for item in recent])

        # Continue watching orders Frieren (non-stale playback) ahead of extra_wip (activity only)
        cw = summary["continue_watching"]
        self.assertEqual([item["folder_name"] for item in cw], ["frieren", "extra_wip"])
        self.assertEqual(cw[0]["progress_percent"], 50.0)
        self.assertEqual(cw[1]["progress_percent"], 25.0)

        # Metadata breakdowns
        self.assertEqual(summary["top_genres"][0], {"name": "Comedy", "count": 2})
        self.assertEqual(summary["top_genres"][1], {"name": "Fantasy", "count": 2})
        self.assertEqual(summary["content_ratings"][0], {"name": "TV-14", "count": 2})
        self.assertEqual(len(summary["top_studios"]), 3)

        self.assertEqual(summary["recent_rss_matches"], {"added": 1, "failed": 1, "skipped": 1})

    def test_streak_grace_day_and_long_streak(self) -> None:
        today = date(2026, 6, 15)
        for days_ago in range(1, 36):
            dt = datetime.combine(today - timedelta(days=days_ago), datetime.min.time()).replace(hour=20)
            self.db.add(models.PlaybackRecord(folder_name="f", filename=f"E{days_ago}.mkv", watched_at=dt))
        self.db.commit()

        summary = get_dashboard_summary(self.db, today=today)
        self.assertEqual(summary["current_streak_days"], 35)

    def test_router_and_settings_schema_allow_dashboard(self) -> None:
        app = FastAPI()
        app.include_router(dashboard_router)
        self.assertIn("/custom/dashboard/summary", app.openapi()["paths"])

        settings = SettingsUpdate(
            download_root="D:/Downloads",
            library_root="D:/AnimeLibrary",
            potplayer_path="C:/PotPlayer/PotPlayerMini64.exe",
            default_home_view="dashboard",
        )
        self.assertEqual(settings.default_home_view, "dashboard")


if __name__ == "__main__":
    unittest.main()
