import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import AnimeOriginCache
from services import anime_origin_cache


class AnimeOriginCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "origin_test.db"
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False, "timeout": 15},
        )
        AnimeOriginCache.__table__.create(bind=self.engine)
        self.Session = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

    def tearDown(self):
        self.engine.dispose()
        self._tmpdir.cleanup()

    async def test_concurrent_resolve_origin_batch_upserts_without_integrity_error(self):
        async def fake_fetch(ids):
            await asyncio.sleep(0.02)
            return {
                713219: {"meta_tags": ["日本", "TV"]},
                713220: {"meta_tags": ["中国", "WEB"]},
            }

        s1 = self.Session()
        s2 = self.Session()
        try:
            with patch.object(
                anime_origin_cache.bangumi_client,
                "get_subject_details_batch",
                side_effect=fake_fetch,
            ):
                r1, r2 = await asyncio.gather(
                    anime_origin_cache.resolve_origin_batch(s1, [713219, 713220]),
                    anime_origin_cache.resolve_origin_batch(s2, [713219, 713220]),
                )
            self.assertEqual(r1, {713219: True, 713220: False})
            self.assertEqual(r2, {713219: True, 713220: False})

            rows = s1.query(AnimeOriginCache).order_by(AnimeOriginCache.bgm_id).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0].bgm_id, 713219)
            self.assertTrue(rows[0].is_japanese)
            self.assertEqual(rows[1].bgm_id, 713220)
            self.assertFalse(rows[1].is_japanese)
        finally:
            s1.close()
            s2.close()

    async def test_none_detail_is_not_cached_and_existing_row_updates(self):
        db = self.Session()
        try:
            db.add(AnimeOriginCache(bgm_id=100, is_japanese=False, meta_tags=""))
            db.commit()
            db.close()

            db = self.Session()
            async def fake_fetch(ids):
                return {101: None, 102: {"meta_tags": ["日本"]}}

            with patch.object(
                anime_origin_cache.bangumi_client,
                "get_subject_details_batch",
                side_effect=fake_fetch,
            ):
                res = await anime_origin_cache.resolve_origin_batch(db, [100, 101, 102])
            self.assertEqual(res, {100: False, 101: False, 102: True})
            self.assertIsNone(db.query(AnimeOriginCache).filter_by(bgm_id=101).first())
            self.assertIsNotNone(db.query(AnimeOriginCache).filter_by(bgm_id=102).first())
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
