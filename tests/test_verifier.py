import unittest

from earnings_radar.verifier import verify_document


class VerifierTest(unittest.TestCase):
    def test_unrelated_document_rejected(self):
        result = verify_document(b"Board approved appointment of a director and fundraising", "text/plain", "notice.txt")
        self.assertEqual(result.status, "not_financial_results")

    def test_financial_text_confirmed(self):
        body = b"Unaudited financial results. Revenue from operations. Profit after tax. Earnings per share."
        result = verify_document(body, "text/plain", "results.txt")
        self.assertEqual(result.status, "result_confirmed")


if __name__ == "__main__":
    unittest.main()
