import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from earnings_radar.cache import DocumentCache
from earnings_radar.config import Settings
from earnings_radar.store import Store


class FakeClient:
    calls = 0

    def get_bytes(self, url):
        self.calls += 1
        return b"document bytes", "application/pdf"


class PermanentAgentTest(unittest.TestCase):
    def test_default_paths_are_outside_source_tree(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"EARNINGS_RADAR_HOME": folder}, clear=False):
            settings = Settings.from_environment()
            self.assertEqual(settings.database, Path(folder) / "earnings.db")
            self.assertTrue(settings.documents.exists())

    def test_document_cache_downloads_once(self):
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient()
            cache = DocumentCache(Path(folder), client)
            first = cache.fetch("https://example.test/result.pdf")
            second = cache.fetch("https://example.test/result.pdf")
            self.assertFalse(first.from_cache)
            self.assertTrue(second.from_cache)
            self.assertEqual(client.calls, 1)
            self.assertEqual(first.digest, second.digest)

    def test_old_database_gets_job_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "earnings.db")
            store.initialise()
            with store.connect() as db:
                names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("processing_jobs", names)


if __name__ == "__main__":
    unittest.main()
