from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

from .classifier import is_financial_result
from .financials import extract_pdf, parse_xbrl
from .http import PublicFeedClient
from .models import ExtractionResult


@dataclass(frozen=True)
class Verification:
    status: str
    result: ExtractionResult | None
    source_url: str
    reason: str


FINANCIAL_EVIDENCE = (
    "revenue from operations",
    "profit before tax",
    "profit after tax",
    "profit for the period",
    "earnings per share",
    "net interest income",
)


def verify_document(body: bytes, content_type: str, url: str) -> Verification:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in (".xml", ".xbrl") or "xml" in content_type:
        try:
            result = parse_xbrl(body.decode("utf-8", errors="replace"))
        except Exception as exc:
            return Verification("manual_verification_required", None, url, f"XBRL parse failed: {exc}")
        status = "result_confirmed" if result.status == "verified" else "manual_verification_required"
        return Verification(status, result, url, "Structured financial-result document")
    if suffix == ".pdf" or content_type == "application/pdf":
        with NamedTemporaryFile(suffix=".pdf") as temporary:
            temporary.write(body)
            temporary.flush()
            try:
                result = extract_pdf(temporary.name)
            except Exception as exc:
                return Verification("manual_verification_required", None, url, f"PDF extraction failed: {exc}")
        text = " ".join(metric.name for metric in result.metrics if metric.current is not None)
        evidence_count = sum(metric.current is not None for metric in result.metrics)
        critical = {metric.name for metric in result.metrics if metric.current is not None}
        if evidence_count >= 2 and critical.intersection({"revenue", "pat", "pbt", "total_income"}):
            return Verification("result_confirmed", result, url, f"PDF contains {evidence_count} recognised financial metrics")
        return Verification("manual_verification_required", result, url, "PDF did not provide enough machine-readable financial evidence")
    text = body.decode("utf-8", errors="replace").lower()
    evidence = sum(term in text for term in FINANCIAL_EVIDENCE)
    if is_financial_result(text) and evidence >= 2:
        return Verification("result_confirmed", None, url, "Document contains financial-result terminology")
    return Verification("not_financial_results", None, url, "No sufficient financial-result evidence")


def verify_filing(filing: dict, client: PublicFeedClient | None = None) -> Verification:
    attachments = filing.get("attachments", [])
    if not attachments:
        return Verification("manual_verification_required", None, "", "No attachment captured")
    client = client or PublicFeedClient()
    results = []
    for attachment in sorted(attachments, key=lambda value: 0 if value.get("kind") == "xbrl" else 1):
        try:
            body, content_type = client.get_bytes(attachment["url"])
            verification = verify_document(body, content_type, attachment["url"])
        except Exception as exc:
            verification = Verification("manual_verification_required", None, attachment["url"], f"Download failed: {exc}")
        results.append(verification)
        if verification.status == "result_confirmed":
            return verification
    if all(result.status == "not_financial_results" for result in results):
        return Verification("not_financial_results", None, results[0].source_url, "All attachments lacked financial-result evidence")
    return next((result for result in results if result.status == "manual_verification_required"), results[0])
