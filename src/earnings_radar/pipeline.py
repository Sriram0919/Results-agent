from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .alerts import format_alert
from .estimates import Estimate, Surprise, calculate_surprise, model_estimate
from .models import ExtractionResult
from .scoring import EarningsScore, score_earnings


@dataclass(frozen=True)
class Analysis:
    symbol: str
    quarter: str
    estimates: dict[str, Estimate]
    surprises: dict[str, Surprise]
    score: EarningsScore
    alert: str


def analyse_extraction(
    symbol: str,
    extraction: ExtractionResult,
    history: dict[str, list[Decimal]],
    margin_change_bps: int = 0,
    guidance_signal: int = 0,
    pre_result_runup_percent: Decimal = Decimal("0"),
) -> Analysis:
    actuals = {metric.name: metric.current for metric in extraction.metrics if metric.current is not None}
    estimates: dict[str, Estimate] = {}
    surprises: dict[str, Surprise] = {}
    warnings = list(extraction.warnings)
    for metric in ("revenue", "ebitda", "pat"):
        if metric not in actuals or len(history.get(metric, [])) < 4:
            continue
        estimate = model_estimate(metric, history[metric])
        estimates[metric] = estimate
        surprises[metric] = calculate_surprise(actuals[metric], estimate)
    exceptional = actuals.get("exceptional_items", Decimal("0"))
    pat = abs(actuals.get("pat", Decimal("0")))
    exceptional_share = exceptional / pat if pat else Decimal("0")
    score = score_earnings(
        surprises,
        margin_change_bps=margin_change_bps,
        guidance_signal=guidance_signal,
        exceptional_share_of_pat=exceptional_share,
        extraction_confidence=extraction.overall_confidence,
        pre_result_runup_percent=pre_result_runup_percent,
    )
    highlights = []
    for metric, surprise in surprises.items():
        value = "n/m" if surprise.percent is None else f"{surprise.percent:+}%"
        highlights.append(f"{metric.upper()}: {surprise.classification} ({value} vs model midpoint)")
    if not surprises:
        highlights.append("No reliable estimate: growth-quality assessment only")
    highlights.extend(warnings[:2])
    alert = format_alert(symbol, extraction.reporting_period or "Reporting period unknown", score, highlights)
    return Analysis(symbol, extraction.reporting_period, estimates, surprises, score, alert)
