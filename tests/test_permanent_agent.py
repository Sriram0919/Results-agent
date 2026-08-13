import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from earnings_radar.cache import DocumentCache
from earnings_radar.config import Settings
from earnings_radar.agent import CycleResult, EarningsAgent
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

    def test_telegram_master_switch_disables_credentials(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "EARNINGS_RADAR_HOME": folder,
            "TELEGRAM_BOT_TOKEN": "still-present",
            "TELEGRAM_CHAT_ID": "123",
            "TELEGRAM_ENABLED": "false",
        }, clear=False):
            agent = EarningsAgent(Settings.from_environment())
            self.assertFalse(agent.telegram_enabled)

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
            self.assertIn("telegram_deliveries", names)

    def test_health_alert_is_sent_once_then_recovery(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "EARNINGS_RADAR_HOME": folder,
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "123",
            "HEALTH_ALERT_AFTER_FAILURES": "2",
        }, clear=False):
            agent = EarningsAgent(Settings.from_environment())
            with patch.object(agent, "_notify", return_value=True) as notify:
                agent.report_cycle_health(CycleResult(0, 0, 0, 0, 1))
                self.assertEqual(notify.call_count, 0)
                agent.report_cycle_health(CycleResult(0, 0, 0, 0, 1))
                agent.report_cycle_health(CycleResult(0, 0, 0, 0, 1))
                self.assertEqual(notify.call_count, 1)
                self.assertIn("attention required", notify.call_args.args[0])
                agent.report_cycle_health(CycleResult(0, 0, 1, 0, 0))
                self.assertEqual(notify.call_count, 2)
                self.assertIn("recovered", notify.call_args.args[0])

    def test_backfill_url_preserves_feed_parameters(self):
        url = EarningsAgent.dated_feed_url(
            "https://www.nseindia.com/api/corporate-announcements?index=equities",
            date(2026, 8, 12), date(2026, 8, 13),
        )
        self.assertIn("index=equities", url)
        self.assertIn("from_date=12-08-2026", url)
        self.assertIn("to_date=13-08-2026", url)


if __name__ == "__main__":
    unittest.main()
