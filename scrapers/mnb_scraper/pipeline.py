"""Orchestration pipeline for crawling MNB account package costs and exporting JSON."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from .fetcher import PageFetcher
from .models import CustomerProfileCostPage, MnbScrapeDataset
from .parser import parse_discovery_links, parse_subpage

logger = logging.getLogger(__name__)

DEFAULT_DISCOVERY_URL = "https://www.mnb.hu/penzforgalom/szamlacsomagok-koltsegei"


def scrape_mnb_account_packages(
    fetcher: PageFetcher,
    *,
    discovery_url: str = DEFAULT_DISCOVERY_URL,
) -> MnbScrapeDataset:
    """Discover all MNB customer profile subpages, extract cost benchmarks, and validate."""
    logger.info("Fetching MNB discovery page: %s", discovery_url)
    discovery_html = fetcher.fetch_html(discovery_url)
    profile_links = parse_discovery_links(discovery_html, base_url=discovery_url)
    logger.info("Discovered %d customer-profile subpages", len(profile_links))

    profiles: list[CustomerProfileCostPage] = []
    for idx, link in enumerate(profile_links, start=1):
        logger.info("[%d/%d] Scraping profile '%s' (%s)", idx, len(profile_links), link.slug, link.url)
        subpage_html = fetcher.fetch_html(str(link.url))
        profile_page = parse_subpage(subpage_html, link)
        dist = profile_page.top_20_cost_distribution
        logger.info(
            "  -> Extracted %d packages | Top-20 HUF min=%d, median=%d, avg=%d, max=%d",
            len(profile_page.packages),
            dist.min_annual_cost_huf,
            dist.median_annual_cost_huf,
            dist.avg_annual_cost_huf,
            dist.max_annual_cost_huf,
        )
        profiles.append(profile_page)

    return MnbScrapeDataset(
        source_url=discovery_url,
        scraped_at_utc=datetime.now(timezone.utc),
        profile_count=len(profiles),
        profiles=profiles,
    )


def export_dataset_json(dataset: MnbScrapeDataset, output_path: Path) -> Path:
    """Atomically write the validated dataset to a clean, unescaped UTF-8 JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(f"{output_path.suffix}.tmp")

    payload = dataset.model_dump(mode="json")
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    tmp_path.write_text(serialized, encoding="utf-8")
    tmp_path.replace(output_path)
    logger.info(
        "Exported %d profiles (%d bytes) to %s",
        dataset.profile_count,
        output_path.stat().st_size,
        output_path,
    )
    return output_path
