from __future__ import annotations

import json
import logging
import signal
import threading
import time
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .alerts import send_telegram
from .cache import DocumentCache
from .config import Settings
from .dashboard import make_handler
from http.server import ThreadingHTTPServer
from .financials import extract_pdf, parse_xbrl
from .http import PublicFeedClient
from .parsers import parse_announcements_json, parse_announcements_rss
from .store import Store
from .verifier import Verification, verify_document
from .presentation import build_result_view, format_result_alert
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


@dataclass(frozen=True)
class CycleResult:
    detected: int
    duplicates: int
    processed: int
    failed: int
    poll_failures: int = 0


class EarningsAgent:
    def __init__(self, settings: Settings, store: Store | None = None):
        self.settings = settings
        self.store = store or Store(settings.database)
        self.store.initialise()
        self.client = PublicFeedClient()
        self.cache = DocumentCache(settings.documents, self.client)
        self.stop_event = threading.Event()
        self.dashboard_server: ThreadingHTTPServer | None = None
        self.log = logging.getLogger("earnings_radar.agent")
        self.consecutive_unhealthy_cycles = 0
        self.health_alert_active = False

    def _parse_feed(self, payload: str, content_type: str, exchange: str):
        return parse_announcements_rss(payload, exchange) if "xml" in content_type or payload.lstrip().startswith("<") else parse_announcements_json(payload, exchange)

    def poll_exchange(self, exchange: str, url: str) -> tuple[int, int]:
        payload, content_type = self.client.get(url)
        return self.store.add_announcements(self._parse_feed(payload, content_type, exchange))

    def poll_exchange_range(self, exchange: str, url: str, start: date, end: date) -> tuple[int, int]:
        payload, content_type = self.client.get(url)
        items = self._parse_feed(payload, content_type, exchange)
        items = [item for item in items if start <= item.exchange_timestamp.date() <= end]
        return self.store.add_announcements(items)

    def _cached_verification(self, filing: dict) -> Verification:
        results = []
        for attachment in sorted(filing.get("attachments", []), key=lambda value: 0 if value.get("kind") == "xbrl" else 1):
            try:
                cached = self.cache.fetch(attachment["url"])
                verification = verify_document(cached.path.read_bytes(), cached.content_type, str(cached.path))
            except Exception as exc:
                verification = Verification("manual_verification_required", None, attachment["url"], f"Processing failed: {exc}")
            results.append(verification)
            if verification.status == "result_confirmed":
                return verification
        if not results:
            return Verification("manual_verification_required", None, "", "No attachments captured")
        if all(value.status == "not_financial_results" for value in results):
            return Verification("not_financial_results", None, results[0].source_url, "No attachment contains financial-result evidence")
        return next((value for value in results if value.status == "manual_verification_required"), results[0])

    def process_filing(self, filing_id: int, alert_label: str = "", notify_result: bool = True) -> bool:
        filing = self.store.get_filing(filing_id)
        if filing is None:
            return False
        self.store.update_filing_status(filing_id, "processing")
        try:
            verification = self._cached_verification(filing)
            self.store.update_filing_status(filing_id, verification.status)
            if verification.result is not None:
                self.store.add_extraction(verification.result, verification.source_url, filing_id)
            self.store.complete_job(filing_id, verification.status, verification.reason)
            if notify_result and verification.status == "result_confirmed" and self.settings.telegram_token and self.settings.telegram_chat_id:
                extraction = self.store.latest_extraction_for_filing(filing_id)
                view = build_result_view({**filing, "status": verification.status}, extraction)
                message = format_result_alert(view)
                if alert_label:
                    message = f"{alert_label}\n{message}"
                send_telegram(self.settings.telegram_token, self.settings.telegram_chat_id, message)
            return True
        except Exception as exc:
            self.store.update_filing_status(filing_id, "retry_scheduled")
            self.store.fail_job(filing_id, str(exc))
            self.log.exception("Filing %s failed", filing_id)
            return False

    def run_cycle(self) -> CycleResult:
        detected = duplicates = poll_failures = 0
        feeds = [("nse", self.settings.nse_url)]
        if self.settings.bse_url:
            feeds.append(("bse", self.settings.bse_url))
        for exchange, url in feeds:
            try:
                found, repeated = self.poll_exchange(exchange, url)
                detected += found
                duplicates += repeated
            except Exception:
                poll_failures += 1
                self.log.exception("%s poll failed", exchange.upper())
        self.store.enqueue_detected_filings()
        jobs = self.store.claim_jobs(limit=4)
        processed = failed = 0
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="filing") as executor:
            for succeeded in executor.map(lambda job: self.process_filing(job["filing_id"]), jobs):
                processed += int(succeeded)
                failed += int(not succeeded)
        return CycleResult(detected, duplicates, processed, failed, poll_failures)

    @staticmethod
    def dated_feed_url(url: str, start: date, end: date) -> str:
        """Add NSE-compatible date filters without discarding configured query values."""
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query.update({"from_date": start.strftime("%d-%m-%Y"), "to_date": end.strftime("%d-%m-%Y")})
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    def run_backfill(self, start: date, end: date, source: str = "nse") -> CycleResult:
        if end < start:
            raise ValueError("Backfill end date must not precede start date")
        feeds = []
        if source in {"nse", "both"}:
            feeds.append(("nse", self.settings.nse_url))
        if source in {"bse", "both"}:
            if not self.settings.bse_url:
                raise ValueError("BSE_ANNOUNCEMENTS_URL is not configured")
            feeds.append(("bse", self.settings.bse_url))
        detected = duplicates = poll_failures = 0
        for exchange, url in feeds:
            try:
                found, repeated = self.poll_exchange_range(exchange, self.dated_feed_url(url, start, end), start, end)
                detected += found
                duplicates += repeated
            except Exception:
                poll_failures += 1
                self.log.exception("%s historical poll failed", exchange.upper())
        self.store.enqueue_detected_filings()
        jobs = self.store.claim_jobs(limit=200)
        processed = failed = 0
        label = f"BACKFILL {start.isoformat()} to {end.isoformat()}"
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="backfill") as executor:
            for succeeded in executor.map(lambda job: self.process_filing(job["filing_id"], label, False), jobs):
                processed += int(succeeded)
                failed += int(not succeeded)
        if self.telegram_enabled:
            views = []
            for job in jobs:
                filing = self.store.get_filing(job["filing_id"])
                if filing and filing["status"] == "result_confirmed":
                    views.append(build_result_view(filing, self.store.latest_extraction_for_filing(filing["id"])))
            def score(view):
                try:
                    return int(view["quality_rating"].split("/", 1)[0])
                except (ValueError, AttributeError):
                    return 0
            top = sorted(views, key=score, reverse=True)[:5]
            lines = [
                f"📚 BACKFILL COMPLETE — {start.isoformat()} to {end.isoformat()}",
                f"Detected {detected} · Processed {processed} · Failed {failed}",
                f"Confirmed results: {len(views)}",
            ]
            lines.extend(f"{'🟢' if view['actionable'] else '🟡'} {view['symbol']}: {view['quality_rating']} · {view['expected_bias']}" for view in top)
            if len(views) > len(top):
                lines.append(f"+ {len(views) - len(top)} more on the dashboard")
            lines.append("Dashboard: http://127.0.0.1:8000")
            self._notify("\n".join(lines))
        return CycleResult(detected, duplicates, processed, failed, poll_failures)

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.settings.telegram_token and self.settings.telegram_chat_id)

    def _notify(self, message: str) -> bool:
        if not self.telegram_enabled:
            return False
        try:
            send_telegram(self.settings.telegram_token, self.settings.telegram_chat_id, message)
            return True
        except Exception:
            self.log.exception("Telegram health notification failed")
            return False

    def report_cycle_health(self, result: CycleResult) -> None:
        unhealthy = result.poll_failures > 0 or result.failed > 0
        if unhealthy:
            self.consecutive_unhealthy_cycles += 1
            threshold = self.settings.health_alert_after_failures
            if self.consecutive_unhealthy_cycles >= threshold and not self.health_alert_active:
                sent = self._notify("\n".join([
                    "Earnings Radar — attention required",
                    f"Unhealthy cycles: {self.consecutive_unhealthy_cycles}",
                    f"Exchange polling failures: {result.poll_failures}",
                    f"Filing processing failures: {result.failed}",
                    "Automatic retries remain active. Check ~/.earnings-radar/logs/agent.log if this continues.",
                ]))
                self.health_alert_active = sent
            return
        if self.health_alert_active:
            self._notify("Earnings Radar recovered — exchange polling and filing processing are healthy again.")
        self.consecutive_unhealthy_cycles = 0
        self.health_alert_active = False

    def run_forever(self) -> None:
        self.log.info("Agent started; database=%s", self.settings.database)
        self.dashboard_server = ThreadingHTTPServer(
            (self.settings.dashboard_host, self.settings.dashboard_port),
            make_handler(self.store, self.settings),
        )
        dashboard_thread = threading.Thread(
            target=self.dashboard_server.serve_forever,
            name="dashboard",
            daemon=True,
        )
        dashboard_thread.start()
        self.log.info(
            "Dashboard started at http://%s:%s",
            self.settings.dashboard_host,
            self.settings.dashboard_port,
        )
        if self.settings.startup_alert:
            self._notify("Earnings Radar started — NSE/BSE monitoring, document processing and dashboard are active.")
        while not self.stop_event.is_set():
            result = self.run_cycle()
            self.log.info("Cycle detected=%s duplicates=%s processed=%s failed=%s poll_failures=%s", result.detected, result.duplicates, result.processed, result.failed, result.poll_failures)
            self.report_cycle_health(result)
            self.stop_event.wait(self.settings.poll_interval)

    def stop(self, *_):
        self.stop_event.set()
        if self.dashboard_server is not None:
            self.dashboard_server.shutdown()


def configure_logging(settings: Settings) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[logging.FileHandler(settings.logs / "agent.log"), logging.StreamHandler()])
