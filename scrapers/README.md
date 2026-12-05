# Myner Scrapers — Global Knowledge Base

This folder contains three standalone Python scrapers that populate **Myner's Global Source of Truth**: a shared, non-personal dataset of retail banking fees, mobile phone tariffs, and subscription prices. Myner's AI finance agent queries these validated UTF-8 JSON datasets to spot hidden bank fees, compare telecom bills, and audit recurring subscriptions—without storing any personal user data here.

## Overview

| # | Domain | Entrypoint & Package | Data Source | Default Output |
|---|---|---|---|---|
| **1** | **Banking Fees** | `mnb_main.py` (`mnb_scraper/`) | Magyar Nemzeti Bank (MNB) retail bank account package cost benchmarks (`mnb.hu`) | `data/mnb_account_packages.json` |
| **2** | **Phone Bills** | `nmhh_main.py` (`nmhh_scraper/`) | NMHH Mobile Tariff Comparison (AHK) Excel workbooks (`nmhh.hu/upload/ahk`) | `data/phone_packages.json` |
| **3** | **Subscriptions** | `subscriptions_main.py` (`subscriptions_scraper/`) | GeoPriced regional & global digital subscription pricing (`geopriced.com`) | `data/subscriptions.json` |

All three scrapers share key design principles:
- **Local-first & offline-capable:** Every HTTP client sits behind an interface with a local fixture implementation (`--fixtures-dir tests/fixtures`) so pipelines and tests run offline with zero credentials.
- **Strict validation:** All parsed records are validated with **Pydantic v2** schemas before export.
- **Atomic exports:** Output files are written to `.tmp` files and atomically renamed so downstream readers never see partial JSON.

---

## Setup & Quick Start

Requires **Python 3.10+**.

```bash
cd scrapers
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Run Tests (Offline, One Command)

```bash
pytest
```

### Run Scrapers Offline (Using Bundled Fixtures)

```bash
python mnb_main.py --fixtures-dir tests/fixtures --output /tmp/mnb.json
python nmhh_main.py --fixtures-dir tests/fixtures --output /tmp/phone.json
python subscriptions_main.py --fixtures-dir tests/fixtures --output /tmp/subs.json
```

### Refresh Live Datasets

```bash
python mnb_main.py
python nmhh_main.py
python subscriptions_main.py
```

---

## 1. Banking Fees Scraper (`mnb_scraper`)

Crawls the Hungarian Central Bank's (**MNB**) retail account package cost comparison pages (`https://www.mnb.hu/penzforgalom/szamlacsomagok-koltsegei`) to benchmark annual banking costs across different customer payment profiles (e.g., digital-first vs. mixed cash/card habits).

### How It Works
1. **Discovery (`fetcher.py`, `parser.py`):** Fetches the MNB index page via `curl_cffi` (browser TLS impersonation, retries, and polite request delays) and discovers all customer-profile subpages.
2. **Extraction (`parser.py`):** Parses each profile's baseline attributes (age bracket, net monthly income, SMS alerts, free cash withdrawal declaration), monthly payment habit assumptions, Top-20 cheapest package cost distribution (`min`, `median`, `avg`, `max` annual HUF), and the full ranked table of bank account packages.
3. **Validation & Export (`models.py`, `pipeline.py`):** Normalizes Hungarian space/currency-formatted integers (e.g. `"427 500 Ft"` → `427500`), verifies distribution bounds (`min <= avg/median <= max`) and rank ordering, and writes `data/mnb_account_packages.json`.

### CLI Usage & Options

```bash
python mnb_main.py [OPTIONS]
```

| Flag | Default | Description |
|---|---|---|
| `--url` | `https://www.mnb.hu/penzforgalom/szamlacsomagok-koltsegei` | MNB discovery index URL |
| `--output` | `data/mnb_account_packages.json` | Destination UTF-8 JSON file |
| `--impersonate` | `chrome` | `curl_cffi` browser impersonation target |
| `--timeout` | `20.0` | Per-request HTTP timeout in seconds |
| `--retries` | `3` | Max retries on transient HTTP/network errors |
| `--delay` | `0.3` | Polite delay (seconds) between requests |
| `--fixtures-dir` | `None` | Run offline using local HTML files from a directory |
| `--verbose` | `False` | Enable debug logging |

