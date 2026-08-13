from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .estimates import Surprise


@dataclass(frozen=True)
class ScoreComponent:
    name: str
    points: int
    maximum: int
    reason: str


@dataclass(frozen=True)
class EarningsScore:
    quality_score: int
    quality_rating: str
    reaction_score: int
    expected_bias: str
    confidence: str
    actionable: bool
    components: tuple[ScoreComponent, ...]
    warnings: tuple[str, ...] = ()


QUALITY_WEIGHTS = {"revenue": 10, "operating_profit": 15, "pat": 10, "margin": 15, "sector_kpi": 15, "guidance": 20, "balance_sheet": 10, "earnings_quality": 5}


def _surprise_points(surprise: Surprise | None, maximum: int) -> tuple[int, str]:
    if surprise is None:
        return maximum // 2, "No reliable estimate; neutral contribution"
    value = surprise.percent
    if value is None:
        return maximum // 2, surprise.classification
    if value >= 10:
        fraction = Decimal("1")
    elif value >= 5:
        fraction = Decimal("0.8")
    elif value > -5:
        fraction = Decimal("0.5")
    elif value > -10:
        fraction = Decimal("0.2")
    else:
        fraction = Decimal("0")
    return int(Decimal(maximum) * fraction), f"{value}% versus estimate midpoint"


def score_earnings(
    surprises: dict[str, Surprise],
    margin_change_bps: int = 0,
    sector_kpi_signal: int = 0,
    guidance_signal: int = 0,
    balance_sheet_signal: int = 0,
    exceptional_share_of_pat: Decimal = Decimal("0"),
    extraction_confidence: str = "low",
    pre_result_runup_percent: Decimal = Decimal("0"),
    sector_signal: int = 0,
    price_confirmation: int = 0,
) -> EarningsScore:
    components = []
    for name, source in (("revenue", surprises.get("revenue")), ("operating_profit", surprises.get("ebitda")), ("pat", surprises.get("pat"))):
        points, reason = _surprise_points(source, QUALITY_WEIGHTS[name])
        components.append(ScoreComponent(name, points, QUALITY_WEIGHTS[name], reason))
    margin_points = 15 if margin_change_bps >= 100 else 12 if margin_change_bps >= 25 else 8 if margin_change_bps > -25 else 3 if margin_change_bps > -100 else 0
    components.append(ScoreComponent("margin", margin_points, 15, f"Margin change {margin_change_bps} bps"))
    bounded = lambda value, maximum: max(0, min(maximum, maximum // 2 + value))
    components.extend((
        ScoreComponent("sector_kpi", bounded(sector_kpi_signal, 15), 15, "Sector-specific KPI assessment"),
        ScoreComponent("guidance", bounded(guidance_signal, 20), 20, "Guidance/outlook assessment"),
        ScoreComponent("balance_sheet", bounded(balance_sheet_signal, 10), 10, "Balance-sheet assessment"),
    ))
    quality_points = 0 if exceptional_share_of_pat >= Decimal("0.5") else 2 if exceptional_share_of_pat >= Decimal("0.2") else 5
    components.append(ScoreComponent("earnings_quality", quality_points, 5, f"Exceptional/PAT share {exceptional_share_of_pat}"))
    quality = sum(component.points for component in components)
    quality_rating = "Exceptional" if quality >= 85 else "Strong" if quality >= 70 else "Positive" if quality >= 55 else "Mixed" if quality >= 45 else "Weak" if quality >= 30 else "Very weak"
    surprise_reaction = sum((s.percent or Decimal("0")) for s in surprises.values())
    surprise_reaction = max(Decimal("-30"), min(Decimal("30"), surprise_reaction))
    positioning = max(Decimal("-15"), min(Decimal("15"), -pre_result_runup_percent / 2))
    reaction = int(max(Decimal("-100"), min(Decimal("100"), surprise_reaction + guidance_signal + (quality - 50) * Decimal("0.3") + positioning + sector_signal + price_confirmation)))
    bias = "Strong bullish" if reaction >= 60 else "Bullish" if reaction >= 30 else "Mild bullish" if reaction >= 10 else "Neutral" if reaction >= -9 else "Mild bearish" if reaction >= -29 else "Bearish" if reaction >= -59 else "Strong bearish"
    actionable = extraction_confidence == "high" and abs(reaction) >= 30
    warnings = () if actionable else ("Directional output is not actionable without high extraction confidence and |reaction score| >= 30",)
    return EarningsScore(quality, quality_rating, reaction, bias, extraction_confidence, actionable, tuple(components), warnings)
