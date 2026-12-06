"""Global market knowledge base: non-personal benchmarks for bank fees (MNB), mobile tariffs (NMHH),
and subscription prices (GeoPriced).

Disclosed local snapshot data:
Reads pre-scraped UTF-8 JSON snapshots from `MYNER_MARKET_DATA_DIR`, `scrapers/data/` (when present
in a local repo checkout), or `fixtures/market/` (bundled into tests, Docker, and Lambda).
Zero personal user data is ever written to or stored in this repository.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any, Literal, Protocol

from myner.config import BACKEND_DIR, Settings

MobilePreference = Literal["unlimited_data", "unlimited_call", "both"]


class MarketDataStore(Protocol):
    """Read-only interface over the shared market comparison datasets."""

    def bank_packages(self) -> dict[str, Any]:
        ...

    def phone_packages(self) -> dict[str, Any]:
        ...

    def subscriptions(self) -> dict[str, Any]:
        ...


def resolve_market_data_dir(settings: Settings) -> Path:
    """Pick explicit override -> repo `scrapers/data/` if present -> bundled `fixtures/market/`."""
    if settings.market_data_dir is not None:
        return settings.market_data_dir
    repo_scrapers_data = BACKEND_DIR.parent / "scrapers" / "data"
    if (repo_scrapers_data / "mnb_account_packages.json").is_file():
        return repo_scrapers_data
    return settings.fixtures_dir / "market"


@cache
def _read_cached_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Market dataset missing at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


class LocalJsonMarketDataStore:
    """Loads scraped market datasets from local JSON files."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir

    def bank_packages(self) -> dict[str, Any]:
        return _read_cached_json(self.data_dir / "mnb_account_packages.json")

    def phone_packages(self) -> dict[str, Any]:
        return _read_cached_json(self.data_dir / "phone_packages.json")

    def subscriptions(self) -> dict[str, Any]:
        return _read_cached_json(self.data_dir / "subscriptions.json")


def store_for(settings: Settings) -> MarketDataStore:
    return LocalJsonMarketDataStore(resolve_market_data_dir(settings))


# ---------- 1. Bank Account Fees (MNB) ----------


def _select_mnb_profile_slug(
    age: int,
    monthly_net_salary_huf: int,
    monthly_card_spending_huf: int,
) -> tuple[str, str]:
    if age < 26:
        return (
            "palyakezdoknek-szolo-szamlacsomagok-koltsege",
            f"Age {age} (<26) matches MNB young / career-starter account benchmark.",
        )
    if age >= 65:
        return (
            "65-ev-feletti-ugyfelek-koltsege",
            f"Age {age} (>=65) matches MNB senior (65+) account benchmark.",
        )
    if monthly_net_salary_huf >= 1_200_000:
        return (
            "premium-ugyfelek-koltsege",
            f"Monthly net salary ({monthly_net_salary_huf:,} Ft >= 1,200,000 Ft) qualifies for MNB premium profile.",
        )
    if monthly_card_spending_huf <= 10_000:
        return (
            "keszpenzt-hasznalo-ugyfelek-koltsege",
            f"Very low card spending ({monthly_card_spending_huf:,} Ft/mo) matches MNB cash-focused profile.",
        )
    if monthly_card_spending_huf <= 65_000 and monthly_net_salary_huf < 350_000:
        return (
            "bankszamlat-minimalisan-hasznalo-ugyfelek-koltsege",
            f"Modest card spending ({monthly_card_spending_huf:,} Ft/mo) matches MNB minimal-usage profile.",
        )
    card_ratio = monthly_card_spending_huf / monthly_net_salary_huf if monthly_net_salary_huf > 0 else 0.0
    if monthly_card_spending_huf >= 170_000 or (monthly_net_salary_huf >= 480_000 and card_ratio >= 0.35):
        return (
            "digitalis-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege",
            f"Active card spending ({monthly_card_spending_huf:,} Ft/mo) and salary ({monthly_net_salary_huf:,} Ft/mo) "
            "match MNB digital payment habits profile.",
        )
    return (
        "vegyes-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege",
        f"Balanced card spending ({monthly_card_spending_huf:,} Ft/mo) and salary ({monthly_net_salary_huf:,} Ft/mo) "
        "match MNB mixed payment habits profile.",
    )


