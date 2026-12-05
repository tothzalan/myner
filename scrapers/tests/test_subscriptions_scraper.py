"""Offline unit and CLI integration tests for the GeoPriced subscriptions scraper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from subscriptions_main import main as subs_cli_main
from subscriptions_scraper.parser import DiscoveredService, parse_service_links, parse_service_page
from subscriptions_scraper.regions import classify_region, extract_flag_iso_code, is_eu_eea

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestRegionClassification:
    @pytest.mark.parametrize(
        ("flag", "expected_iso"),
        [
            ("🇭🇺 Hungary", "HU"),
            ("🇳🇬 Nigeria", "NG"),
            ("🇳🇴 Norway", "NO"),
            ("🇺🇸 United States", "US"),
            ("No flag", None),
        ],
    )
    def test_extract_flag_iso_code(self, flag: str, expected_iso: str | None) -> None:
        assert extract_flag_iso_code(flag) == expected_iso

    @pytest.mark.parametrize(
        ("country", "code", "expected_eu_eea", "expected_label"),
        [
            ("Hungary", "HU", True, "EU/EEA"),
            ("Germany", "DE", True, "EU/EEA"),
            ("Czech Republic", "CZ", True, "EU/EEA"),
            ("Norway", "NO", True, "EU/EEA"),  # EEA EFTA
            ("Iceland", "IS", True, "EU/EEA"),  # EEA EFTA
            ("Liechtenstein", "LI", True, "EU/EEA"),  # EEA EFTA
            ("United Kingdom", "GB", False, "Worldwide"),
            ("Switzerland", "CH", False, "Worldwide"),  # EFTA, not EEA
            ("United States", "US", False, "Worldwide"),
            ("Nigeria", "NG", False, "Worldwide"),
            ("Czechia", None, True, "EU/EEA"),  # Name fallback when code is None
        ],
    )
    def test_classify_region_eu_eea_vs_worldwide(
        self, country: str, code: str | None, expected_eu_eea: bool, expected_label: str
    ) -> None:
        assert is_eu_eea(country, code) is expected_eu_eea
        assert classify_region(country, code) == expected_label


class TestGeoPricedParsersAndCli:
    def test_parse_service_links_ignores_compare_and_deduplicates(self) -> None:
        html = (FIXTURES_DIR / "geopriced_home.html").read_text(encoding="utf-8")
        services = parse_service_links(html)
        assert [s.slug for s in services] == ["youtube-premium", "spotify"]
        assert services[0].category == "streaming"

    def test_parse_service_page_strips_badges_and_tags_regions(self) -> None:
        html = (FIXTURES_DIR / "geopriced_spotify.html").read_text(encoding="utf-8")
        svc = DiscoveredService(
            slug="spotify", url="https://geopriced.com/service/spotify", category="streaming"
        )
        parsed = parse_service_page(html, svc)

        assert parsed.name == "Spotify Premium"
        assert parsed.country_count == 5
        assert parsed.eu_eea_count == 2  # Hungary + Norway
        assert parsed.worldwide_non_eu_count == 3  # Nigeria, US, UK

        # Badges "Cheapest" and "You" are stripped cleanly
        assert parsed.prices[0].country == "Nigeria"
        assert parsed.prices[0].usd_price == 1.17
        assert parsed.prices[0].region == "Worldwide"

        assert parsed.prices[1].country == "Hungary"
        assert parsed.prices[1].usd_price == 6.90
        assert parsed.prices[1].region == "EU/EEA"

        assert parsed.prices[2].country == "United States"
        assert parsed.prices[3].country == "Norway"
        assert parsed.prices[3].region == "EU/EEA"

        assert parsed.cheapest_worldwide is not None
        assert parsed.cheapest_worldwide.country == "Nigeria"
        assert parsed.cheapest_eu_eea is not None
        assert parsed.cheapest_eu_eea.country == "Hungary"
        assert parsed.cheapest_eu_eea.usd_price == 6.90

        assert [p.country for p in parsed.filter_by_region("eu_eea")] == ["Hungary", "Norway"]
        assert [p.country for p in parsed.filter_by_region("worldwide")] == [
            "Nigeria",
            "United States",
            "United Kingdom",
        ]

    def test_cli_offline_all_and_eu_eea_filter(self, tmp_path: Path) -> None:
        all_out = tmp_path / "subs_all.json"
        eu_out = tmp_path / "subs_eu.json"

        assert (
            subs_cli_main(
                ["--fixtures-dir", str(FIXTURES_DIR), "--output", str(all_out)]
            )
            == 0
        )
        assert (
            subs_cli_main(
                [
                    "--fixtures-dir",
                    str(FIXTURES_DIR),
                    "--region",
                    "eu_eea",
                    "--output",
                    str(eu_out),
                ]
            )
            == 0
        )

        all_data = json.loads(all_out.read_text(encoding="utf-8"))
        assert all_data["services"] == ["youtube-premium", "spotify"]
        assert all_data["items"][1]["country_count"] == 5

        eu_data = json.loads(eu_out.read_text(encoding="utf-8"))
        assert eu_data["region_filter"] == "eu_eea"
        assert [p["country"] for p in eu_data["items"][1]["prices"]] == ["Hungary", "Norway"]
