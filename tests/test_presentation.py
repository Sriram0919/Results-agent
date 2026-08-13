import unittest

from earnings_radar.presentation import build_result_view, format_result_alert


class PresentationTest(unittest.TestCase):
    def test_useful_result_view(self):
        filing = {"id": 1, "symbol": "ABC", "company_name": "ABC Ltd", "exchange_timestamp": "2026-08-13T16:00:00+05:30", "status": "result_confirmed"}
        extraction = {"payload": {"statement_type": "consolidated", "overall_confidence": "medium", "metrics": [
            {"name":"revenue","current":"120","previous_quarter":"100","previous_year":"90","qoq_percent":"20","yoy_percent":"33.33","unit":"INR crore","confidence":"medium"},
            {"name":"pat","current":"12","previous_quarter":"8","previous_year":"6","qoq_percent":"50","yoy_percent":"100","unit":"INR crore","confidence":"medium"},
        ]}}
        view = build_result_view(filing, extraction)
        self.assertIn("Strong", view["quality_rating"])
        self.assertFalse(view["actionable"])
        self.assertEqual(view["expected_bias"], "Unverified / mixed")
        self.assertIn("REVENUE", format_result_alert(view))
        self.assertNotIn("TOTAL_INCOME", format_result_alert(view))


if __name__ == "__main__":
    unittest.main()
