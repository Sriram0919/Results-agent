from __future__ import annotations

import json
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Iterable
from xml.etree import ElementTree

from .classifier import attachment_kind
from .models import Announcement, Attachment, WatchlistEvent


def _first(row: dict[str, Any], *keys: str, default: Any = "") -> Any:
    lowered = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if value not in (None, ""):
            return value
    return default


def _timestamp(value: Any) -> datetime:
    text = str(value).strip()
    if not text:
        raise ValueError("Announcement timestamp is missing")
    text = text.replace("Z", "+00:00")
    for fmt in (
        None,
        "%d-%b-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.fromisoformat(text) if fmt is None else datetime.strptime(text, fmt)
        except ValueError:
            pass
    raise ValueError(f"Unsupported timestamp: {text}")


def _attachments(row: dict[str, Any]) -> tuple[Attachment, ...]:
    raw = _first(row, "attachments", "attachment", "attchmntFile", "file_url")
    values: Iterable[Any]
    if isinstance(raw, list):
        values = raw
    elif raw:
        values = [raw]
    else:
        values = []
    result: list[Attachment] = []
    for value in values:
        if isinstance(value, dict):
            url = str(_first(value, "url", "href", "file", "link"))
            name = str(_first(value, "name", "title", "filename"))
        else:
            url, name = str(value), ""
        if url:
            result.append(Attachment(url=url, name=name, kind=attachment_kind(name, url)))
    return tuple(result)


def parse_announcements_json(payload: str, exchange: str) -> list[Announcement]:
    decoded = json.loads(payload)
    if isinstance(decoded, dict):
        rows = _first(decoded, "data", "results", "announcements", default=[])
    else:
        rows = decoded
    output: list[Announcement] = []
    for row in rows:
        try:
            timestamp = _timestamp(_first(
                row, "broadcast_date", "timestamp", "news_dt", "an_dt",
                "sort_date", "exchdisstime", "dissemination_date", "date",
            ))
        except ValueError:
            continue
        output.append(Announcement(
                exchange=exchange.upper(),
                symbol=str(_first(row, "symbol", "scrip_cd", "scripcode", "ticker")),
                company_name=str(_first(row, "company_name", "company", "sm_name", "name")),
                title=str(_first(row, "title", "subject", "desc", "headline")),
                exchange_timestamp=timestamp,
                reporting_period=str(_first(row, "period_ended", "reporting_period", "period")),
                announcement_id=str(_first(row, "announcement_id", "seq_id", "id", "newsid")),
                attachments=_attachments(row),
                raw_payload=json.dumps(row, ensure_ascii=False, sort_keys=True),
            ))
    return output


def parse_announcements_rss(payload: str, exchange: str) -> list[Announcement]:
    root = ElementTree.fromstring(payload)
    output: list[Announcement] = []
    for item in root.findall(".//item"):
        get = lambda tag: (item.findtext(tag) or "").strip()
        title = get("title")
        company, _, subject = title.partition(" - ")
        link = get("link")
        timestamp = parsedate_to_datetime(get("pubDate")) if get("pubDate") else datetime.now().astimezone()
        output.append(
            Announcement(
                exchange=exchange.upper(),
                symbol=get("symbol") or company,
                company_name=company,
                title=subject or title,
                exchange_timestamp=timestamp,
                announcement_id=get("guid"),
                attachments=(Attachment(link, kind=attachment_kind("", link)),) if link else (),
                raw_payload=ElementTree.tostring(item, encoding="unicode"),
            )
        )
    return output


def parse_watchlist_json(payload: str, exchange: str) -> list[WatchlistEvent]:
    decoded = json.loads(payload)
    rows = decoded if isinstance(decoded, list) else _first(decoded, "data", "results", default=[])
    output: list[WatchlistEvent] = []
    for row in rows:
        raw_date = str(_first(row, "meeting_date", "date", "bm_date"))
        parsed_date = None
        for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                parsed_date = datetime.strptime(raw_date, fmt).date()
                break
            except ValueError:
                pass
        if parsed_date is None:
            raise ValueError(f"Unsupported meeting date: {raw_date}")
        output.append(
            WatchlistEvent(
                exchange=exchange.upper(),
                symbol=str(_first(row, "symbol", "scrip_cd", "ticker")),
                company_name=str(_first(row, "company_name", "company", "name")),
                meeting_date=parsed_date,
                purpose=str(_first(row, "purpose", "subject", "desc")),
                source_id=str(_first(row, "id", "seq_id", "newsid")),
            )
        )
    return output
