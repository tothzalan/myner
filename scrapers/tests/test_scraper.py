"""Offline unit and integration tests for the MNB account package scraper."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from mnb_main import main as cli_main
from mnb_scraper.fetcher import CurlCffiFetcher, FetchError
from mnb_scraper.models import Top20CostDistribution, parse_huf_int
from mnb_scraper.parser import ParseError, parse_discovery_links, parse_subpage
from mnb_scraper.pipeline import DEFAULT_DISCOVERY_URL

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestHufCoercionAndModels:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (0, 0),
            ("0", 0),
            ("8 880", 8880),
            ("23\u00a0964", 23964),
            ("128\u202f770", 128770),
            ("427 500 Ft", 427500),
            ("200\u00a0000Ft", 200000),
        ],
    )
    def test_parse_huf_int_valid(self, raw: int | str, expected: int) -> None:
        assert parse_huf_int(raw) == expected

    @pytest.mark.parametrize("invalid", [True, False, "", "abc", "12.5"])
    def test_parse_huf_int_invalid(self, invalid: object) -> None:
        with pytest.raises(ValueError):
            parse_huf_int(invalid)  # type: ignore[arg-type]

    def test_top20_bounds_validation_rejects_inverted_metrics(self) -> None:
        with pytest.raises(ValidationError):
            Top20CostDistribution(
                min_annual_cost_huf=10000,
                max_annual_cost_huf=5000,
                avg_annual_cost_huf=7500,
                median_annual_cost_huf=7500,
            )


class TestDiscoveryAndSubpageParsers:
    def test_parse_discovery_links_filters_and_deduplicates(self) -> None:
        html = (FIXTURES_DIR / "discovery.html").read_text(encoding="utf-8")
        links = parse_discovery_links(html, base_url=DEFAULT_DISCOVERY_URL)

        assert len(links) == 2
        assert links[0].slug == "vegyes-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege"
        assert (
            str(links[0].url)
            == "https://www.mnb.hu/penzforgalom/szamlacsomagok-koltsegei/vegyes-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege"
        )
        assert "Számlájukat vegyesen használók" in links[0].description
        assert links[1].slug == "digitalis-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege"

    def test_parse_discovery_links_raises_when_empty(self) -> None:
        with pytest.raises(ParseError):
            parse_discovery_links("<html><body><p>No links</p></body></html>", base_url=DEFAULT_DISCOVERY_URL)

    def test_parse_subpage_extracts_all_tables_and_entities(self) -> None:
        disc_html = (FIXTURES_DIR / "discovery.html").read_text(encoding="utf-8")
        link = parse_discovery_links(disc_html, base_url=DEFAULT_DISCOVERY_URL)[0]
        sub_html = (FIXTURES_DIR / f"{link.slug}.html").read_text(encoding="utf-8")

        page = parse_subpage(sub_html, link)

        assert page.title == "Vegyes fizetési szokásokkal rendelkező ügyfelek költsége"
        assert page.reference_date == "2026-06-30"
        assert page.baseline_attributes["Életkor"] == "30-65 év közötti"
        assert len(page.payment_habits) == 2
        assert page.payment_habits[0].monthly_count == 2
        assert page.payment_habits[0].monthly_value_huf == 150000

        dist = page.top_20_cost_distribution
        assert dist.min_annual_cost_huf == 8880
        assert dist.max_annual_cost_huf == 29400
        assert dist.avg_annual_cost_huf == 22144
        assert dist.median_annual_cost_huf == 23964

        assert len(page.packages) == 2
        assert page.packages[0].rank == 1
        assert page.packages[0].bank_name == "MBH Bank Nyilvánosan Működő Részvénytársaság"
        assert page.packages[0].package_name == "MBH Fix Nulla"
        assert page.packages[0].annual_fee_huf == 8880
        assert page.packages[1].annual_fee_huf == 10800

    def test_parse_subpage_raises_if_required_table_missing(self) -> None:
        disc_html = (FIXTURES_DIR / "discovery.html").read_text(encoding="utf-8")
        link = parse_discovery_links(disc_html, base_url=DEFAULT_DISCOVERY_URL)[0]
        with pytest.raises(ParseError):
            parse_subpage("<html><body><h1>Broken Page</h1></body></html>", link)


class TestFetcherAndEndToEndCli:
    def test_curl_fetcher_retries_on_503_then_succeeds(self) -> None:
        fetcher = CurlCffiFetcher(max_retries=2, backoff_factor=0.01, delay_seconds=0.0)
        resp_503 = MagicMock(status_code=503, encoding="utf-8", text="Service Unavailable")
        resp_200 = MagicMock(status_code=200, encoding="utf-8", text="<html>OK</html>")
        fetcher._session = MagicMock()
        fetcher._session.get.side_effect = [resp_503, resp_200]

        body = fetcher.fetch_html("https://www.mnb.hu/test")
        assert body == "<html>OK</html>"
        assert fetcher._session.get.call_count == 2

    def test_curl_fetcher_does_not_retry_on_404(self) -> None:
        fetcher = CurlCffiFetcher(max_retries=3, backoff_factor=0.01, delay_seconds=0.0)
        resp_404 = MagicMock(status_code=404, encoding="utf-8", text="Not Found")
        fetcher._session = MagicMock()
        fetcher._session.get.return_value = resp_404

        with pytest.raises(FetchError, match="HTTP 404"):
            fetcher.fetch_html("https://www.mnb.hu/missing")
        assert fetcher._session.get.call_count == 1

    def test_cli_offline_end_to_end_exports_utf8_json(self, tmp_path: Path) -> None:
        out_file = tmp_path / "mnb_out.json"
        exit_code = cli_main(
            [
                "--fixtures-dir",
                str(FIXTURES_DIR),
                "--output",
                str(out_file),
            ]
        )
        assert exit_code == 0
        assert out_file.exists()

        raw_text = out_file.read_text(encoding="utf-8")
        assert "Vegyes fizetési szokásokkal rendelkező ügyfelek költsége" in raw_text
        assert "\\u00f6" not in raw_text

        data = json.loads(raw_text)
        assert data["profile_count"] == 2
        assert data["profiles"][1]["top_20_cost_distribution"]["min_annual_cost_huf"] == 0
        assert data["profiles"][1]["packages"][0]["annual_fee_huf"] == 0