def source_of(dataset: dict[str, Any]) -> dict[str, Any]:
    """Where a comparison's prices come from and when they were scraped, so an answer can cite them."""
    return {
        "source_url": dataset.get("source_url") or dataset.get("source"),
        "scraped_at": dataset.get("scraped_at_utc") or dataset.get("generated_at_utc"),
    }


def evaluate_bank_fees(
    store: MarketDataStore,
    *,
    age: int,
    monthly_net_salary_huf: int,
    monthly_card_spending_huf: int,
    current_monthly_bank_fee_huf: int = 0,
) -> dict[str, Any]:
    dataset = store.bank_packages()
    slug, reason = _select_mnb_profile_slug(
        age=age,
        monthly_net_salary_huf=monthly_net_salary_huf,
        monthly_card_spending_huf=monthly_card_spending_huf,
    )
    profiles = {p["slug"]: p for p in dataset["profiles"]}
    profile = profiles.get(slug) or dataset["profiles"][0]

    options = [
        {
            "rank": pkg["rank"],
            "bank_name": pkg["bank_name"],
            "package_name": pkg["package_name"],
            "annual_fee_huf": pkg["annual_fee_huf"],
            "monthly_equivalent_huf": round(pkg["annual_fee_huf"] / 12),
        }
        for pkg in profile["packages"][:5]
    ]
    cheapest = options[0]
    current_annual = current_monthly_bank_fee_huf * 12
    annual_savings = max(0, current_annual - cheapest["annual_fee_huf"])

    return {
        **source_of(dataset),
        "matched_profile_slug": profile["slug"],
        "matched_profile_title": profile["title"],
        "profile_match_reason": reason,
        "current_monthly_fee_huf": current_monthly_bank_fee_huf,
        "current_annual_fee_huf": current_annual,
        "monthly_card_spending_huf": monthly_card_spending_huf,
        "cheapest_package": cheapest,
        "top_alternatives": options,
        "market_median_top20_annual_huf": profile["top_20_cost_distribution"]["median_annual_cost_huf"],
        "estimated_annual_savings_huf": annual_savings,
        "estimated_monthly_savings_huf": round(annual_savings / 12),
        "is_overpaying": current_annual > cheapest["annual_fee_huf"],
    }


# ---------- 2. Mobile Tariffs / Phone Bills (NMHH) ----------

_PREFERENCE_TO_PROFILE_ID: dict[str, str] = {
    "unlimited_data": "unlimited_data",
    "unlimited_call": "unlimited_talk",
    "both": "unlimited_both",
}


def _clean_plan(summary: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in summary.items() if k != "rank_in_profile"}


def evaluate_mobile_tariffs(
    store: MarketDataStore,
    *,
    preference: MobilePreference,
    current_monthly_bill_huf: int,
) -> dict[str, Any]:
    target_id = _PREFERENCE_TO_PROFILE_ID[preference]
    dataset = store.phone_packages()
    profile = next((p for p in dataset["profiles"] if p["profile_id"] == target_id), None)
    if profile is None:
        raise ValueError(f"Profile {target_id!r} not found in phone_packages.json")

    benchmarks = profile["benchmarks"]
    cheapest_overall = _clean_plan(benchmarks["cheapest_overall"])
    raw_unthrottled = benchmarks.get("cheapest_unthrottled")
    cheapest_unthrottled = _clean_plan(raw_unthrottled) if raw_unthrottled else None
    per_provider = {prov: _clean_plan(s) for prov, s in benchmarks["cheapest_per_provider"].items()}

    monthly_save_cheapest = max(0, current_monthly_bill_huf - cheapest_overall["avg_monthly_cost_huf"])
    monthly_save_unthrottled = (
        max(0, current_monthly_bill_huf - cheapest_unthrottled["avg_monthly_cost_huf"]) if cheapest_unthrottled else 0
    )

    return {
        **source_of(dataset),
        "preference": preference,
        "matched_profile_id": target_id,
        "profile_description": profile["description"],
        "current_monthly_bill_huf": current_monthly_bill_huf,
        "cheapest_overall": cheapest_overall,
        "cheapest_unthrottled": cheapest_unthrottled,
        "cheapest_per_provider": per_provider,
        "monthly_savings_vs_cheapest_huf": monthly_save_cheapest,
        "annual_savings_vs_cheapest_huf": monthly_save_cheapest * 12,
        "monthly_savings_vs_unthrottled_huf": monthly_save_unthrottled,
        "annual_savings_vs_unthrottled_huf": monthly_save_unthrottled * 12,
        "is_overpaying": current_monthly_bill_huf > cheapest_overall["avg_monthly_cost_huf"],
    }


