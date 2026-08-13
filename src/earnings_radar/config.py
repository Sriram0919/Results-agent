from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def data_home() -> Path:
    return Path(os.getenv("EARNINGS_RADAR_HOME", "~/.earnings-radar")).expanduser()


def load_env(path: Path | None = None) -> None:
    target = path or data_home() / "config.env"
    if not target.exists():
        return
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    home: Path
    database: Path
    documents: Path
    extracted_text: Path
    logs: Path
    poll_interval: int
    nse_url: str
    bse_url: str
    dashboard_host: str
    dashboard_port: int
    telegram_token: str
    telegram_chat_id: str
    telegram_enabled: bool
    health_alert_after_failures: int
    startup_alert: bool

    @classmethod
    def from_environment(cls) -> "Settings":
        load_env()
        home = data_home()
        settings = cls(
            home=home,
            database=Path(os.getenv("EARNINGS_DB", str(home / "earnings.db"))).expanduser(),
            documents=home / "documents",
            extracted_text=home / "extracted-text",
            logs=home / "logs",
            poll_interval=max(30, int(os.getenv("POLL_INTERVAL_SECONDS", "60"))),
            nse_url=os.getenv("NSE_ANNOUNCEMENTS_URL", "https://www.nseindia.com/api/corporate-announcements?index=equities"),
            bse_url=os.getenv("BSE_ANNOUNCEMENTS_URL", ""),
            dashboard_host=os.getenv("DASHBOARD_HOST", "127.0.0.1"),
            dashboard_port=int(os.getenv("DASHBOARD_PORT", "8000")),
            telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
            telegram_enabled=os.getenv("TELEGRAM_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"},
            health_alert_after_failures=max(1, int(os.getenv("HEALTH_ALERT_AFTER_FAILURES", "3"))),
            startup_alert=os.getenv("STARTUP_ALERT", "true").strip().lower() in {"1", "true", "yes", "on"},
        )
        for directory in (settings.home, settings.documents, settings.extracted_text, settings.logs):
            directory.mkdir(parents=True, exist_ok=True)
        return settings
