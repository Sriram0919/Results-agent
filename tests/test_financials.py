import unittest
from decimal import Decimal
from pathlib import Path

from earnings_radar.financials import parse_pdf_text, parse_xbrl, to_inr_crore


class FinancialExtractionTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(to_inr_crore(Decimal("100"), "INR lakh"), Decimal("1"))
        self.assertEqual(to_inr_crore(Decimal("10"), "INR million"), Decimal("1"))
        self.assertEqual(to_inr_crore(Decimal("10000000"), "iso4217:INR"), Decimal("1"))

    def test_xbrl_verified_extraction(self):
        payload = Path("examples/results.xbrl").read_text()
        result = parse_xbrl(payload)
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.statement_type, "consolidated")
        revenue = next(metric for metric in result.metrics if metric.name == "revenue")
        self.assertEqual(revenue.current, Decimal("5220"))
        self.assertEqual(revenue.previous_quarter, Decimal("5010"))
        self.assertEqual(revenue.previous_year, Decimal("4650"))
        self.assertEqual(revenue.yoy_percent, Decimal("12.26"))

    def test_pdf_is_only_provisional(self):
        result = parse_pdf_text("Consolidated results (₹ in lakhs) Revenue from operations 522000 Profit after tax 51000")
        self.assertEqual(result.status, "provisional")
        self.assertEqual(result.overall_confidence, "medium")
        revenue = next(metric for metric in result.metrics if metric.name == "revenue")
        self.assertEqual(revenue.current, Decimal("5220"))

    def test_low_confidence_blocks_signal(self):
        result = parse_pdf_text("Some unreadable financial table")
        self.assertEqual(result.status, "manual_verification_required")

    def test_ocr_table_column_mapping(self):
        text = Path("examples/ksoils_ocr_excerpt.txt").read_text()
        result = parse_pdf_text(text, source_type="pdf_ocr")
        self.assertEqual(result.statement_type, "standalone")
        revenue = next(metric for metric in result.metrics if metric.name == "revenue")
        pat = next(metric for metric in result.metrics if metric.name == "pat")
        self.assertEqual((revenue.current, revenue.previous_quarter), (Decimal("162.09"), Decimal("65.31")))
        self.assertIsNone(revenue.previous_year)
        self.assertEqual((pat.current, pat.previous_quarter, pat.previous_year), (Decimal("-5.76"), Decimal("4.92"), Decimal("-6.88")))
        self.assertEqual(pat.yoy_percent, Decimal("16.28"))

    def test_wrapped_pat_row_values(self):
        result = parse_pdf_text("""Standalone financial results INR crore
Revenue from operations 100 90 80
Profit / (loss) for the period attributable to owners
12 10 8
""")
        pat = next(metric for metric in result.metrics if metric.name == "pat")
        self.assertEqual(pat.current, Decimal("12"))

    def test_consolidated_section_is_selected(self):
        result = parse_pdf_text("""Standalone Financial Results
Revenue from operations 100 90 80
Profit after tax 10 9 8
Consolidated Financial Results
Revenue from operations 200 180 160
Profit after tax 20 18 16
""")
        revenue = next(metric for metric in result.metrics if metric.name == "revenue")
        self.assertEqual(result.statement_type, "consolidated")
        self.assertEqual(revenue.current, Decimal("200"))

    def test_pdf_can_be_verified_only_with_headers_and_accounting_check(self):
        result = parse_pdf_text("""Consolidated Financial Results (INR crore)
Quarter ended | Preceding 3 months ended | Corresponding 3 months ended in previous year
Revenue from operations 200 180 160
Profit before tax 30 25 20
Tax expense 8 6 5
Profit after tax 22 19 15
Basic EPS 2.20 1.90 1.50
""")
        pat = next(metric for metric in result.metrics if metric.name == "pat")
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.overall_confidence, "high")
        self.assertEqual(pat.validation, "accounting_check_passed")
        self.assertIn("previous-year quarter", pat.column_basis)

    def test_pdf_accounting_mismatch_is_not_verified(self):
        result = parse_pdf_text("""Consolidated Financial Results (INR crore)
Quarter ended | Preceding 3 months ended | Corresponding 3 months ended in previous year
Revenue from operations 200 180 160
Profit before tax 30 25 20
Tax expense 8 6 5
Profit after tax 2 19 15
""")
        pat = next(metric for metric in result.metrics if metric.name == "pat")
        self.assertEqual(result.overall_confidence, "low")
        self.assertEqual(pat.validation, "accounting_check_failed")


if __name__ == "__main__":
    unittest.main()
