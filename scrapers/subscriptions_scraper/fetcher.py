"""HTTP and local-fixture transport implementations for GeoPriced pages."""

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import CurlError, RequestException

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """Raised when a GeoPriced page cannot be retrieved after retries."""


class PageFetcher(Protocol):
    def fetch_html(self, url: str) -> str: ...

    def close(self) -> None: ...


class CurlCffiFetcher:
    """Thread-safe curl_cffi client with Chrome TLS impersonation, retries, and rate limiting."""

    def __init__(
        self,
        *,
        impersonate: str = "chrome",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        delay_seconds: float = 0.25,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._backoff_factor = backoff_factor
        self._delay_seconds = max(0.0, delay_seconds)
        self._rate_lock = threading.Lock()
        self._last_request_ts = 0.0
        self._session = requests.Session(
            impersonate=impersonate,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    def _throttle(self) -> None:
        if self._delay_seconds <= 0:
            return
        with self._rate_lock:
            now = time.monotonic()
            if self._last_request_ts > 0:
                elapsed = now - self._last_request_ts
                if elapsed < self._delay_seconds:
                    time.sleep(self._delay_seconds - elapsed)
            self._last_request_ts = time.monotonic()

    def fetch_html(self, url: str) -> str:
        total_attempts = self._max_retries + 1
        last_err: Exception | None = None

        for attempt in range(1, total_attempts + 1):
            self._throttle()
            try:
                resp = self._session.get(url, timeout=self._timeout_seconds)
                if resp.status_code in RETRYABLE_STATUS_CODES:
                    raise FetchError(f"Retryable HTTP {resp.status_code} for {url}")
                if resp.status_code >= 400:
                    raise _NonRetryableHttpError(f"HTTP {resp.status_code} for {url}")
                if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                    resp.encoding = "utf-8"
                body = resp.text
                if not body or not body.strip():
                    raise FetchError(f"Empty HTML body returned from {url}")
                return body
            except _NonRetryableHttpError as exc:
                raise FetchError(str(exc)) from exc
            except (RequestException, CurlError, FetchError) as exc:
                last_err = exc
                if attempt >= total_attempts:
                    break
                sleep_s = self._backoff_factor * (2 ** (attempt - 1)) + random.uniform(0.05, 0.25)
                logger.warning(
                    "Attempt %d/%d failed for %s (%s); retrying in %.2fs",
                    attempt,
                    total_attempts,
                    url,
                    exc,
                    sleep_s,
                )
                time.sleep(sleep_s)

        raise FetchError(
            f"Failed to fetch {url} after {total_attempts} attempts: {last_err}"
        ) from last_err

    def close(self) -> None:
        self._session.close()


class _NonRetryableHttpError(Exception):
    """Non-retryable 4xx HTTP status."""


class LocalFixtureFetcher:
    """Offline fixture reader mapping geopriced.com URLs to local HTML files."""

    def __init__(self, fixtures_dir: Path) -> None:
        self._fixtures_dir = fixtures_dir

    def fetch_html(self, url: str) -> str:
        path = urlparse(url).path.rstrip("/")
        if not path or path == "":
            candidate = self._fixtures_dir / "geopriced_home.html"
        elif path.startswith("/service/"):
            slug = path.rsplit("/", 1)[-1]
            candidate = self._fixtures_dir / f"geopriced_{slug}.html"
        else:
            raise FetchError(f"Unsupported URL path for fixture lookup: {url}")

        if not candidate.exists():
            raise FetchError(f"Fixture file not found for {url}: {candidate}")
        return candidate.read_text(encoding="utf-8")

    def close(self) -> None:
        return None
