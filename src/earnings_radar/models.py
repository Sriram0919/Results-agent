from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Attachment:
    url: str
    name: str = ""
    kind: str = "unknown"


@dataclass(frozen=True)
class Announcement:
    exchange: str
    symbol: str
    company_name: str
    title: str
    exchange_timestamp: datetime
    reporting_period: str = ""
    announcement_id: str = ""
    attachments: tuple[Attachment, ...] = field(default_factory=tuple)
    raw_payload: str = ""


@dataclass(frozen=True)
class WatchlistEvent:
    exchange: str
    symbol: str
    company_name: str
    meeting_date: date
    purpose: str
    source_id: str = ""


@dataclass(frozen=True)
class FinancialMetric:
    name: str
    current: Decimal | None
    previous_quarter: Decimal | None = None
    previous_year: Decimal | None = None
    unit: str = "INR crore"
    confidence: str = "low"
    source_label: str = ""
    source_line: str = ""
    column_basis: str = "positional"
    validation: str = "not_checked"

    @staticmethod
    def growth(current: Decimal | None, prior: Decimal | None) -> Decimal | None:
        if current is None or prior in (None, Decimal("0")):
            return None
        return ((current - prior) / abs(prior) * Decimal("100")).quantize(Decimal("0.01"))

    @property
    def yoy_percent(self) -> Decimal | None:
        return self.growth(self.current, self.previous_year)

    @property
    def qoq_percent(self) -> Decimal | None:
        return self.growth(self.current, self.previous_quarter)


@dataclass(frozen=True)
class ExtractionResult:
    statement_type: str
    reporting_period: str
    source_type: str
    metrics: tuple[FinancialMetric, ...]
    exceptional_items: Decimal | None = None
    overall_confidence: str = "low"
    status: str = "manual_verification_required"
    warnings: tuple[str, ...] = field(default_factory=tuple)