# ---------- 3. Subscriptions Best EU/EEA Country & Savings (GeoPriced) ----------

_SERVICE_ALIASES: dict[str, str] = {
    "youtube": "youtube-premium",
    "yt": "youtube-premium",
    "ytpremium": "youtube-premium",
    "youtubepremium": "youtube-premium",
    "spotify": "spotify",
    "spotifypremium": "spotify",
    "netflix": "netflix",
    "disney": "disney-plus",
    "disneyplus": "disney-plus",
    "applemusic": "apple-music",
    "chatgpt": "chatgpt-plus",
    "chatgptplus": "chatgpt-plus",
    "openai": "chatgpt-plus",
    "microsoft365": "microsoft-365",
    "office365": "microsoft-365",
    "m365": "microsoft-365",
    "canva": "canva-pro",
    "canvapro": "canva-pro",
    "adobe": "adobe-cc",
    "adobecc": "adobe-cc",
    "creativecloud": "adobe-cc",
    "xbox": "xbox-game-pass",
    "gamepass": "xbox-game-pass",
    "xboxgamepass": "xbox-game-pass",
    "psplus": "ps-plus",
    "playstation": "ps-plus",
    "playstationplus": "ps-plus",
    "nintendo": "nintendo-switch-online",
    "nintendoswitch": "nintendo-switch-online",
    "switchonline": "nintendo-switch-online",
    "nord": "nordvpn",
    "nordvpn": "nordvpn",
    "notion": "notion",
    "claude": "claude-pro",
    "claudepro": "claude-pro",
    "hbomax": "max",
    "hbo": "max",
    "max": "max",
    "duolingo": "duolingo-super",
    "duolingosuper": "duolingo-super",
    "icloud": "icloud-plus",
    "icloudplus": "icloud-plus",
    "googleone": "google-one",
    "hulu": "hulu",
    "gemini": "gemini-advanced",
    "geminiadvanced": "gemini-advanced",
    "perplexity": "perplexity-pro",
    "perplexitypro": "perplexity-pro",
    "grammarly": "grammarly",
    "evernote": "evernote",
    "todoist": "todoist-pro",
    "todoistpro": "todoist-pro",
    "1password": "1password",
    "onepassword": "1password",
}

_HUF_DIGITS_RE = re.compile(r"[\d,]+(?:\.\d+)?")


