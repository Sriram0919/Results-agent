import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from earnings_radar.alerts import format_alert
from earnings_radar.dashboard import answer_question
from earnings_radar.estimates import calculate_surprise, model_estimate
from earnings_radar.scoring import score_earnings
from earnings_radar.sectors import extract_financial_sector
from earnings_radar.store import Store


class DecisionEngineTest(unittest.TestCase):
    def test_bank_extraction(self):
        result = extract_financial_sector("Net interest income ₹ 4,500 Gross NPA 2.1% Net NPA 0.6% Net profit ₹ 1,200 NIM 3.5% CASA 42%", "bank")
        self.assertEqual(result.status, "provisional")
        self.assertEqual(next(m.current for m in result.metrics if m.name == "gross_npa"), Decimal("2.1"))

    def test_model_surprise_and_score(self):
        estimate = model_estimate("revenue", [Decimal(x) for x in (90, 95, 100, 105, 100, 105, 110, 115)])
        surprise = calculate_surprise(Decimal("135"), estimate)
        self.assertEqual(surprise.classification, "above_range")
        score = score_earnings({"revenue": surprise, "pat": surprise, "ebitda": surprise}, margin_change_bps=120, guidance_signal=10, extraction_confidence="high")
        self.assertGreaterEqual(score.quality_score, 70)
        self.assertTrue(score.actionable)
        alert = format_alert("ABC", "Q1 FY27", score, ["Revenue above model range"])
        self.assertIn("Quality:", alert)

    def test_low_confidence_never_actionable(self):
        score = score_earnings({}, extraction_confidence="medium", guidance_signal=20)
        self.assertFalse(score.actionable)

    def test_local_chat_without_data(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "test.db")
            store.initialise()
            self.assertIn("No earnings filings", answer_question(store, "latest"))


if __name__ == "__main__":
    unittest.main()
