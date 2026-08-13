# Earnings Radar India

Milestones 1 and 2A of a free-first NSE/BSE earnings analysis agent. It:

- builds a daily results watchlist from board-meeting events;
- polls configurable NSE/BSE-compatible JSON or RSS feeds;
- recognises financial-result announcements;
- deduplicates the same filing across exchanges;
- stores exchange timestamps and attachment URLs in SQLite;
- exposes a CLI suitable for cron/Task Scheduler.
- extracts ordinary-company metrics from XBRL with PDF-text fallback;
- normalises INR, lakh, crore, million and billion units to ₹ crore;
- classifies consolidated/standalone statements and blocks low-confidence output.
- extracts bank/NBFC KPIs from result text;
- automatically invokes `ocrmypdf` when embedded PDF text is corrupted;
- maps five-column result tables into current, sequential and prior-year values;
- creates free model-estimate ranges and calculates earnings surprises;
- generates separate earnings-quality and expected-reaction scores;
- sends Telegram messages and serves a local dashboard/chat interface.

It does **not** place trades. Ratings are evidence-based watch signals, not a
guarantee of the next market move or a recommendation to trade.

## Permanent macOS installation

Keep one source folder, for example `~/Earnings-Radar-India`. Persistent data is
stored separately under `~/.earnings-radar`, so code updates never replace the
database, cached filings, OCR output, logs or secrets.

```bash
chmod +x scripts/*
./scripts/setup-mac
```

Edit `~/.earnings-radar/config.env`, add the Telegram token/chat ID, then:

```bash
./scripts/start
./scripts/stop
```

`scripts/start` launches monitoring, cached document processing, OCR workers,
Telegram delivery and the dashboard at `http://127.0.0.1:8000`.
It runs a preflight check first and will not report success when required OCR
tools or the data directory are unavailable. After repeated polling/processing
failures, Telegram receives one health alert and one recovery alert rather than
being spammed every cycle.

Check the installation at any time:

```bash
./.venv/bin/python3 -m earnings_radar doctor
```

Foreground mode for diagnostics:

```bash
./.venv/bin/python3 -m earnings_radar run
```

One-cycle smoke test:

```bash
./.venv/bin/python3 -m earnings_radar run --once
```

Historical NSE backfill (today plus the preceding calendar day):

```bash
./.venv/bin/python3 -m earnings_radar backfill --days 2
```

Or use an explicit range:

```bash
./.venv/bin/python3 -m earnings_radar backfill --from-date 2026-08-12 --to-date 2026-08-13
```

Backfill Telegram messages are labelled `BACKFILL` and use the same confidence
gate as live alerts. Date-filter support depends on the configured exchange
interface; NSE is enabled by default, while BSE requires a configured URL.

To preserve the prototype database:

```bash
./scripts/import-database "/absolute/path/to/old/data/earnings.db"
```

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
earnings-radar init-db
earnings-radar ingest --source nse --file examples/nse_announcements.json
earnings-radar filings --date 2026-08-13
earnings-radar extract --file examples/results.xbrl
earnings-radar serve --port 8000
earnings-radar analyse --symbol EXAMPLE --file examples/results.xbrl --history examples/history.json
earnings-radar verify-filing --id 1
```

Run tests without installing anything:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Live configuration

Public exchange interfaces occasionally change and may throttle automated
clients. Endpoints are therefore configuration, not hard-coded assumptions.

```bash
export EARNINGS_DB=data/earnings.db
export NSE_ANNOUNCEMENTS_URL='https://www.nseindia.com/api/corporate-announcements?index=equities'
export BSE_ANNOUNCEMENTS_URL='https://...official-json-or-rss-feed...'
earnings-radar poll --source nse
```

Use only official/public interfaces in accordance with their terms. The poller
uses a normal browser user-agent, conservative intervals, timeouts and retry
backoff; it does not bypass access controls.

## Data model

- `watchlist_events`: companies expected to report and the meeting date.
- `filings`: canonical earnings events with first-seen and exchange timestamps.
- `filing_sources`: exchange-specific copies of an event.
- `attachments`: result PDFs, XBRL or investor-presentation links.

The canonical deduplication key combines symbol, reporting period and title.
The raw payload is retained for auditability.

## Extraction safety

The extractor prefers consolidated results when both statement types exist and
preserves blank/dash cells so later quarter values cannot silently shift left.
It records the matched source row and column basis for revenue, total income,
EBITDA, expenses, depreciation, PBT, tax, PAT, exceptional items and EPS.

XBRL can produce a verified extraction when critical fields and statement type
are present. A PDF can reach high confidence only when its quarter-column header
is established and its PAT passes the accounting cross-check `PBT - tax = PAT`
within tolerance. Ambiguous, incomplete, extreme or inconsistent output is saved
with `manual_verification_required`, not converted into a directional signal.

Generic board-meeting outcomes are stored as candidates. `verify-filing`
downloads their captured attachments and requires actual financial evidence
before changing the status to `result_confirmed`.

Re-run a stored company through the latest extractor with:

```bash
./.venv/bin/python3 -m earnings_radar reprocess --symbol IRCTC
```

Reprocess a controlled batch without Telegram notifications:

```bash
# Preview the selection first
./.venv/bin/python3 -m earnings_radar reprocess --all --days 2 --status manual_verification_required --limit 100 --dry-run

# Process it with two workers
./.venv/bin/python3 -m earnings_radar reprocess --all --days 2 --status manual_verification_required --limit 100 --workers 2
```

Use `TELEGRAM_ENABLED=false` in `~/.earnings-radar/config.env` as the master
Telegram kill switch. It overrides credentials that may still exist in the
shell and disables automatic alerts, health/startup messages and dashboard send
buttons after restart.

## Telegram

Create a bot through Telegram's BotFather, then set locally:

```bash
export TELEGRAM_BOT_TOKEN='...'
export TELEGRAM_CHAT_ID='...'
earnings-radar telegram --message 'Earnings Radar test alert'
```

Credentials are never stored in the project. Telegram delivery cannot be tested
without the user's bot token and chat id.

## Paper validation

After observing a signal, record the actual reaction rather than relying on
memory:

```bash
earnings-radar paper-outcome --analysis-id 1 --horizon close --return-percent 2.4
```

Supported horizons are five minutes, same-day close and next-day close. Real
capital should not be used until score buckets have enough recorded outcomes.

## Next milestone

Expand Indian taxonomy aliases using real filings, add banks/NBFC templates, and
build the expectation/surprise layer.
