import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from earnings_radar.financials import parse_xbrl
from earnings_radar.pipeline import analyse_extraction
from earnings_radar.store import Store


class IntegrationTest(unittest.TestCase):
    def test_extraction_to_paper_tracking(self):
        extraction = parse_xbrl(Path("examples/results.xbrl").read_text())
        history = {"revenue": [Decimal(x) for x in (3900,4050,4300,4650,4400,4700,5010,5000)], "pat": [Decimal(x) for x in (300,320,350,405,380,420,470,465)]}
        analysis = analyse_extraction("EXAMPLE", extraction, history, margin_change_bps=80, guidance_signal=5)
        self.assertEqual(analysis.score.confidence, "high")
        self.assertIn("EXAMPLE", analysis.alert)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "test.db")
            store.initialise()
            extraction_id = store.add_extraction(extraction, "results.xbrl")
            analysis_id = store.add_analysis(analysis, extraction_id)
            store.record_paper_outcome(analysis_id, "close", 2.4)
            self.assertEqual(len(store.list_analyses()), 1)
            validation = store.validation_summary()
            self.assertEqual(validation["signals_tracked"], 1)
            self.assertEqual(validation["signals_measured"], 1)
            self.assertEqual(validation["direction_correct_percent"], 100.0)


if __name__ == "__main__":
    unittest.main()
