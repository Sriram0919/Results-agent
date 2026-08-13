from __future__ import annotations

import hashlib
import re

from .models import Announcement


RESULT_TERMS = (
    "financial result",
    "unaudited result",
    "audited result",
    "quarterly result",
    "earnings release",
)

EXCLUDE_TERMS = ("newspaper publication", "loss of certificate")


def is_financial_result(title: str, supporting_text: str = "") -> bool:
    text = " ".join(f"{title} {supporting_text}".lower().split())
    return any(term in text for term in RESULT_TERMS) and not any(
        term in text for term in EXCLUDE_TERMS
    )


def is_board_outcome_candidate(title: str) -> bool:
    return "outcome of board meeting" in " ".join(title.lower().split())


def normalise_symbol(symbol: str) -> str:
    return re.sub(r"[^A-Z0-9&-]", "", symbol.upper().strip())


def canonical_key(item: Announcement) -> str:
    title = re.sub(r"\W+", " ", item.title.lower()).strip()
    stable = "|".join(
        (normalise_symbol(item.symbol), item.reporting_period.strip(), title)
    )
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()


def attachment_kind(name: str, url: str) -> str:
    text = f"{name} {url}".lower()
    if "xbrl" in text or text.endswith(".xml"):
        return "xbrl"
    if "presentation" in text or "investor" in text:
        return "investor_presentation"
    if ".pdf" in text:
        return "pdf"
    return "unknown"
