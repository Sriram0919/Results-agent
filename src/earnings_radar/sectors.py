from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class SectorMetric:
    name: str
    current: Decimal | None
    unit: str
    confidence: str


@dataclass(frozen=True)
class SectorExtraction:
    sector: str
    metrics: tuple[SectorMetric, ...]
    confidence: str
    status: str
    warnings: tuple[str, ...] = ()


BANK_PATTERNS = {
    "net_interest_income": (r"net\s+interest\s+income\s*[:\-]?\s*(?:₹|rs\.?)?\s*([\d,().-]+)", "INR crore"),
    "net_interest_margin": (r"net\s+interest\s+margin\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "gross_npa": (r"gross\s+npa\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "net_npa": (r"net\s+npa\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "provisions": (r"provisions?(?:\s+and\s+contingencies)?\s*[:\-]?\s*(?:₹|rs\.?)?\s*([\d,().-]+)", "INR crore"),
    "credit_cost": (r"credit\s+cost\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "advances_growth": (r"(?:advances|loan)\s+growth\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "deposit_growth": (r"deposit\s+growth\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "casa_ratio": (r"casa(?:\s+ratio)?\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "capital_adequacy": (r"(?:capital\s+adequacy|crar)\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
    "pat": (r"(?:profit\s+after\s+tax|net\s+profit)\s*[:\-]?\s*(?:₹|rs\.?)?\s*([\d,().-]+)", "INR crore"),
}

NBFC_EXTRA = {
    "assets_under_management": (r"(?:assets\s+under\s+management|aum)\s*[:\-]?\s*(?:₹|rs\.?)?\s*([\d,().-]+)", "INR crore"),
    "collection_efficiency": (r"collection\s+efficiency\s*[:\-]?\s*([\d.()-]+)\s*%", "percent"),
}


def _number(value: str) -> Decimal | None:
    cleaned = value.replace(",", "").replace("(", "-").replace(")", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def extract_financial_sector(text: str, sector: str) -> SectorExtraction:
    selected = sector.lower()
    if selected not in ("bank", "nbfc"):
        raise ValueError("sector must be bank or nbfc")
    patterns = {**BANK_PATTERNS, **(NBFC_EXTRA if selected == "nbfc" else {})}
    metrics = []
    for name, (pattern, unit) in patterns.items():
        match = re.search(pattern, text, re.IGNORECASE)
        value = _number(match.group(1)) if match else None
        metrics.append(SectorMetric(name, value, unit, "medium" if value is not None else "low"))
    present = {metric.name for metric in metrics if metric.current is not None}
    critical = {"net_interest_income", "gross_npa", "net_npa", "pat"}
    missing = sorted(critical - present)
    warnings = tuple(f"Missing critical metric: {name}" for name in missing)
    confidence = "medium" if not missing else "low"
    return SectorExtraction(selected, tuple(metrics), confidence, "provisional" if confidence == "medium" else "manual_verification_required", warnings)
