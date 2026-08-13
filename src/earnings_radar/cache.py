from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .http import PublicFeedClient


@dataclass(frozen=True)
class CachedDocument:
    digest: str
    path: Path
    content_type: str
    from_cache: bool


class DocumentCache:
    def __init__(self, directory: Path, client: PublicFeedClient | None = None):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.client = client or PublicFeedClient()
        self.index_path = directory / "index.json"
        try:
            self.index = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.index = {}

    def fetch(self, url: str) -> CachedDocument:
        known = self.index.get(url)
        if known:
            path = self.directory / known["filename"]
            if path.exists():
                return CachedDocument(known["digest"], path, known["content_type"], True)
        body, content_type = self.client.get_bytes(url)
        digest = hashlib.sha256(body).hexdigest()
        suffix = Path(urlparse(url).path).suffix.lower()
        if not suffix:
            suffix = ".pdf" if content_type == "application/pdf" else ".bin"
        filename = f"{digest}{suffix}"
        path = self.directory / filename
        if not path.exists():
            path.write_bytes(body)
        self.index[url] = {"digest": digest, "filename": filename, "content_type": content_type}
        temporary = self.index_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.index, indent=2), encoding="utf-8")
        temporary.replace(self.index_path)
        return CachedDocument(digest, path, content_type, False)
