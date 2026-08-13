from __future__ import annotations

from decimal import Decimal, InvalidOperation


def _number(value):
    try:
        return Decimal(str(value)) if value is not None else None
    except InvalidOperation:
        return None


def build_result_view(filing: dict, extraction: dict | None) -> dict:
    base = {
        "id": filing["id"],
        "symbol": filing["symbol"],
        "company_name": filing["company_name"],
        "exchange_timestamp": filing["exchange_timestamp"],
        "reporting_period": filing.get("reporting_period", ""),
        "status": filing["status"],
        "statement_type": None,
        "confidence": None,
        "metrics": [],
        "quality_rating": "Pending",
        "expected_bias": "Not assessed",
        "actionable": False,
        "positives": [],
        "risks": [],
        "reason": "Financial extraction has not completed.",
        "benchmark": "No analyst consensus",
        "extraction_warnings": [],
        "source_url": next((item.get("url") for item in filing.get("attachments", []) if item.get("url")), ""),
        "score": None,
    }
    if extraction is None:
        if filing["status"] == "manual_verification_required":
            base["reason"] = "The filing could not be read reliably; no rating was generated."
        return base
    payload = extraction["payload"]
    base["statement_type"] = payload.get("statement_type")
    base["confidence"] = payload.get("overall_confidence")
    metrics = {item["name"]: item for item in payload.get("metrics", []) if item.get("current") is not None}
    base["extraction_warnings"] = payload.get("warnings", [])
    visible_keys = ("revenue", "ebitda", "pbt", "pat", "eps_basic") if "revenue" in metrics else ("total_income", "ebitda", "pbt", "pat", "eps_basic")
    for key in visible_keys:
        if key in metrics:
            base["metrics"].append(metrics[key])
    revenue = metrics.get("revenue") or metrics.get("total_income")
    pat = metrics.get("pat")
    pat_validation = pat.get("validation", "not_checked") if pat else "missing"
    if revenue is None and pat is None:
        base["reason"] = "The result was confirmed, but decision-critical metrics were not extracted."
        return base
    points = 50
    if revenue:
        yoy = _number(revenue.get("yoy_percent"))
        qoq = _number(revenue.get("qoq_percent"))
        if yoy is not None:
            points += 12 if yoy >= 15 else 7 if yoy >= 5 else -7 if yoy < 0 else 2
            (base["positives"] if yoy >= 5 else base["risks"]).append(f"Revenue YoY {yoy:+}%")
        if qoq is not None:
            points += 6 if qoq >= 10 else -5 if qoq < -5 else 1
    if pat:
        current = _number(pat.get("current"))
        previous = _number(pat.get("previous_quarter"))
        yoy = _number(pat.get("yoy_percent"))
        if current is not None and current < 0:
            points -= 15
            base["risks"].append("Company reported a net loss")
        elif current is not None:
            points += 8
            base["positives"].append("Company reported a net profit")
        if current is not None and previous is not None and previous > 0 > current:
            points -= 12
            base["risks"].append("Profit-to-loss reversal QoQ")
        elif current is not None and previous is not None and previous < 0 < current:
            points += 12
            base["positives"].append("Loss-to-profit turnaround QoQ")
        if yoy is not None:
            points += 10 if yoy >= 15 else 5 if yoy >= 5 else -8 if yoy < 0 else 0
    points = max(0, min(100, points))
    rating = "Strong" if points >= 70 else "Positive" if points >= 55 else "Mixed" if points >= 45 else "Weak" if points >= 30 else "Very weak"
    bias = "Bullish watch" if points >= 65 else "Mildly bullish watch" if points >= 55 else "Neutral/mixed" if points >= 45 else "Mildly bearish watch" if points >= 30 else "Bearish watch"
    if base["confidence"] != "high" or pat is None:
        bias = "Unverified / mixed"
    base["quality_rating"] = f"{points}/100 — {rating}"
    base["score"] = points
    base["expected_bias"] = bias
    base["reason"] = "Preliminary growth-quality assessment; analyst-estimate comparison is unavailable."
    base["actionable"] = base["confidence"] == "high" and revenue is not None and pat is not None and pat_validation != "accounting_check_failed" and (points >= 70 or points <= 29)
    if not base["actionable"]:
        base["risks"].append("Not actionable until confidence and expectation checks pass")
    if pat is None:
        base["risks"].insert(0, "PAT row/current-period column was not extracted reliably")
    elif pat_validation == "accounting_check_failed":
        base["risks"].insert(0, "PAT failed the PBT-minus-tax accounting cross-check")
    return base


def format_result_alert(view: dict) -> str:
    metrics = []
    for metric in view["metrics"][:4]:
        current = metric.get("current")
        yoy = metric.get("yoy_percent")
        qoq = metric.get("qoq_percent")
        change = ", ".join(value for value in (f"YoY {yoy}%" if yoy is not None else "", f"QoQ {qoq}%" if qoq is not None else "") if value)
        metrics.append(f"{metric['name'].upper()}: {current} {metric['unit']}" + (f" ({change})" if change else ""))
    colour = "🟢" if view["actionable"] and "bullish" in view["expected_bias"].lower() else "🔴" if view["actionable"] else "🟡"
    pat = next((metric for metric in view["metrics"] if metric.get("name") == "pat"), None)
    evidence = pat.get("validation", "missing") if pat else "missing"
    return "\n".join([
        f"{colour} {view['symbol']} — Earnings analysis",
        f"Quality: {view['quality_rating']}",
        f"Bias: {view['expected_bias']}",
        f"Confidence: {(view['confidence'] or 'unknown').upper()}",
        f"PAT evidence: {evidence.replace('_', ' ')}",
        *metrics,
        *(f"+ {item}" for item in view["positives"][:2]),
        *(f"⚠ {item}" for item in view["risks"][:3]),
        f"Status: {'ACTIONABLE WATCH' if view['actionable'] else 'WAIT / VERIFY'}",
        view["reason"],
    ])
