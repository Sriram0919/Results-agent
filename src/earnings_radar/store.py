from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator

from .classifier import canonical_key, is_board_outcome_candidate, is_financial_result, normalise_symbol
from .models import Announcement, WatchlistEvent


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS watchlist_events (
  id INTEGER PRIMARY KEY,
  exchange TEXT NOT NULL,
  symbol TEXT NOT NULL,
  company_name TEXT NOT NULL,
  meeting_date TEXT NOT NULL,
  purpose TEXT NOT NULL,
  source_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(exchange, symbol, meeting_date, purpose)
);
CREATE TABLE IF NOT EXISTS filings (
  id INTEGER PRIMARY KEY,
  canonical_key TEXT NOT NULL UNIQUE,
  symbol TEXT NOT NULL,
  company_name TEXT NOT NULL,
  title TEXT NOT NULL,
  reporting_period TEXT NOT NULL DEFAULT '',
  exchange_timestamp TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'detected'
);
CREATE TABLE IF NOT EXISTS filing_sources (
  id INTEGER PRIMARY KEY,
  filing_id INTEGER NOT NULL REFERENCES filings(id) ON DELETE CASCADE,
  exchange TEXT NOT NULL,
  announcement_id TEXT NOT NULL DEFAULT '',
  exchange_timestamp TEXT NOT NULL,
  raw_payload TEXT NOT NULL DEFAULT '',
  UNIQUE(exchange, announcement_id, filing_id)
);
CREATE TABLE IF NOT EXISTS attachments (
  id INTEGER PRIMARY KEY,
  filing_id INTEGER NOT NULL REFERENCES filings(id) ON DELETE CASCADE,
  source_exchange TEXT NOT NULL,
  url TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'unknown',
  UNIQUE(filing_id, url)
);
CREATE TABLE IF NOT EXISTS financial_extractions (
  id INTEGER PRIMARY KEY,
  filing_id INTEGER REFERENCES filings(id) ON DELETE CASCADE,
  source_path TEXT NOT NULL,
  source_type TEXT NOT NULL,
  statement_type TEXT NOT NULL,
  reporting_period TEXT NOT NULL DEFAULT '',
  confidence TEXT NOT NULL,
  status TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyses (
  id INTEGER PRIMARY KEY,
  extraction_id INTEGER REFERENCES financial_extractions(id) ON DELETE CASCADE,
  symbol TEXT NOT NULL,
  quality_score INTEGER NOT NULL,
  quality_rating TEXT NOT NULL,
  reaction_score INTEGER NOT NULL,
  expected_bias TEXT NOT NULL,
  confidence TEXT NOT NULL,
  actionable INTEGER NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_outcomes (
  id INTEGER PRIMARY KEY,
  analysis_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
  horizon TEXT NOT NULL,
  return_percent REAL NOT NULL,
  recorded_at TEXT NOT NULL,
  UNIQUE(analysis_id, horizon)
);
CREATE TABLE IF NOT EXISTS processing_jobs (
  filing_id INTEGER PRIMARY KEY REFERENCES filings(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS telegram_deliveries (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  filing_id INTEGER REFERENCES filings(id) ON DELETE SET NULL,
  sent_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialise(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA)

    def add_watchlist(self, events: list[WatchlistEvent]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        inserted = 0
        with self.connect() as db:
            for event in events:
                if "financial result" not in event.purpose.lower():
                    continue
                cursor = db.execute(
                    """INSERT OR IGNORE INTO watchlist_events
                    (exchange,symbol,company_name,meeting_date,purpose,source_id,created_at)
                    VALUES (?,?,?,?,?,?,?)""",
                    (event.exchange, normalise_symbol(event.symbol), event.company_name,
                     event.meeting_date.isoformat(), event.purpose, event.source_id, now),
                )
                inserted += cursor.rowcount
        return inserted

    def add_announcements(self, items: list[Announcement]) -> tuple[int, int]:
        detected = duplicates = 0
        with self.connect() as db:
            for item in items:
                if not (is_financial_result(item.title, item.raw_payload) or is_board_outcome_candidate(item.title)):
                    continue
                key = canonical_key(item)
                first_seen = datetime.now(timezone.utc).isoformat()
                cursor = db.execute(
                    """INSERT OR IGNORE INTO filings
                    (canonical_key,symbol,company_name,title,reporting_period,
                     exchange_timestamp,first_seen_at) VALUES (?,?,?,?,?,?,?)""",
                    (key, normalise_symbol(item.symbol), item.company_name, item.title,
                     item.reporting_period, item.exchange_timestamp.isoformat(), first_seen),
                )
                if cursor.rowcount:
                    detected += 1
                else:
                    duplicates += 1
                filing_id = db.execute(
                    "SELECT id FROM filings WHERE canonical_key=?", (key,)
                ).fetchone()["id"]
                db.execute(
                    """INSERT OR IGNORE INTO filing_sources
                    (filing_id,exchange,announcement_id,exchange_timestamp,raw_payload)
                    VALUES (?,?,?,?,?)""",
                    (filing_id, item.exchange, item.announcement_id,
                     item.exchange_timestamp.isoformat(), item.raw_payload),
                )
                for attachment in item.attachments:
                    db.execute(
                        """INSERT OR IGNORE INTO attachments
                        (filing_id,source_exchange,url,name,kind) VALUES (?,?,?,?,?)""",
                        (filing_id, item.exchange, attachment.url, attachment.name, attachment.kind),
                    )
        return detected, duplicates

    def list_filings(self, on_date: date | None = None) -> list[dict]:
        query = "SELECT * FROM filings"
        args: tuple[str, ...] = ()
        if on_date:
            query += " WHERE substr(exchange_timestamp,1,10)=?"
            args = (on_date.isoformat(),)
        query += " ORDER BY exchange_timestamp DESC"
        with self.connect() as db:
            rows = [dict(row) for row in db.execute(query, args).fetchall()]
            for row in rows:
                row["attachments"] = [
                    dict(value) for value in db.execute(
                        "SELECT source_exchange,url,name,kind FROM attachments WHERE filing_id=?",
                        (row["id"],),
                    ).fetchall()
                ]
        return rows

    def dump_filings(self, on_date: date | None = None) -> str:
        return json.dumps(self.list_filings(on_date), indent=2, ensure_ascii=False)

    def get_filing(self, filing_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM filings WHERE id=?", (filing_id,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["attachments"] = [dict(value) for value in db.execute(
                "SELECT source_exchange,url,name,kind FROM attachments WHERE filing_id=?", (filing_id,)
            ).fetchall()]
            return result

    def update_filing_status(self, filing_id: int, status: str) -> None:
        allowed = {"detected", "queued", "processing", "result_confirmed", "manual_verification_required", "not_financial_results", "extracted", "rated", "alerted", "retry_scheduled"}
        if status not in allowed:
            raise ValueError(f"Unsupported filing status: {status}")
        with self.connect() as db:
            cursor = db.execute("UPDATE filings SET status=? WHERE id=?", (status, filing_id))
            if not cursor.rowcount:
                raise ValueError(f"Filing {filing_id} does not exist")

    def enqueue_detected_filings(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            cursor = db.execute(
                """INSERT OR IGNORE INTO processing_jobs (filing_id,status,updated_at)
                SELECT id,'queued',? FROM filings WHERE status IN ('detected','retry_scheduled')""",
                (now,),
            )
            db.execute("UPDATE filings SET status='queued' WHERE status IN ('detected','retry_scheduled')")
            return cursor.rowcount

    def claim_jobs(self, limit: int = 4) -> list[dict]:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            rows = db.execute("SELECT filing_id,attempts FROM processing_jobs WHERE status IN ('queued','retry_scheduled') AND attempts < 3 ORDER BY updated_at LIMIT ?", (limit,)).fetchall()
            for row in rows:
                db.execute("UPDATE processing_jobs SET status='processing',attempts=attempts+1,updated_at=? WHERE filing_id=?", (now, row["filing_id"]))
            return [dict(row) for row in rows]

    def complete_job(self, filing_id: int, status: str, message: str = "") -> None:
        with self.connect() as db:
            db.execute("UPDATE processing_jobs SET status=?,last_error=?,updated_at=? WHERE filing_id=?", (status, message, datetime.now(timezone.utc).isoformat(), filing_id))

    def fail_job(self, filing_id: int, error: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE processing_jobs SET status='retry_scheduled',last_error=?,updated_at=? WHERE filing_id=?", (error, datetime.now(timezone.utc).isoformat(), filing_id))

    def add_extraction(self, result, source_path: str, filing_id: int | None = None) -> int:
        payload = {
            "statement_type": result.statement_type,
            "reporting_period": result.reporting_period,
            "source_type": result.source_type,
            "overall_confidence": result.overall_confidence,
            "status": result.status,
            "exceptional_items": str(result.exceptional_items) if result.exceptional_items is not None else None,
            "warnings": list(result.warnings),
            "metrics": [{
                "name": metric.name,
                "current": str(metric.current) if metric.current is not None else None,
                "previous_quarter": str(metric.previous_quarter) if metric.previous_quarter is not None else None,
                "previous_year": str(metric.previous_year) if metric.previous_year is not None else None,
                "qoq_percent": str(metric.qoq_percent) if metric.qoq_percent is not None else None,
                "yoy_percent": str(metric.yoy_percent) if metric.yoy_percent is not None else None,
                "unit": metric.unit,
                "confidence": metric.confidence,
                "source_label": metric.source_label,
                "source_line": metric.source_line,
                "column_basis": metric.column_basis,
                "validation": metric.validation,
            } for metric in result.metrics],
        }
        with self.connect() as db:
            cursor = db.execute(
                """INSERT INTO financial_extractions
                (filing_id,source_path,source_type,statement_type,reporting_period,
                 confidence,status,payload,created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                (filing_id, source_path, result.source_type, result.statement_type,
                 result.reporting_period, result.overall_confidence, result.status,
                 json.dumps(payload, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
            )
            return cursor.lastrowid

    def list_extractions(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM financial_extractions ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item["payload"])
            result.append(item)
        return result

    def latest_extraction_for_filing(self, filing_id: int) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM financial_extractions WHERE filing_id=? ORDER BY created_at DESC,id DESC LIMIT 1",
                (filing_id,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        return result

    def add_analysis(self, analysis, extraction_id: int | None = None) -> int:
        payload = {
            "quarter": analysis.quarter,
            "alert": analysis.alert,
            "estimates": {name: {"low": str(value.low), "high": str(value.high), "midpoint": str(value.midpoint), "source_type": value.source_type, "confidence": value.confidence} for name, value in analysis.estimates.items()},
            "surprises": {name: {"actual": str(value.actual), "percent": str(value.percent) if value.percent is not None else None, "classification": value.classification} for name, value in analysis.surprises.items()},
            "components": [{"name": value.name, "points": value.points, "maximum": value.maximum, "reason": value.reason} for value in analysis.score.components],
            "warnings": list(analysis.score.warnings),
        }
        with self.connect() as db:
            cursor = db.execute(
                """INSERT INTO analyses
                (extraction_id,symbol,quality_score,quality_rating,reaction_score,
                 expected_bias,confidence,actionable,payload,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (extraction_id, analysis.symbol, analysis.score.quality_score,
                 analysis.score.quality_rating, analysis.score.reaction_score,
                 analysis.score.expected_bias, analysis.score.confidence,
                 int(analysis.score.actionable), json.dumps(payload, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat()),
            )
            return cursor.lastrowid

    def record_paper_outcome(self, analysis_id: int, horizon: str, return_percent: float) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT OR REPLACE INTO paper_outcomes
                (analysis_id,horizon,return_percent,recorded_at) VALUES (?,?,?,?)""",
                (analysis_id, horizon, return_percent, datetime.now(timezone.utc).isoformat()),
            )

    def list_analyses(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM analyses ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item["payload"])
            result.append(item)
        return result

    def validation_summary(self) -> dict:
        with self.connect() as db:
            rows = db.execute(
                """SELECT a.id,a.symbol,a.expected_bias,a.confidence,a.created_at,
                p.horizon,p.return_percent FROM analyses a
                LEFT JOIN paper_outcomes p ON p.analysis_id=a.id
                ORDER BY a.created_at DESC,p.recorded_at DESC"""
            ).fetchall()
        signals: dict[int, dict] = {}
        for row in rows:
            item = signals.setdefault(row["id"], {
                "analysis_id": row["id"], "symbol": row["symbol"],
                "bias": row["expected_bias"], "confidence": row["confidence"],
                "created_at": row["created_at"], "outcomes": {},
            })
            if row["horizon"]:
                item["outcomes"][row["horizon"]] = row["return_percent"]
        completed = [item for item in signals.values() if item["outcomes"]]
        correct = 0
        for item in completed:
            value = item["outcomes"].get("next_close", item["outcomes"].get("close"))
            if value is not None:
                bullish = "bull" in item["bias"].lower() or "positive" in item["bias"].lower()
                bearish = "bear" in item["bias"].lower() or "negative" in item["bias"].lower()
                item["direction_correct"] = (bullish and value > 0) or (bearish and value < 0)
                correct += int(item["direction_correct"])
            else:
                item["direction_correct"] = None
        measured = sum(item.get("direction_correct") is not None for item in completed)
        return {
            "signals_tracked": len(signals),
            "signals_measured": measured,
            "direction_correct_percent": round(correct * 100 / measured, 1) if measured else None,
            "minimum_observations": 100,
            "outcomes": list(signals.values()),
        }

    def record_telegram_delivery(self, kind: str, filing_id: int | None = None) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO telegram_deliveries (kind,filing_id,sent_at) VALUES (?,?,?)",
                (kind, filing_id, datetime.now(timezone.utc).isoformat()),
            )