def _norm_token(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", raw.strip().lower())


def _parse_huf_local(local_price: str | None) -> float | None:
    if not local_price or "ft" not in local_price.lower():
        return None
    match = _HUF_DIGITS_RE.search(local_price)
    return float(match.group(0).replace(",", "")) if match else None


def _match_service(
    query: str,
    items_by_slug: dict[str, dict[str, Any]],
    slug_by_norm_name: dict[str, str],
) -> dict[str, Any] | None:
    slug_candidate = query.strip().lower()
    if slug_candidate in items_by_slug:
        return items_by_slug[slug_candidate]
    norm = _norm_token(query)
    if norm in _SERVICE_ALIASES and _SERVICE_ALIASES[norm] in items_by_slug:
        return items_by_slug[_SERVICE_ALIASES[norm]]
    if norm in slug_by_norm_name:
        return items_by_slug[slug_by_norm_name[norm]]
    for key, item in items_by_slug.items():
        if norm and (norm in _norm_token(key) or norm in _norm_token(item["name"])):
            return item
    return None


def evaluate_eu_subscription_savings(
    store: MarketDataStore,
    *,
    subscriptions: list[str],
) -> dict[str, Any]:
    dataset = store.subscriptions()
    items_by_slug = {item["slug"]: item for item in dataset["items"]}
    slug_by_norm_name = {_norm_token(item["name"]): item["slug"] for item in dataset["items"]}

    matched_items: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    unmatched: list[str] = []

    for raw_name in subscriptions:
        if not raw_name or not raw_name.strip():
            continue
        item = _match_service(raw_name, items_by_slug, slug_by_norm_name)
        if item is None:
            unmatched.append(raw_name.strip())
        elif item["slug"] not in seen_slugs:
            seen_slugs.add(item["slug"])
            matched_items.append(item)

    if not matched_items:
        available = ", ".join(sorted(items_by_slug))
        raise ValueError(f"no subscriptions matched {subscriptions!r}; known services: {available}")

    eu_rows_by_slug: dict[str, dict[str, dict[str, Any]]] = {}
    hu_row_by_slug: dict[str, dict[str, Any]] = {}
    candidate_countries: dict[str, str] = {}

    for item in matched_items:
        slug = item["slug"]
        eu_map: dict[str, dict[str, Any]] = {}
        for row in item["prices"]:
            if row.get("is_eu_eea") and row.get("country_code"):
                code = row["country_code"]
                eu_map[code] = row
                candidate_countries[code] = row["country"]
            if row.get("country_code") == "HU" or row.get("country") == "Hungary":
                hu_row_by_slug[slug] = row
        if slug not in hu_row_by_slug:
            if not eu_map:
                raise ValueError(f"service {slug!r} has no EU/EEA pricing entries")
            sorted_eu = sorted(eu_map.values(), key=lambda r: r["usd_price"])
            hu_row_by_slug[slug] = sorted_eu[len(sorted_eu) // 2]
        eu_rows_by_slug[slug] = eu_map

    full_coverage = [
        code for code in candidate_countries if all(code in eu_rows_by_slug[i["slug"]] for i in matched_items)
    ]
    eval_codes = full_coverage if full_coverage else list(candidate_countries)

    def basket_usd(code: str) -> float:
        return sum(
            float(eu_rows_by_slug[i["slug"]].get(code, hu_row_by_slug[i["slug"]])["usd_price"]) for i in matched_items
        )

    best_code = min(eval_codes, key=lambda c: (basket_usd(c), candidate_countries[c]))
    best_country = candidate_countries[best_code]

    baseline_usd = 0.0
    baseline_huf = 0.0
    usd_with_huf = 0.0
    for item in matched_items:
        hu_row = hu_row_by_slug[item["slug"]]
        usd_val = float(hu_row["usd_price"])
        baseline_usd += usd_val
        parsed_huf = _parse_huf_local(hu_row.get("local_price"))
        if parsed_huf is not None:
            baseline_huf += parsed_huf
            usd_with_huf += usd_val

    huf_per_usd = (baseline_huf / usd_with_huf) if usd_with_huf > 0 else 320.0
    if baseline_huf == 0.0:
        baseline_huf = baseline_usd * huf_per_usd

    breakdown: list[dict[str, Any]] = []
    best_total_usd = 0.0
    for item in matched_items:
        slug = item["slug"]
        hu_row = hu_row_by_slug[slug]
        target_row = eu_rows_by_slug[slug].get(best_code, hu_row)
        hu_usd = float(hu_row["usd_price"])
        target_usd = float(target_row["usd_price"])
        best_total_usd += target_usd
        breakdown.append(
            {
                "service_slug": slug,
                "service_name": item["name"],
                "hungary_monthly_usd": round(hu_usd, 2),
                "hungary_local_price": hu_row.get("local_price"),
                "target_country_monthly_usd": round(target_usd, 2),
                "target_country_local_price": target_row.get("local_price"),
                "monthly_savings_usd": round(max(0.0, hu_usd - target_usd), 2),
            }
        )

    monthly_savings_usd = max(0.0, baseline_usd - best_total_usd)
    annual_savings_usd = monthly_savings_usd * 12

    return {
        **source_of(dataset),
        "best_country": best_country,
        "best_country_code": best_code,
        "region": "EU/EEA",
        "baseline_country": "Hungary",
        "matched_subscriptions": [i["name"] for i in matched_items],
        "unmatched_subscriptions": unmatched,
        "baseline_monthly_total_usd": round(baseline_usd, 2),
        "baseline_monthly_total_huf": round(baseline_huf),
        "best_country_monthly_total_usd": round(best_total_usd, 2),
        "monthly_savings_usd": round(monthly_savings_usd, 2),
        "annual_savings_usd": round(annual_savings_usd, 2),
        "estimated_monthly_savings_huf": round(monthly_savings_usd * huf_per_usd),
        "estimated_annual_savings_huf": round(annual_savings_usd * huf_per_usd),
        "per_service_breakdown": breakdown,
    }
