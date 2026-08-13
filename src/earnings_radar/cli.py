from __future__ import annotations

import argparse
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import date, timedelta
from pathlib import Path

from .http import PublicFeedClient
from .financials import extract_pdf, parse_xbrl
from .parsers import parse_announcements_json, parse_announcements_rss, parse_watchlist_json
from .store import Store
from .alerts import send_telegram
from .dashboard import serve
from .pipeline import analyse_extraction
from .verifier import verify_filing
from .agent import EarningsAgent, configure_logging
from .config import Settings


def _store() -> Store:
    settings = Settings.from_environment()
    store = Store(settings.database)
    store.initialise()
    return store


def _parse(payload: str, content_type: str, exchange: str):
    if "xml" in content_type or payload.lstrip().startswith("<"):
        return parse_announcements_rss(payload, exchange)
    return parse_announcements_json(payload, exchange)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="earnings-radar")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db")

    ingest = commands.add_parser("ingest")
    ingest.add_argument("--source", required=True, choices=("nse", "bse"))
    ingest.add_argument("--file", required=True)
    ingest.add_argument("--kind", choices=("announcements", "watchlist"), default="announcements")

    poll = commands.add_parser("poll")
    poll.add_argument("--source", required=True, choices=("nse", "bse"))
    poll.add_argument("--url")

    filings = commands.add_parser("filings")
    filings.add_argument("--date")

    extract = commands.add_parser("extract")
    extract.add_argument("--file", required=True)
    extract.add_argument("--filing-id", type=int)

    dashboard = commands.add_parser("serve")
    dashboard.add_argument("--host", default="127.0.0.1")
    dashboard.add_argument("--port", type=int, default=8000)

    telegram = commands.add_parser("telegram")
    telegram.add_argument("--message", required=True)

    analyse = commands.add_parser("analyse")
    analyse.add_argument("--symbol", required=True)
    analyse.add_argument("--file", required=True)
    analyse.add_argument("--history", required=True, help="JSON mapping metric to chronological quarterly values")
    analyse.add_argument("--margin-change-bps", type=int, default=0)
    analyse.add_argument("--guidance-signal", type=int, choices=range(-20, 21), default=0)
    analyse.add_argument("--pre-result-runup", type=Decimal, default=Decimal("0"))

    outcome = commands.add_parser("paper-outcome")
    outcome.add_argument("--analysis-id", type=int, required=True)
    outcome.add_argument("--horizon", required=True, choices=("5m", "close", "next_close"))
    outcome.add_argument("--return-percent", type=float, required=True)

    verify = commands.add_parser("verify-filing")
    verify.add_argument("--id", type=int, required=True)

    run = commands.add_parser("run")
    run.add_argument("--once", action="store_true", help="Poll and process one cycle, then exit")
    commands.add_parser("doctor", help="Check configuration and required local tools")

    backfill = commands.add_parser("backfill", help="Fetch and process historical announcements")
    backfill.add_argument("--days", type=int, help="Inclusive number of calendar days ending today")
    backfill.add_argument("--from-date")
    backfill.add_argument("--to-date")
    backfill.add_argument("--source", choices=("nse", "bse", "both"), default="nse")

    reprocess = commands.add_parser("reprocess", help="Retry stored filings with the current extractor")
    target = reprocess.add_mutually_exclusive_group(required=True)
    target.add_argument("--symbol", help="Reprocess every stored filing for one symbol")
    target.add_argument("--all", action="store_true", help="Reprocess matching filings across all symbols")
    reprocess.add_argument("--status", choices=("detected", "result_confirmed", "manual_verification_required", "not_financial_results", "retry_scheduled"))
    reprocess.add_argument("--days", type=int, help="Only filings from the last N calendar days (1-30)")
    reprocess.add_argument("--from-date")
    reprocess.add_argument("--to-date")
    reprocess.add_argument("--limit", type=int, help="Maximum number of filings to process")
    reprocess.add_argument("--workers", type=int, default=2, choices=range(1, 5))
    reprocess.add_argument("--dry-run", action="store_true", help="Show the selected batch without processing it")

    args = parser.parse_args(argv)
    if args.command == "doctor":
        settings = Settings.from_environment()
        checks = {
            "Python environment": True,
            "pdftotext": bool(shutil.which("pdftotext")),
            "ocrmypdf": bool(shutil.which("ocrmypdf")),
            "Telegram enabled": settings.telegram_enabled,
            "Telegram credentials": bool(settings.telegram_token and settings.telegram_chat_id),
            "NSE feed URL": bool(settings.nse_url),
            "Writable data directory": os.access(settings.home, os.W_OK),
        }
        for name, passed in checks.items():
            print(f"{'OK' if passed else 'MISSING'}  {name}")
        required = all(checks[name] for name in ("Python environment", "pdftotext", "ocrmypdf", "NSE feed URL", "Writable data directory"))
        if not settings.telegram_enabled:
            print("INFO Telegram updates are explicitly disabled")
        elif not checks["Telegram credentials"]:
            print("WARNING Telegram alerts are disabled until TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set")
        return 0 if required else 1
    if args.command == "backfill":
        if args.days is not None and (args.from_date or args.to_date):
            parser.error("Use either --days or --from-date/--to-date")
        if args.days is not None:
            if args.days < 1 or args.days > 30:
                parser.error("--days must be between 1 and 30")
            end = date.today()
            start = end - timedelta(days=args.days - 1)
        elif args.from_date and args.to_date:
            start, end = date.fromisoformat(args.from_date), date.fromisoformat(args.to_date)
        else:
            parser.error("Set --days or both --from-date and --to-date")
        settings = Settings.from_environment()
        configure_logging(settings)
        result = EarningsAgent(settings).run_backfill(start, end, args.source)
        print(json.dumps({"from_date": start.isoformat(), "to_date": end.isoformat(), **result.__dict__}, indent=2))
        return 0 if result.poll_failures == 0 else 1
    if args.command == "reprocess":
        if args.days is not None and (args.from_date or args.to_date):
            parser.error("Use either --days or --from-date/--to-date")
        if bool(args.from_date) != bool(args.to_date):
            parser.error("Set both --from-date and --to-date")
        if args.days is not None and not 1 <= args.days <= 30:
            parser.error("--days must be between 1 and 30")
        if args.limit is not None and args.limit < 1:
            parser.error("--limit must be at least 1")
        settings = Settings.from_environment()
        configure_logging(settings)
        agent = EarningsAgent(settings)
        matches = agent.store.list_filings()
        if args.symbol:
            matches = [item for item in matches if item["symbol"].upper() == args.symbol.upper()]
        if args.status:
            matches = [item for item in matches if item["status"] == args.status]
        if args.days is not None:
            end = date.today()
            start = end - timedelta(days=args.days - 1)
            matches = [item for item in matches if start <= date.fromisoformat(item["exchange_timestamp"][:10]) <= end]
        elif args.from_date and args.to_date:
            start, end = date.fromisoformat(args.from_date), date.fromisoformat(args.to_date)
            if start > end:
                parser.error("--from-date must not be after --to-date")
            matches = [item for item in matches if start <= date.fromisoformat(item["exchange_timestamp"][:10]) <= end]
        if args.limit is not None:
            matches = matches[:args.limit]
        if not matches:
            parser.error("No stored filings matched the requested filters")
        selection = {"matched": len(matches), "symbols": len({item["symbol"] for item in matches}), "notifications": "disabled"}
        if args.dry_run:
            print(json.dumps({**selection, "dry_run": True, "filings": [{"id": item["id"], "symbol": item["symbol"], "status": item["status"], "exchange_timestamp": item["exchange_timestamp"]} for item in matches]}, indent=2))
            return 0
        with ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="reprocess") as executor:
            outcomes = list(executor.map(lambda item: agent.process_filing(item["id"], notify_result=False), matches))
        succeeded = sum(outcomes)
        final_statuses: dict[str, int] = {}
        for item in matches:
            refreshed = agent.store.get_filing(item["id"])
            status = refreshed["status"] if refreshed else "missing"
            final_statuses[status] = final_statuses.get(status, 0) + 1
        print(json.dumps({**selection, "reprocessed": succeeded, "failed": len(matches) - succeeded, "final_statuses": final_statuses}, indent=2))
        return 0 if succeeded == len(matches) else 1
    if args.command == "run":
        settings = Settings.from_environment()
        configure_logging(settings)
        agent = EarningsAgent(settings)
        if args.once:
            result = agent.run_cycle()
            print(json.dumps(result.__dict__, indent=2))
            return 0
        import signal
        signal.signal(signal.SIGINT, agent.stop)
        signal.signal(signal.SIGTERM, agent.stop)
        agent.run_forever()
        return 0
    store = _store()
    if args.command == "init-db":
        print(f"Initialised {store.path}")
        return 0
    if args.command == "ingest":
        payload = Path(args.file).read_text(encoding="utf-8")
        if args.kind == "watchlist":
            count = store.add_watchlist(parse_watchlist_json(payload, args.source))
            print(f"Added {count} watchlist events")
        else:
            found, duplicates = store.add_announcements(_parse(payload, "", args.source))
            print(f"Detected {found} new result filings; ignored {duplicates} duplicates")
        return 0
    if args.command == "poll":
        env_name = f"{args.source.upper()}_ANNOUNCEMENTS_URL"
        url = args.url or os.getenv(env_name)
        if not url:
            parser.error(f"Set --url or {env_name}")
        payload, content_type = PublicFeedClient().get(url)
        found, duplicates = store.add_announcements(_parse(payload, content_type, args.source))
        print(f"Detected {found} new result filings; ignored {duplicates} duplicates")
        return 0
    if args.command == "extract":
        source = Path(args.file)
        result = parse_xbrl(source.read_text(encoding="utf-8")) if source.suffix.lower() in (".xml", ".xbrl") else extract_pdf(source)
        extraction_id = store.add_extraction(result, str(source), args.filing_id)
        print(f"Extraction {extraction_id}: {result.status}, confidence={result.overall_confidence}, statement={result.statement_type}")
        for metric in result.metrics:
            if metric.current is not None:
                print(f"{metric.name}: {metric.current} {metric.unit}; YoY={metric.yoy_percent}; QoQ={metric.qoq_percent}")
        for warning in result.warnings:
            print(f"WARNING: {warning}")
        return 0
    if args.command == "serve":
        serve(store, args.host, args.port)
        return 0
    if args.command == "telegram":
        if not Settings.from_environment().telegram_enabled:
            parser.error("Telegram is disabled; set TELEGRAM_ENABLED=true to send messages")
        send_telegram(os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", ""), args.message)
        print("Telegram alert sent")
        return 0
    if args.command == "analyse":
        source = Path(args.file)
        extraction = parse_xbrl(source.read_text(encoding="utf-8")) if source.suffix.lower() in (".xml", ".xbrl") else extract_pdf(source)
        raw_history = json.loads(Path(args.history).read_text(encoding="utf-8"))
        history = {name: [Decimal(str(value)) for value in values] for name, values in raw_history.items()}
        extraction_id = store.add_extraction(extraction, str(source))
        analysis = analyse_extraction(args.symbol, extraction, history, args.margin_change_bps, args.guidance_signal, args.pre_result_runup)
        analysis_id = store.add_analysis(analysis, extraction_id)
        print(f"Analysis ID: {analysis_id}\n{analysis.alert}")
        return 0
    if args.command == "paper-outcome":
        store.record_paper_outcome(args.analysis_id, args.horizon, args.return_percent)
        print("Paper outcome recorded")
        return 0
    if args.command == "verify-filing":
        filing = store.get_filing(args.id)
        if filing is None:
            parser.error(f"Filing {args.id} does not exist")
        verification = verify_filing(filing)
        store.update_filing_status(args.id, verification.status)
        if verification.result is not None:
            store.add_extraction(verification.result, verification.source_url, args.id)
        print(f"{verification.status}: {verification.reason}")
        return 0
    selected = date.fromisoformat(args.date) if args.date else None
    print(store.dump_filings(selected))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