### Output Schema (`MnbScrapeDataset`)
- `source_url`, `scraped_at_utc`, `profile_count`
- `profiles[]` (`CustomerProfileCostPage`):
  - `slug`, `url`, `title`, `description`, `reference_date`
  - `baseline_attributes`: key-value profile assumptions
  - `payment_habits[]`: `{ activity, monthly_count, monthly_value_huf }`
  - `top_20_cost_distribution`: `{ min_annual_cost_huf, max_annual_cost_huf, avg_annual_cost_huf, median_annual_cost_huf }`
  - `packages[]`: `{ rank, bank_name, package_name, annual_fee_huf }`

---

## 2. Phone Bills / Mobile Tariffs Scraper (`nmhh_scraper`)

Downloads and parses official mobile tariff comparison Excel workbooks (`.xlsx`) published by Hungary's telecom regulator (**NMHH** — *Ár- és Hírközlési Kalkulátor*) across `(voice, sms, data)` usage buckets, extracting structured plan caveats and overage-safe market benchmarks for **One**, **Yettel**, and **Telekom**.

### How It Works
1. **Configuration (`config.yaml`, `config.py`):** Defines usage dimensions (`voice: [15, 50, 150, 350, 1000]`, `sms: [5, 15, 25, 200]`, `data: [0, 5, 15, 30, 999]` where `999` = unlimited) and three priority presets (`core_3`):
   - `unlimited_talk` (`1000` min, `5` SMS, `0` GB)
   - `unlimited_data` (`15` min, `5` SMS, `999` / unlimited GB)
   - `unlimited_both` (`1000` min, `5` SMS, `999` / unlimited GB)
2. **Conditional Acquisition (`downloader.py`):** Downloads `.xlsx` sheets into `data/raw/<YYYY-MM>/` using `ETag` and `Last-Modified` headers tracked in `data/nmhh_manifest.json` so unchanged files are not re-downloaded unless `--force` is passed.
3. **Workbook Parsing & Caveat Extraction (`parser.py`):** Reads `openpyxl` workbooks and extracts structured flags from free-text notes (`speed_cap_mbps`, `is_unlimited_voice`, `is_on_net_unlimited_only`, `app_only`, `no_overage_allowed`, `has_promo_discount`, `caveat_badges`).
4. **QA & Benchmarking (`qa.py`, `orchestrator.py`):** Verifies minimum row counts, positive prices, and presence of all expected providers (`One`, `Yettel`, `Telekom`). Computes `cheapest_overall`, `cheapest_unthrottled` (no speed cap), `cheapest_per_provider`, `market_median_top5_huf`, and `qualifying_median_huf`.

### CLI Usage & Options

```bash
# Default: sync the 3 core usage profiles
python nmhh_main.py

# Sync all 100 (5 x 4 x 5) voice/SMS/data combinations
python nmhh_main.py --mode full_100
```

| Flag | Default | Description |
|---|---|---|
| `--config` | `./config.yaml` | Path to YAML configuration file |
| `--mode` | `core_3` | `core_3` (3 benchmark profiles) or `full_100` (all 100 combinations) |
| `--sms-bucket` | `None` (`5`) | Override SMS bucket (`5`, `15`, `25`, `200`) for `core_3` presets |
| `--output` | `data/phone_packages.json` | Destination UTF-8 JSON file |
| `--fixtures-dir` | `None` | Offline mode: read `.xlsx` files from local directory |
| `--force` | `False` | Ignore `ETag` / `Last-Modified` cache and re-download |
| `--verbose` | `False` | Enable debug logging |

### Output Schema (`PhonePackagesDataset`)
- `source`, `run_mode`, `generated_at_utc`, `profile_count`, `missing_urls`, `total_tariffs`
- `profiles[]` (`ProfileSnapshot`):
  - `profile_id`, `preset_name`, `description`, `voice_minutes`, `sms_count`, `data_gb`, `is_unlimited_data_profile`
  - `source_url`, `local_file`, `file_sha256`, `etag`, `last_modified`, `scraped_at_utc`, `tariff_count`
  - `benchmarks`: `{ cheapest_overall, cheapest_unthrottled, cheapest_per_provider, market_median_top5_huf, qualifying_median_huf }`
  - `tariffs[]`: full `TariffRecord` rows with monthly HUF cost, domestic/EU data allowances, and structured caveat flags

---

## 3. Subscriptions Scraper (`subscriptions_scraper`)

