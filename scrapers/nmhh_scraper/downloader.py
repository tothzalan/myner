"""Conditional HTTP downloader with ETag/Last-Modified manifest caching and offline fixture mode."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

from curl_cffi import requests
from curl_cffi.requests.exceptions import CurlError, RequestException

from .config import HttpSettings, ProfileTarget
from .models import ManifestEntry

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
AcquisitionStatus = Literal["downloaded", "not_modified", "fixture", "missing_404"]


class AcquisitionError(RuntimeError):
    """Raised when an NMHH workbook cannot be fetched after retries."""


@dataclass(frozen=True)
class AcquisitionResult:
    target: ProfileTarget
    status: AcquisitionStatus
    local_path: Path | None
    file_sha256: str | None
    etag: str | None = None
    last_modified: str | None = None


class ExcelAcquisitionClient(Protocol):
    def acquire(self, target: ProfileTarget) -> AcquisitionResult: ...

    def close(self) -> None: ...


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ManifestStore:
    """Thread-safe JSON manifest tracking ETag, Last-Modified, and SHA-256 per NMHH URL."""

    def __init__(self, manifest_path: Path) -> None:
        self._path = manifest_path
        self._lock = threading.Lock()
        self._entries: dict[str, ManifestEntry] = self._load()

    def _load(self) -> dict[str, ManifestEntry]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return {url: ManifestEntry.model_validate(entry) for url, entry in raw.items()}
        except Exception as exc:
            logger.warning("Ignoring corrupt manifest %s (%s)", self._path, exc)
            return {}

    def get(self, url: str) -> ManifestEntry | None:
        with self._lock:
            return self._entries.get(url)

    def upsert(self, entry: ManifestEntry) -> None:
        with self._lock:
            self._entries[entry.url] = entry
            self._save_unlocked()

    def _save_unlocked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        payload = {url: item.model_dump(mode="json") for url, item in sorted(self._entries.items())}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self._path)


class HttpConditionalDownloader:
    """Downloads NMHH .xlsx files with ETag / If-Modified-Since caching, rate limits, and retries."""

    def __init__(
        self,
        http_settings: HttpSettings,
        manifest_path: Path,
        *,
        force_refresh: bool = False,
    ) -> None:
        self._settings = http_settings
        self._manifest = ManifestStore(manifest_path)
        self._force_refresh = force_refresh
        self._rate_lock = threading.Lock()
        self._last_request_ts = 0.0
        self._session = requests.Session(
            impersonate="chrome",
            headers={"User-Agent": http_settings.user_agent},
        )

    def _throttle(self) -> None:
        with self._rate_lock:
            now = time.monotonic()
            if self._last_request_ts > 0:
                target_gap = random.uniform(
                    self._settings.min_delay_seconds, self._settings.max_delay_seconds
                )
                elapsed = now - self._last_request_ts
                if elapsed < target_gap:
                    time.sleep(target_gap - elapsed)
            self._last_request_ts = time.monotonic()

    def acquire(self, target: ProfileTarget) -> AcquisitionResult:
        cached = None if self._force_refresh else self._manifest.get(target.url)
        cond_headers: dict[str, str] = {}
        cached_file = Path(cached.local_path) if cached is not None else None

        if cached is not None and cached_file is not None and cached_file.exists():
            if cached.etag:
                cond_headers["If-None-Match"] = cached.etag
            if cached.last_modified:
                cond_headers["If-Modified-Since"] = cached.last_modified

        total_attempts = self._settings.max_retries + 1
        last_err: Exception | None = None

        for attempt in range(1, total_attempts + 1):
            self._throttle()
            try:
                resp = self._session.get(
                    target.url,
                    headers=cond_headers,
                    timeout=self._settings.timeout_seconds,
                )

                if resp.status_code == 304 and cached is not None and cached_file is not None:
                    target.local_cache_path.parent.mkdir(parents=True, exist_ok=True)
                    if cached_file.resolve() != target.local_cache_path.resolve():
                        shutil.copy2(cached_file, target.local_cache_path)
                    logger.info("304 Not Modified for %s (reusing cache)", target.filename)
                    return AcquisitionResult(
                        target=target,
                        status="not_modified",
                        local_path=target.local_cache_path,
                        file_sha256=cached.file_sha256,
                        etag=cached.etag,
                        last_modified=cached.last_modified,
                    )

                if resp.status_code == 404:
                    logger.warning("404 Missing permutation on NMHH: %s", target.url)
                    return AcquisitionResult(
                        target=target,
                        status="missing_404",
                        local_path=None,
                        file_sha256=None,
                    )

                if resp.status_code in RETRYABLE_STATUS:
                    raise AcquisitionError(f"Retryable HTTP {resp.status_code} for {target.url}")

                if resp.status_code >= 400:
                    raise _FatalHttpError(f"HTTP {resp.status_code} for {target.url}")

                content = resp.content
                if not content:
                    raise AcquisitionError(f"Empty response body for {target.url}")

                target.local_cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_file = target.local_cache_path.with_suffix(".xlsx.tmp")
                tmp_file.write_bytes(content)
                tmp_file.replace(target.local_cache_path)

                sha = compute_sha256(target.local_cache_path)
                etag = resp.headers.get("etag")
                last_mod = resp.headers.get("last-modified")

                self._manifest.upsert(
                    ManifestEntry(
                        url=target.url,
                        etag=etag,
                        last_modified=last_mod,
                        file_sha256=sha,
                        local_path=str(target.local_cache_path),
                        updated_at_utc=datetime.now(timezone.utc),
                    )
                )
                return AcquisitionResult(
                    target=target,
                    status="downloaded",
                    local_path=target.local_cache_path,
                    file_sha256=sha,
                    etag=etag,
                    last_modified=last_mod,
                )
            except _FatalHttpError as exc:
                raise AcquisitionError(str(exc)) from exc
            except (RequestException, CurlError, AcquisitionError) as exc:
                last_err = exc
                if attempt >= total_attempts:
                    break
                backoff = self._settings.backoff_factor * (2 ** (attempt - 1)) + random.uniform(
                    0.05, 0.35
                )
                logger.warning(
                    "Attempt %d/%d failed for %s (%s); retrying in %.2fs",
                    attempt,
                    total_attempts,
                    target.url,
                    exc,
                    backoff,
                )
                time.sleep(backoff)

        raise AcquisitionError(
            f"Failed to download {target.url} after {total_attempts} attempts: {last_err}"
        ) from last_err

    def close(self) -> None:
        self._session.close()


class _FatalHttpError(Exception):
    """Non-retryable 4xx HTTP error (excluding 404/408/425/429)."""


class LocalFixtureDownloader:
    """Offline acquisition client reading .xlsx files from a local fixtures directory."""

    def __init__(self, fixtures_dir: Path) -> None:
        self._fixtures_dir = fixtures_dir

    def acquire(self, target: ProfileTarget) -> AcquisitionResult:
        candidate = self._fixtures_dir / target.filename
        if not candidate.exists():
            logger.warning("Local fixture missing for %s (%s)", target.filename, candidate)
            return AcquisitionResult(
                target=target,
                status="missing_404",
                local_path=None,
                file_sha256=None,
            )
        return AcquisitionResult(
            target=target,
            status="fixture",
            local_path=candidate,
            file_sha256=compute_sha256(candidate),
            etag="fixture-etag",
            last_modified=None,
        )

    def close(self) -> None:
        return None
