"""HTML parsers for the MNB discovery page and customer-profile subpages."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from .models import (
    AccountPackageCost,
    CustomerProfileCostPage,
    DiscoveredProfileLink,
    PaymentHabitItem,
    Top20CostDistribution,
)

SUBPAGE_PREFIX = "/penzforgalom/szamlacsomagok-koltsegei/"
IGNORED_EXTENSIONS = (".pdf", ".xls", ".xlsx", ".doc", ".docx", ".csv", ".zip")
REFERENCE_DATE_RE = re.compile(r"\b(20\d{2})\s*[.\-]\s*(\d{2})\s*[.\-]\s*(\d{2})-ra\s+vonatkoz", re.I)


class ParseError(ValueError):
    """Raised when expected MNB HTML structures are missing or malformed."""


def normalize_mnb_subpage_url(href: str, base_url: str) -> tuple[str, str] | None:
    """Resolve and validate an MNB account-package subpage href, returning (canonical_url, slug)."""
    raw = href.strip()
    if not raw or raw.startswith(("#", "javascript:", "mailto:", "tel:")):
        return None

    resolved = urljoin(base_url, raw)
    parsed = urlparse(resolved)

    host = parsed.netloc.lower()
    if host not in {"www.mnb.hu", "mnb.hu"}:
        return None

    clean_path = parsed.path.rstrip("/")
    if not clean_path.startswith(SUBPAGE_PREFIX):
        return None

    slug = clean_path[len(SUBPAGE_PREFIX) :]
    if not slug or "/" in slug:
        return None
    if slug.lower().endswith(IGNORED_EXTENSIONS):
        return None

    canonical = urlunparse(("https", "www.mnb.hu", clean_path, "", "", ""))
    return canonical, slug


def parse_discovery_links(html: str, *, base_url: str) -> list[DiscoveredProfileLink]:
    """Extract deduplicated customer-profile subpage links from `<a class="cb-file">` elements."""
    soup = BeautifulSoup(html, "lxml")
    seen_urls: set[str] = set()
    discovered: list[DiscoveredProfileLink] = []

    for anchor in soup.select("a.cb-file[href]"):
        href_attr = anchor.get("href")
        if not isinstance(href_attr, str):
            continue

        normalized = normalize_mnb_subpage_url(href_attr, base_url)
        if normalized is None:
            continue

        canonical_url, slug = normalized
        if canonical_url in seen_urls:
            continue

        lbl_node = anchor.select_one(".lbl")
        raw_label = (
            lbl_node.get_text(" ", strip=True)
            if lbl_node is not None
            else anchor.get_text(" ", strip=True)
        )
        if not raw_label:
            raw_label = slug

        seen_urls.add(canonical_url)
        discovered.append(
            DiscoveredProfileLink(
                slug=slug,
                url=canonical_url,
                description=raw_label,
            )
        )

    if not discovered:
        raise ParseError(
            f"No `<a class='cb-file'>` subpage links under {SUBPAGE_PREFIX!r} found on {base_url}"
        )

    return discovered


def parse_subpage(html: str, profile_link: DiscoveredProfileLink) -> CustomerProfileCostPage:
    """Parse all cost benchmarks, profile assumptions, and ranked packages from a subpage."""
    soup = BeautifulSoup(html, "lxml")

    title_node = soup.select_one("h1.ttl") or soup.find("h1")
    title = (
        title_node.get_text(" ", strip=True)
        if title_node is not None and title_node.get_text(strip=True)
        else profile_link.description
    )

    page_text = soup.get_text(" ", strip=True)
    ref_match = REFERENCE_DATE_RE.search(page_text)
    reference_date = (
        f"{ref_match.group(1)}-{ref_match.group(2)}-{ref_match.group(3)}"
        if ref_match is not None
        else None
    )

    top_20_dist: Top20CostDistribution | None = None
    packages: list[AccountPackageCost] | None = None
    payment_habits: list[PaymentHabitItem] = []
    baseline_attributes: dict[str, str] = {}

    for table in soup.find_all("table"):
        rows = _extract_table_rows(table)
        if not rows:
            continue

        if top_20_dist is None and _is_cost_distribution_table(rows):
            top_20_dist = _parse_cost_distribution_rows(rows, profile_link.url)
            continue

        if packages is None and _is_packages_table(rows):
            packages = _parse_packages_rows(rows, profile_link.url)
            continue

        if not payment_habits and _is_payment_habits_table(rows):
            payment_habits = _parse_payment_habits_rows(rows)
            continue

        if not baseline_attributes and _is_baseline_attributes_table(rows):
            baseline_attributes = _parse_baseline_attributes_rows(rows)

    if top_20_dist is None:
        raise ParseError(
            f"Missing 'Top 20 Cost Distribution' table on subpage {profile_link.url}"
        )
    if not packages:
        raise ParseError(
            f"Missing or empty 'Bank Account Packages' table on subpage {profile_link.url}"
        )

    return CustomerProfileCostPage(
        slug=profile_link.slug,
        url=profile_link.url,
        title=title,
        description=profile_link.description,
        reference_date=reference_date,
        baseline_attributes=baseline_attributes,
        payment_habits=payment_habits,
        top_20_cost_distribution=top_20_dist,
        packages=packages,
    )


def _extract_table_rows(table: Tag) -> list[list[str]]:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [
            " ".join(cell.get_text(" ", strip=True).split())
            for cell in tr.find_all(["th", "td"])
        ]
        if any(cells):
            rows.append(cells)
    return rows


def _is_cost_distribution_table(rows: list[list[str]]) -> bool:
    row_labels = {r[0].lower() for r in rows if r}
    has_metric_labels = "minimum költség" in row_labels and "maximum költség" in row_labels
    header_joined = " ".join(rows[0]).lower()
    return has_metric_labels or "éves költség forintban" in header_joined


def _parse_cost_distribution_rows(
    rows: list[list[str]], page_url: object
) -> Top20CostDistribution:
    metrics: dict[str, str] = {}
    label_map = {
        "minimum költség": "min_annual_cost_huf",
        "maximum költség": "max_annual_cost_huf",
        "átlag költség": "avg_annual_cost_huf",
        "átlagos költség": "avg_annual_cost_huf",
        "medián költség": "median_annual_cost_huf",
    }

    for row in rows:
        if len(row) < 2:
            continue
        key = row[0].strip().lower().rstrip(":")
        field_name = label_map.get(key)
        if field_name is not None:
            metrics[field_name] = row[1]

    missing = set(label_map.values()) - set(metrics.keys())
    if missing:
        raise ParseError(
            f"Incomplete Top 20 Cost Distribution metrics on {page_url}; missing {sorted(missing)}"
        )

    return Top20CostDistribution(**metrics)


def _is_packages_table(rows: list[list[str]]) -> bool:
    for row in rows[:2]:
        lowered = [c.lower() for c in row]
        if (
            any("bank neve" in c for c in lowered)
            and any("számlacsomag" in c for c in lowered)
            and any("éves fizetett díj" in c or "éves díj" in c for c in lowered)
        ):
            return True
    return False


def _parse_packages_rows(
    rows: list[list[str]], page_url: object
) -> list[AccountPackageCost]:
    header_idx = 0
    for idx, row in enumerate(rows[:2]):
        lowered = [c.lower() for c in row]
        if any("bank neve" in c for c in lowered):
            header_idx = idx
            break

    header = [c.lower() for c in rows[header_idx]]
    bank_col = _find_col_index(header, ("bank neve",), default=1)
    pkg_col = _find_col_index(header, ("számlacsomag",), default=2)
    fee_col = _find_col_index(header, ("éves fizetett díj", "éves díj"), default=3)
    used_cols = {bank_col, pkg_col, fee_col}
    rank_col = next((i for i in range(len(header)) if i not in used_cols), 0)

    required_width = max(rank_col, bank_col, pkg_col, fee_col) + 1
    packages: list[AccountPackageCost] = []

    for row_num, row in enumerate(rows[header_idx + 1 :], start=1):
        if len(row) < required_width:
            raise ParseError(
                f"Malformed package row #{row_num} on {page_url}: expected >= {required_width} cells, got {row!r}"
            )
        packages.append(
            AccountPackageCost(
                rank=row[rank_col],
                bank_name=row[bank_col],
                package_name=row[pkg_col],
                annual_fee_huf=row[fee_col],
            )
        )

    return packages


def _find_col_index(header: list[str], needles: tuple[str, ...], *, default: int) -> int:
    for idx, cell in enumerate(header):
        if any(needle in cell for needle in needles):
            return idx
    return default


def _is_payment_habits_table(rows: list[list[str]]) -> bool:
    header_joined = " ".join(rows[0]).lower()
    return "havi darabszám" in header_joined and "havi érték" in header_joined


def _parse_payment_habits_rows(rows: list[list[str]]) -> list[PaymentHabitItem]:
    habits: list[PaymentHabitItem] = []
    for row in rows[1:]:
        if len(row) < 3 or not row[0]:
            continue
        activity = row[0].rstrip(":").strip()
        count_raw = row[1].strip() or "0"
        value_raw = row[2].strip() or "0"
        if count_raw == "-":
            count_raw = "0"
        if value_raw == "-":
            value_raw = "0"
        habits.append(
            PaymentHabitItem(
                activity=activity,
                monthly_count=count_raw,
                monthly_value_huf=value_raw,
            )
        )
    return habits


def _is_baseline_attributes_table(rows: list[list[str]]) -> bool:
    colon_cells = sum(1 for row in rows for cell in row if ":" in cell)
    return colon_cells >= 2


def _parse_baseline_attributes_rows(rows: list[list[str]]) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for row in rows:
        for cell in row:
            if ":" not in cell:
                continue
            key, val = cell.split(":", 1)
            clean_k = " ".join(key.split()).strip()
            clean_v = " ".join(val.split()).strip()
            if clean_k and clean_v:
                attrs[clean_k] = clean_v
    return attrs
