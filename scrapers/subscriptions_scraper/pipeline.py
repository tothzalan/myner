"""Orchestration pipeline for crawling GeoPriced services and exporting `data/subscriptions.json`."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .fetcher import PageFetcher
from .models import (
    PriceHighlight,
    RegionSelectMode,
    ServiceSubscriptionPrices,
    SubscriptionsDataset,
)
from .parser import DiscoveredService, parse_service_links, parse_service_page

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://geopriced.com"


def scrape_subscriptions(
    fetcher: PageFetcher,
    *,
    base_url: str = DEFAULT_BASE_URL,
    region_filter: RegionSelectMode = "all",
    max_workers: int = 3,
) -> SubscriptionsDataset:
    """Discover all `/service/<slug>` pages on GeoPriced, parse country USD prices, and apply region filter."""
    logger.info("Fetching GeoPriced discovery page: %s", base_url)
    home_html = fetcher.fetch_html(base_url)
    discovered = parse_service_links(home_html, base_url=base_url)
    slugs = [s.slug for s in discovered]
    logger.info("Discovered %d subscription services: %s", len(slugs), slugs)

    def _scrape_one(svc: DiscoveredService) -> ServiceSubscriptionPrices:
        html = fetcher.fetch_html(svc.url)
        parsed = parse_service_page(html, svc)
        if region_filter != "all":
            filtered_prices = parsed.filter_by_region(region_filter)
            eu_prices = [p for p in filtered_prices if p.is_eu_eea]
            cheapest_world = (
                min(filtered_prices, key=lambda p: (p.usd_price, p.rank))
                if filtered_prices
                else None
            )
            cheapest_eu = (
                min(eu_prices, key=lambda p: (p.usd_price, p.rank)) if eu_prices else None
            )
            parsed = parsed.model_copy(
                update={
                    "prices": filtered_prices,
                    "country_count": len(filtered_prices),
                    "eu_eea_count": len(eu_prices),
                    "worldwide_non_eu_count": len(filtered_prices) - len(eu_prices),
                    "cheapest_worldwide": (
                        PriceHighlight(
                            country=cheapest_world.country,
                            country_code=cheapest_world.country_code,
                            region=cheapest_world.region,
                            usd_price=cheapest_world.usd_price,
                            local_price=cheapest_world.local_price,
                        )
                        if cheapest_world
                        else None
                    ),
                    "cheapest_eu_eea": (
                        PriceHighlight(
                            country=cheapest_eu.country,
                            country_code=cheapest_eu.country_code,
                            region=cheapest_eu.region,
                            usd_price=cheapest_eu.usd_price,
                            local_price=cheapest_eu.local_price,
                        )
                        if cheapest_eu
                        else None
                    ),
                }
            )
        logger.info(
            "Scraped %-24s | countries=%2d (EU/EEA=%2d) | cheapest_world=$%.2f (%s) | cheapest_eu_eea=%s",
            parsed.slug,
            parsed.country_count,
            parsed.eu_eea_count,
            parsed.cheapest_worldwide.usd_price if parsed.cheapest_worldwide else 0.0,
            parsed.cheapest_worldwide.country if parsed.cheapest_worldwide else "N/A",
            (
                f"${parsed.cheapest_eu_eea.usd_price:.2f} ({parsed.cheapest_eu_eea.country})"
                if parsed.cheapest_eu_eea
                else "N/A"
            ),
        )
        return parsed

    if max_workers <= 1 or len(discovered) <= 1:
        items = [_scrape_one(s) for s in discovered]
    else:
        with ThreadPoolExecutor(max_workers=min(4, max_workers)) as pool:
            items = list(pool.map(_scrape_one, discovered))

    return SubscriptionsDataset(
        source_url=base_url,
        scraped_at_utc=datetime.now(timezone.utc),
        region_filter=region_filter,
        service_count=len(items),
        services=slugs,
        items=items,
    )


def export_subscriptions_json(dataset: SubscriptionsDataset, output_path: Path) -> Path:
    """Atomically write the validated SubscriptionsDataset to UTF-8 JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(f"{output_path.suffix}.tmp")
    serialized = json.dumps(dataset.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(serialized, encoding="utf-8")
    tmp.replace(output_path)
    logger.info(
        "Exported %d subscription services (%d bytes) to %s",
        dataset.service_count,
        output_path.stat().st_size,
        output_path,
    )
    return output_path
