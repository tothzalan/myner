"""HTML parsers for discovering GeoPriced services and extracting `tr[data-slot='table-row']` prices."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .models import CountrySubscriptionPrice, PriceHighlight, ServiceSubscriptionPrices
from .regions import classify_region, extract_flag_iso_code, is_eu_eea

USD_PRICE_RE = re.compile(r"\$\s*([\d,]+(?:\.\d+)?)\s*(?:/\s*([a-zA-Z]+))?")
TITLE_SUFFIX_RE = re.compile(r"\s+prices\s+by\s+country.*$", re.IGNORECASE)


class ParseError(ValueError):
    """Raised when expected GeoPriced DOM elements are missing or unparseable."""


@dataclass(frozen=True)
class DiscoveredService:
    slug: str
    url: str
    category: str | None = None


def parse_service_links(html: str, *, base_url: str = "https://geopriced.com") -> list[DiscoveredService]:
    """Extract deduplicated `<a href='/service/<slug>'>` links, ignoring `/service-compare/...`."""
    soup = BeautifulSoup(html, "lxml")
    seen_slugs: set[str] = set()
    services: list[DiscoveredService] = []

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        parsed = urlparse(urljoin(base_url, href))
        clean_path = parsed.path.rstrip("/")

        if not clean_path.startswith("/service/"):
            continue

        slug = clean_path[len("/service/") :].strip()
        if not slug or "/" in slug or slug in seen_slugs:
            continue

        category_badge = anchor.select_one('[data-slot="badge"]')
        category = (
            " ".join(category_badge.get_text(" ", strip=True).split())
            if category_badge is not None and category_badge.get_text(strip=True)
            else None
        )

        seen_slugs.add(slug)
        canonical_url = f"https://geopriced.com/service/{slug}"
        services.append(DiscoveredService(slug=slug, url=canonical_url, category=category))

    if not services:
        raise ParseError(f"No `<a href='/service/...'>` links found on {base_url}")

    return services


def parse_service_page(
    html: str,
    service: DiscoveredService,
) -> ServiceSubscriptionPrices:
    """Parse `tr[data-slot='table-row']` rows into structured country prices with EU/EEA flags."""
    soup = BeautifulSoup(html, "lxml")
    name = _extract_service_name(soup, service.slug)

    rows = soup.select('tr[data-slot="table-row"]')
    if not rows:
        raise ParseError(f"No `tr[data-slot='table-row']` elements found on {service.url}")

    col_indices = _resolve_column_indices(rows)
    prices: list[CountrySubscriptionPrice] = []

    for tr in rows:
        tds = tr.find_all("td")
        if not tds:
            # Skip `<th>` header row
            continue

        required_len = max(col_indices["country"], col_indices["usd"]) + 1
        if len(tds) < required_len:
            raise ParseError(
                f"Row on {service.url} has {len(tds)} cells, expected >= {required_len}"
            )

        rank = _extract_rank(tds, col_indices.get("rank"), default_rank=len(prices) + 1)
        country_name, country_code = _extract_country(tds[col_indices["country"]], service.url)
        usd_price, billing_period = _extract_usd_price(tds[col_indices["usd"]], service.url)

        local_idx = col_indices.get("local")
        local_price = (
            " ".join(tds[local_idx].get_text(" ", strip=True).split()) or None
            if local_idx is not None and local_idx < len(tds)
            else None
        )

        eu_eea_flag = is_eu_eea(country_name, country_code)
        region = classify_region(country_name, country_code)

        prices.append(
            CountrySubscriptionPrice(
                rank=rank,
                country=country_name,
                country_code=country_code,
                region=region,
                is_eu_eea=eu_eea_flag,
                usd_price=usd_price,
                billing_period=billing_period,
                local_price=local_price,
            )
        )

    if not prices:
        raise ParseError(f"Zero country price rows extracted from {service.url}")

    eu_prices = [p for p in prices if p.is_eu_eea]
    cheapest_world = min(prices, key=lambda p: (p.usd_price, p.rank))
    cheapest_eu = min(eu_prices, key=lambda p: (p.usd_price, p.rank)) if eu_prices else None

    return ServiceSubscriptionPrices(
        slug=service.slug,
        name=name,
        category=service.category,
        url=service.url,
        country_count=len(prices),
        eu_eea_count=len(eu_prices),
        worldwide_non_eu_count=len(prices) - len(eu_prices),
        cheapest_worldwide=_to_highlight(cheapest_world),
        cheapest_eu_eea=_to_highlight(cheapest_eu) if cheapest_eu else None,
        prices=prices,
    )


def _extract_service_name(soup: BeautifulSoup, fallback_slug: str) -> str:
    h1 = soup.find("h1")
    if h1 is not None:
        raw = " ".join(h1.get_text(" ", strip=True).split())
        cleaned = TITLE_SUFFIX_RE.sub("", raw).strip()
        if cleaned:
            return cleaned
    return fallback_slug.replace("-", " ").title()


def _resolve_column_indices(rows: list[Tag]) -> dict[str, int]:
    """Map column positions dynamically from `<th>` headers (`#`, `Country`, `Local Price`, `USD Price`)."""
    for tr in rows[:2]:
        ths = tr.find_all("th")
        if not ths:
            continue
        headers = [" ".join(th.get_text(" ", strip=True).split()).lower() for th in ths]
        mapping: dict[str, int] = {}
        for idx, text in enumerate(headers):
            if text == "#" or "rank" in text:
                mapping["rank"] = idx
            elif "country" in text:
                mapping["country"] = idx
            elif "local" in text:
                mapping["local"] = idx
            elif "usd" in text:
                mapping["usd"] = idx
        if "country" in mapping and "usd" in mapping:
            return mapping

    # Fallback: 5-col table (`#`, `Country`, `Local Price`, `USD Price`, `vs Cheapest`)
    # or 3-col table (`Country`, `Local Price`, `USD Price`)
    first_data_tds = next((tr.find_all("td") for tr in rows if tr.find_all("td")), [])
    if len(first_data_tds) >= 4:
        return {"rank": 0, "country": 1, "local": 2, "usd": 3}
    return {"country": 0, "local": 1, "usd": 2}


def _extract_rank(tds: list[Tag], rank_idx: int | None, *, default_rank: int) -> int:
    if rank_idx is None or rank_idx >= len(tds):
        return default_rank
    raw = tds[rank_idx].get_text(strip=True)
    return int(raw) if raw.isdigit() and int(raw) >= 1 else default_rank


def _extract_country(cell: Tag, page_url: str) -> tuple[str, str | None]:
    raw_full = cell.get_text(" ", strip=True)
    iso_code = extract_flag_iso_code(raw_full)

    # Prefer `<span class="font-medium">` which holds the clean country name without badges ("Cheapest", "You")
    name_span = cell.select_one("span.font-medium")
    if name_span is not None and name_span.get_text(strip=True):
        clean_name = " ".join(name_span.get_text(" ", strip=True).split())
        return clean_name, iso_code

    # Fallback: strip badge elements and Unicode flag regional indicators
    parts: list[str] = []
    for child in cell.descendants:
        if isinstance(child, Tag) and child.get("data-slot") == "badge":
            continue
        if isinstance(child, str):
            parent = child.parent
            if isinstance(parent, Tag) and parent.get("data-slot") == "badge":
                continue
            parts.append(child)

    joined = "".join(ch for ch in " ".join(parts) if not (0x1F1E6 <= ord(ch) <= 0x1F1FF))
    clean_name = " ".join(joined.split()).strip()
    if not clean_name:
        raise ParseError(f"Empty country cell on {page_url}")
    return clean_name, iso_code


def _extract_usd_price(cell: Tag, page_url: str) -> tuple[float, str]:
    raw = " ".join(cell.get_text(" ", strip=True).split())
    match = USD_PRICE_RE.search(raw)
    if match is None:
        raise ParseError(f"Could not parse USD price from {raw!r} on {page_url}")

    amount_str = match.group(1).replace(",", "")
    period = (match.group(2) or "mo").lower()
    return round(float(amount_str), 2), period


def _to_highlight(item: CountrySubscriptionPrice) -> PriceHighlight:
    return PriceHighlight(
        country=item.country,
        country_code=item.country_code,
        region=item.region,
        usd_price=item.usd_price,
        local_price=item.local_price,
    )