Scrapes digital subscription services (e.g., YouTube Premium, Spotify, Netflix, ChatGPT Plus, Claude Pro, iCloud+) from **GeoPriced** (`https://geopriced.com`), capturing country-by-country monthly USD and local-currency prices and classifying every country into **EU/EEA** (27 EU member states + Iceland, Liechtenstein, Norway) vs. **Worldwide**.

### How It Works
1. **Service Discovery (`parser.py`):** Parses `/service/<slug>` cards and categories from the GeoPriced home page.
2. **Concurrent Subpage Scraping (`pipeline.py`, `fetcher.py`):** Fetches service pages concurrently (up to `--workers` threads with polite delays) and extracts country rows (`rank`, `country`, ISO-2 `country_code` parsed from flag emojis/names, `usd_price`, `billing_period`, `local_price`).
3. **Region Tagging & Highlights (`regions.py`, `models.py`):** Tags each row with `is_eu_eea` and `region` (`"EU/EEA"` or `"Worldwide"`), computes `cheapest_worldwide` and `cheapest_eu_eea` highlights per service, applies optional `--region` filtering, and exports `data/subscriptions.json`.

### CLI Usage & Options

```bash
# Scrape all services with both EU/EEA and Worldwide prices tagged
python subscriptions_main.py

# Export only EU/EEA country pricing rows
python subscriptions_main.py --region eu_eea
```

| Flag | Default | Description |
|---|---|---|
| `--url` | `https://geopriced.com` | GeoPriced discovery home URL |
| `--output` | `data/subscriptions.json` | Destination UTF-8 JSON file |
| `--region` | `all` | Filter country rows: `all`, `eu_eea`, or `worldwide` |
| `--workers` | `3` | Max concurrent subpage fetch workers |
| `--impersonate` | `chrome` | `curl_cffi` browser impersonation target |
| `--timeout` | `20.0` | Per-request HTTP timeout in seconds |
| `--retries` | `3` | Max retries on transient HTTP/network errors |
| `--delay` | `0.25` | Polite delay (seconds) between HTTP requests |
| `--fixtures-dir` | `None` | Run offline using local HTML fixtures |
| `--verbose` | `False` | Enable debug logging |

### Output Schema (`SubscriptionsDataset`)
- `source_url`, `scraped_at_utc`, `region_filter`, `service_count`, `services[]`
- `items[]` (`ServiceSubscriptionPrices`):
  - `slug`, `name`, `category`, `url`
  - `country_count`, `eu_eea_count`, `worldwide_non_eu_count`
  - `cheapest_worldwide`, `cheapest_eu_eea` (`PriceHighlight`)
  - `prices[]`: `{ rank, country, country_code, region, is_eu_eea, usd_price, billing_period, local_price }`

---

## Directory Layout & Disclosed Offline Fixtures

```text
scrapers/
├── config.yaml                  # NMHH dimensions, presets, HTTP & path settings
├── mnb_main.py                  # CLI entrypoint: MNB banking fees
├── nmhh_main.py                 # CLI entrypoint: NMHH phone bills / mobile tariffs
├── subscriptions_main.py        # CLI entrypoint: GeoPriced subscriptions
├── mnb_scraper/                 # Fetcher, HTML parser, Pydantic models, pipeline
├── nmhh_scraper/                # Config, conditional HTTP downloader, XLSX parser, QA, orchestrator
├── subscriptions_scraper/       # Fetcher, HTML parser, EU/EEA region classifier, models, pipeline
├── data/                        # Exported JSON datasets & cached raw NMHH workbooks
│   ├── mnb_account_packages.json
│   ├── phone_packages.json
│   ├── subscriptions.json
│   ├── nmhh_manifest.json       # ETag / Last-Modified cache state for NMHH XLSX files
│   └── raw/                     # Downloaded monthly NMHH .xlsx snapshots
└── tests/
    ├── fixtures/                # Offline HTML & XLSX snapshots for deterministic local runs/tests
    ├── test_scraper.py
    ├── test_nmhh_scraper.py
    └── test_subscriptions_scraper.py
```

### Offline Fixtures & Cached Snapshots Disclosure
- **`tests/fixtures/`** contains static HTML and `.xlsx` snapshots (`discovery.html`, two MNB profile pages, three NMHH `ahk_*.xlsx` workbooks, and `geopriced_*.html` pages) used by `pytest` and `--fixtures-dir` offline runs so local development and CI require zero external network calls.
- **`data/*.json`** holds pre-exported snapshots from live runs so the backend and demo can read realistic market data immediately on a fresh checkout without waiting on external websites.
