"""CLI entrypoint for scraping NMHH mobile tariff Excel sheets into `data/phone_packages.json`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from nmhh_scraper.config import load_config
from nmhh_scraper.downloader import AcquisitionError
from nmhh_scraper.orchestrator import run_nmhh_sync
from nmhh_scraper.parser import ExcelParseError
from nmhh_scraper.qa import QaValidationError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape NMHH mobile tariff Excel workbooks into a structured UTF-8 JSON file."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config.yaml (default: ./config.yaml if present)",
    )
    parser.add_argument(
        "--mode",
        choices=("core_3", "full_100"),
        default="core_3",
        help="Scrape the 3 priority benchmark profiles or all 100 combinations (default: core_3)",
    )
    parser.add_argument(
        "--sms-bucket",
        type=int,
        choices=(5, 15, 25, 200),
        default=None,
        help="Optional SMS bucket override for core_3 presets (default: 5 from config.yaml)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output UTF-8 JSON path (default: data/phone_packages.json)",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="Offline mode: read .xlsx files from local fixtures directory instead of HTTP",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass ETag / Last-Modified conditional cache and re-download",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        config = load_config(args.config)
        run_nmhh_sync(
            config,
            mode=args.mode,
            sms_override=args.sms_bucket,
            force_refresh=args.force,
            fixtures_dir=args.fixtures_dir,
            json_output_path=args.output,
        )
        return 0
    except (AcquisitionError, ExcelParseError, QaValidationError, ValueError, RuntimeError) as exc:
        logging.error("NMHH scrape failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
