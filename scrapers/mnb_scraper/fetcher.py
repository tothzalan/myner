"""HTTP and local-fixture transport implementations for fetching MNB HTML pages."""

from __future__ import annotations

import logging
import random
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import CurlError, RequestException

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """Raised when an HTML page cannot be retrieved after retries."""


class PageFetcher(Protocol):
    """Transport interface so live network calls and offline fixtures are interchangeable."""

    def fetch_html(self, url: str) -> str: ...

    def close(self) -> None: ...


class CurlCffiFetcher:
    """Browser-impersonating HTTP client backed by curl_cffi with retry and polite delay."""

    def __init__(
        self,
        *,
        impersonate: str = "chrome",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        delay_seconds: float = 0.3,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._backoff_factor = backoff_factor
        self._delay_seconds = max(0.0, delay_seconds)
        self._session = requests.Session(
            impersonate=impersonate,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "hu-HU,hu;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        )
        self._request_count = 0

    def __enter__(self) -> CurlCffiFetcher:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def fetch_html(self, url: str) -> str:
        if self._request_count > 0 and self._delay_seconds > 0:
            time.sleep(self._delay_seconds)
        self._request_count += 1

        last_error: Exception | None = None
        total_attempts = self._max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                response = self._session.get(url, timeout=self._timeout_seconds)
                if response.status_code in RETRYABLE_STATUS_CODES:
                    raise FetchError(
                        f"Retryable HTTP {response.status_code} when fetching {url}"
                    )
                if response.status_code >= 400:
                    raise NonRetryableStatusError(
                        f"HTTP {response.status_code} when fetching {url}"
                    )
                if not response.encoding or response.encoding.lower() == "iso-8859-1":
                    response.encoding = "utf-8"
                text = response.text
                if not text or not text.strip():
                    raise FetchError(f"Empty HTML body returned from {url}")
                return text
            except NonRetryableStatusError as exc:
                raise FetchError(str(exc)) from exc
            except (RequestException, CurlError, FetchError) as exc:
                last_error = exc
                if attempt >= total_attempts:
                    break
                sleep_time = self._backoff_factor * (2 ** (attempt - 1)) + random.uniform(0.0, 0.2)
                logger.warning(
                    "Attempt %d/%d failed for %s (%s); retrying in %.2fs",
                    attempt,
                    total_attempts,
                    url,
                    exc,
                    sleep_time,
                )
                time.sleep(sleep_time)

        raise FetchError(
            f"Failed to fetch {url} after {total_attempts} attempts: {last_error}"
        ) from last_error

    def close(self) -> None:
        self._session.close()


class NonRetryableStatusError(Exception):
    """Internal marker for 4xx responses that should fail immediately without retry."""


class LocalFixtureFetcher:
    """Offline fixture reader mapping MNB URLs to local HTML files on disk."""

    def __init__(self, fixtures_dir: Path, *, discovery_path: str = "/penzforgalom/szamlacsomagok-koltsegei") -> None:
        self._fixtures_dir = fixtures_dir
        self._discovery_path = discovery_path.rstrip("/")

    def __enter__(self) -> LocalFixtureFetcher:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def fetch_html(self, url: str) -> str:
        parsed = urlparse(url)
        clean_path = parsed.path.rstrip("/")

        if clean_path == self._discovery_path:
            candidate = self._fixtures_dir / "discovery.html"
        else:
            slug = clean_path.rsplit("/", 1)[-1]
            candidate = self._fixtures_dir / f"{slug}.html"
            if not candidate.exists():
                fallback = self._fixtures_dir / "subpage_default.html"
                if fallback.exists():
                    candidate = fallback

        if not candidate.exists():
            raise FetchError(f"Local fixture file not found for {url}: {candidate}")

        return candidate.read_text(encoding="utf-8")

    def close(self) -> None:
        return None
