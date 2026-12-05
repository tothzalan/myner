"""CLI entrypoint for scraping MNB retail bank account package costs."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from mnb_scraper.fetcher import CurlCffiFetcher, FetchError, LocalFixtureFetcher, PageFetcher
from mnb_scraper.parser import ParseError
from mnb_scraper.pipeline import (
    DEFAULT_DISCOVERY_URL,
    export_dataset_json,
    scrape_mnb_account_packages,
)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape MNB retail bank account package cost distributions and tables into UTF-8 JSON."
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_DISCOVERY_URL,
        help=f"MNB discovery page URL (default: {DEFAULT_DISCOVERY_URL})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/mnb_account_packages.json"),
        help="Path for exported UTF-8 JSON dataset (default: data/mnb_account_packages.json)",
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
        default=0.3,
        help="Polite delay in seconds between consecutive HTTP requests (default: 0.3)",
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
        dataset = scrape_mnb_account_packages(fetcher, discovery_url=args.url)
        export_dataset_json(dataset, args.output)
    except (FetchError, ParseError, ValueError) as exc:
        logging.error("Scrape failed: %s", exc)
        return 1
    finally:
        fetcher.close()

    total_packages = sum(len(p.packages) for p in dataset.profiles)
    logging.info(
        "Done: %d customer profiles, %d total bank account package rows -> %s",
        dataset.profile_count,
        total_packages,
        args.output,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
