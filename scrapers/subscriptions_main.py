"""CLI entrypoint for scraping GeoPriced global subscription prices into `data/subscriptions.json`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from subscriptions_scraper.fetcher import (
    CurlCffiFetcher,
    FetchError,
    LocalFixtureFetcher,
    PageFetcher,
)
from subscriptions_scraper.parser import ParseError
from subscriptions_scraper.pipeline import (
    DEFAULT_BASE_URL,
    export_subscriptions_json,
    scrape_subscriptions,
)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Scrape GeoPriced subscription services and country USD prices with "
            "EU/EEA vs Worldwide classification."
        )
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_BASE_URL,
        help=f"GeoPriced discovery URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/subscriptions.json"),
        help="Path for exported UTF-8 JSON dataset (default: data/subscriptions.json)",
    )
    parser.add_argument(
        "--region",
        choices=("all", "eu_eea", "worldwide"),
        default="all",
        help="Filter country rows by region: all (tagged EU/EEA vs Worldwide), eu_eea, or worldwide (default: all)",
    )
    parser.add_argument(
        "--impersonate",
        default="chrome",
        help="curl_cffi browser impersonation target (default: chrome)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Per-request timeout in seconds (default: 20.0)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Maximum retry count on transient HTTP/network failures (default: 3)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Polite delay in seconds between HTTP requests (default: 0.25)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=3,
        help="Max concurrent subpage workers (default: 3)",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="Optional local HTML fixtures directory for offline runs (no network calls)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    fetcher: PageFetcher
    if args.fixtures_dir is not None:
        fetcher = LocalFixtureFetcher(args.fixtures_dir)
    else:
        fetcher = CurlCffiFetcher(
            impersonate=args.impersonate,
            timeout_seconds=args.timeout,
            max_retries=args.retries,
            delay_seconds=args.delay,
        )

    try:
        dataset = scrape_subscriptions(
            fetcher,
            base_url=args.url,
            region_filter=args.region,
            max_workers=args.workers,
        )
        export_subscriptions_json(dataset, args.output)
    except (FetchError, ParseError, ValueError) as exc:
        logging.error("Subscriptions scrape failed: %s", exc)
        return 1
    finally:
        fetcher.close()

    total_rows = sum(item.country_count for item in dataset.items)
    logging.info(
        "Done: %d services, %d country price rows (region=%s) -> %s",
        dataset.service_count,
        total_rows,
        dataset.region_filter,
        args.output,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
