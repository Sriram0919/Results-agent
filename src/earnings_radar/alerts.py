from __future__ import annotations

import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .scoring import EarningsScore


def format_alert(symbol: str, quarter: str, score: EarningsScore, highlights: list[str]) -> str:
    action = "ACTIONABLE" if score.actionable else "WAIT / VERIFY"
    lines = [
        f"{symbol} — {quarter} Earnings",
        f"Quality: {score.quality_score}/100 — {score.quality_rating}",
        f"Expected bias: {score.reaction_score:+d} — {score.expected_bias}",
        f"Confidence: {score.confidence.upper()}",
        f"Status: {action}",
    ]
    lines.extend(f"• {item}" for item in highlights)
    lines.extend(f"⚠ {warning}" for warning in score.warnings)
    return "\n".join(lines)


def send_telegram(bot_token: str, chat_id: str, message: str, timeout: float = 15) -> dict:
    if not bot_token or not chat_id:
        raise ValueError("Telegram bot token and chat id are required")
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    body = urlencode({"chat_id": chat_id, "text": message, "disable_web_page_preview": "true"}).encode()
    request = Request(url, data=body, method="POST")
    with urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram rejected message: {result}")
    return result
