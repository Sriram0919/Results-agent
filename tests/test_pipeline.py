import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from earnings_radar.classifier import attachment_kind, is_financial_result
from earnings_radar.parsers import parse_announcements_json, parse_watchlist_json
from earnings_radar.store import Store


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "test.db")
        self.store.initialise()

    def tearDown(self):
        self.temp.cleanup()

    def test_classification(self):
        self.assertTrue(is_financial_result("Unaudited Financial Results Q1"))
        self.assertFalse(is_financial_result("Newspaper Publication of Financial Results"))
        self.assertEqual(attachment_kind("results XBRL", "file.xml"), "xbrl")
        self.assertFalse(is_financial_result("Outcome of Board Meeting"))

    def test_ingest_filter_and_deduplicate(self):
        payload = json.dumps([
            {
                "symbol": "ABC",
                "company_name": "ABC Ltd",
                "subject": "Financial Results for quarter ended 30-Jun-2026",
                "broadcast_date": "2026-08-13T16:17:05+05:30",
                "period_ended": "2026-06-30",
                "seq_id": "1",
                "attachments": [{"name": "results.pdf", "url": "https://x/results.pdf"}],
            },
            {
                "symbol": "ABC",
                "company_name": "ABC Ltd",
                "subject": "Newspaper Publication",
                "broadcast_date": "2026-08-13T16:20:00+05:30",
                "seq_id": "2",
            },
        ])
        rows = parse_announcements_json(payload, "nse")
        self.assertEqual(self.store.add_announcements(rows), (1, 0))
        self.assertEqual(self.store.add_announcements(rows), (0, 1))
        filings = self.store.list_filings(date(2026, 8, 13))
        self.assertEqual(len(filings), 1)
        self.assertEqual(filings[0]["symbol"], "ABC")
        self.assertEqual(filings[0]["attachments"][0]["kind"], "pdf")

    def test_watchlist_only_accepts_results(self):
        payload = json.dumps([
            {"symbol": "ABC", "company": "ABC Ltd", "meeting_date": "13-Aug-2026", "purpose": "Financial Results"},
            {"symbol": "XYZ", "company": "XYZ Ltd", "meeting_date": "13-Aug-2026", "purpose": "Dividend"},
        ])
        events = parse_watchlist_json(payload, "bse")
        self.assertEqual(self.store.add_watchlist(events), 1)


if __name__ == "__main__":
    unittest.main()
