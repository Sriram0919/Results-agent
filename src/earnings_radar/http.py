from __future__ import annotations

import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class PublicFeedClient:
    def __init__(self, timeout: float = 15.0, attempts: int = 3):
        self.timeout = timeout
        self.attempts = attempts

    def get(self, url: str) -> tuple[str, str]:
        body, content_type = self.get_bytes(url)
        return body.decode("utf-8", errors="replace"), content_type

    def get_bytes(self, url: str) -> tuple[bytes, str]:
        request = Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 EarningsRadar/0.1",
                "Accept": "application/json, application/rss+xml, application/xml, text/xml;q=0.9",
                "Referer": "https://www.nseindia.com/",
            },
        )
        error: Exception | None = None
        for attempt in range(self.attempts):
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    return response.read(), response.headers.get_content_type()
            except (HTTPError, URLError, TimeoutError) as exc:
                error = exc
                if attempt + 1 < self.attempts:
                    time.sleep(2**attempt)
        raise RuntimeError(f"Feed request failed after {self.attempts} attempts: {error}")
