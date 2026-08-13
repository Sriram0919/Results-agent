from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from statistics import median


@dataclass(frozen=True)
class Estimate:
    metric: str
    low: Decimal
    high: Decimal
    midpoint: Decimal
    source_type: str
    confidence: str
    observations: int


@dataclass(frozen=True)
class Surprise:
    metric: str
    actual: Decimal
    estimate: Estimate
    percent: Decimal | None
    classification: str


def model_estimate(metric: str, quarterly_history: list[Decimal]) -> Estimate:
    if len(quarterly_history) < 4:
        raise ValueError("At least four chronological quarterly observations are required")
    recent = quarterly_history[-4:]
    growth_rates = []
    for previous, current in zip(quarterly_history[:-1], quarterly_history[1:]):
        if previous != 0:
            growth_rates.append((current - previous) / abs(previous))
    trend = Decimal(str(median(growth_rates[-4:]))) if growth_rates else Decimal("0")
    trend_projection = recent[-1] * (Decimal("1") + trend)
    seasonal_projection = quarterly_history[-4]
    midpoint = (trend_projection * Decimal("0.6") + seasonal_projection * Decimal("0.4"))
    deviations = [abs(value - midpoint) / abs(midpoint) for value in recent if midpoint != 0]
    width = max(Decimal("0.05"), Decimal(str(median(deviations))) if deviations else Decimal("0.10"))
    width = min(width, Decimal("0.30"))
    confidence = "medium" if len(quarterly_history) >= 8 else "low"
    return Estimate(metric, midpoint * (1 - width), midpoint * (1 + width), midpoint, "model_estimate", confidence, len(quarterly_history))


def calculate_surprise(actual: Decimal, estimate: Estimate) -> Surprise:
    if actual > estimate.high:
        classification = "above_range"
    elif actual < estimate.low:
        classification = "below_range"
    else:
        classification = "within_range"
    percent = None if estimate.midpoint == 0 else ((actual - estimate.midpoint) / abs(estimate.midpoint) * 100).quantize(Decimal("0.01"))
    return Surprise(estimate.metric, actual, estimate, percent, classification)
