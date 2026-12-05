"""Unit, golden-fixture, QA, downloader, and JSON export tests for the NMHH scraper."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from nmhh_main import main as nmhh_cli_main
from nmhh_scraper.config import HttpSettings, NmhhConfig, generate_profile_targets, load_config
from nmhh_scraper.downloader import HttpConditionalDownloader
from nmhh_scraper.orchestrator import compute_market_benchmarks
from nmhh_scraper.parser import parse_nmhh_workbook
from nmhh_scraper.qa import QaValidationError, validate_profile_tariffs

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_XLSX = FIXTURES_DIR / "ahk_1000_5_999_0_0.xlsx"


class TestConfigAndUrlGenerator:
    def test_parameter_space_counts(self) -> None:
        config = load_config(Path("config.yaml"))
        core = generate_profile_targets(config, mode="core_3", snapshot_month="2026-12")
        full = generate_profile_targets(config, mode="full_100", snapshot_month="2026-12")

        assert len(core) == 3
        assert len(full) == 100
        assert {t.profile_id for t in core} == {
            "unlimited_talk",
            "unlimited_data",
            "unlimited_both",
        }
        both = next(t for t in core if t.profile_id == "unlimited_both")
        assert both.url == "https://nmhh.hu/upload/ahk/ahk_1000_5_999_0_0.xlsx"
        assert str(both.local_cache_path).endswith("2026-12/ahk_1000_5_999_0_0.xlsx")

    def test_sms_bucket_toggle(self) -> None:
        config = NmhhConfig()
        toggled = generate_profile_targets(config, mode="core_3", sms_override=200)
        assert all(t.sms == 200 for t in toggled)
        assert toggled[2].url.endswith("/ahk_1000_200_999_0_0.xlsx")


class TestGoldenWorkbookParserAndCaveats:
    def test_golden_sheet_row_count_and_exact_assertions(self) -> None:
        tariffs = parse_nmhh_workbook(GOLDEN_XLSX)

        # Task 6.1 assertion 1: Exact row count (17 tariffs)
        assert len(tariffs) == 17

        # Task 6.1 assertion 2: Excel Row 2 (index 0) -> One Tarifa L
        row2 = tariffs[0]
        assert row2.provider == "One"
        assert row2.plan_name == "Tarifa L"
        assert row2.avg_monthly_cost_huf == 12343
        assert row2.is_unlimited_data is True
        assert row2.domestic_data_gb is None
        assert row2.eu_data_gb == 51.0
        assert row2.speed_cap_mbps == 5
        assert row2.is_unlimited_voice is True

        # Task 6.1 assertion 3: Excel Row 15 (index 13) -> One Tarifa Z ("nincs" minutes)
        row15 = tariffs[13]
        assert row15.provider == "One"
        assert row15.plan_name == "Tarifa Z"
        assert row15.avg_monthly_cost_huf == 33268
        assert row15.is_unlimited_voice is False
        assert row15.speed_cap_mbps == 5

    def test_caveat_distinctions_on_net_app_only_and_perks(self) -> None:
        tariffs = parse_nmhh_workbook(GOLDEN_XLSX)

        yepp = next(t for t in tariffs if "Yepp" in t.plan_name)
        assert yepp.app_only is True
        assert yepp.no_overage_allowed is True
        assert "App-only plan" in yepp.caveat_badges

        mobil_m = next(t for t in tariffs if t.plan_name == "Mobil M 2026 + Net L 2026")
        assert mobil_m.is_unlimited_voice is False
        assert mobil_m.is_on_net_unlimited_only is True

        prime_xxl = next(t for t in tariffs if "Prime XXL" in t.plan_name)
        assert prime_xxl.has_promo_discount is True
        assert "HBO Max" in prime_xxl.has_extras
        assert "Netpajzs" in prime_xxl.has_extras


class TestQaBenchmarksAndCliExport:
    def test_qa_detects_missing_provider(self) -> None:
        tariffs = [t for t in parse_nmhh_workbook(GOLDEN_XLSX) if t.provider != "Yettel"]
        with pytest.raises(QaValidationError, match="Yettel"):
            validate_profile_tariffs("unlimited_both", tariffs)

    def test_overage_safe_benchmarks(self) -> None:
        tariffs = parse_nmhh_workbook(GOLDEN_XLSX)
        benchmarks = compute_market_benchmarks(tariffs, voice_bucket=1000, data_bucket=999)

        assert benchmarks.cheapest_overall.avg_monthly_cost_huf == 12343
        assert benchmarks.cheapest_unthrottled is not None
        assert benchmarks.cheapest_unthrottled.plan_name == "Tarifa XL"
        assert benchmarks.cheapest_unthrottled.avg_monthly_cost_huf == 16343
        assert set(benchmarks.cheapest_per_provider.keys()) == {"One", "Yettel", "Telekom"}
        assert benchmarks.market_median_top5_huf == 16343

    def test_conditional_downloader_handles_304_and_404(self, tmp_path: Path) -> None:
        settings = HttpSettings(min_delay_seconds=0.0, max_delay_seconds=0.0, backoff_factor=0.01)
        manifest_path = tmp_path / "manifest.json"
        dl = HttpConditionalDownloader(settings, manifest_path)

        config = NmhhConfig()
        targets = generate_profile_targets(config, mode="core_3", snapshot_month="2026-12")
        target_ok = targets[0].model_copy(
            update={"local_cache_path": tmp_path / "raw/2026-12" / targets[0].filename}
        )
        target_404 = targets[1].model_copy(
            update={"local_cache_path": tmp_path / "raw/2026-12" / targets[1].filename}
        )

        xlsx_bytes = GOLDEN_XLSX.read_bytes()
        resp_200 = MagicMock(
            status_code=200,
            content=xlsx_bytes,
            headers={"etag": '"abc-123"', "last-modified": "Mon, 07 Sep 2026 06:29:31 GMT"},
        )
        resp_304 = MagicMock(status_code=304, content=b"", headers={})
        resp_404 = MagicMock(status_code=404, content=b"", headers={})

        dl._session = MagicMock()
        dl._session.get.side_effect = [resp_200, resp_304, resp_404]

        first = dl.acquire(target_ok)
        assert first.status == "downloaded"
        assert first.etag == '"abc-123"'

        second = dl.acquire(target_ok)
        assert second.status == "not_modified"
        sent_headers = dl._session.get.call_args_list[1].kwargs["headers"]
        assert sent_headers["If-None-Match"] == '"abc-123"'

        missing = dl.acquire(target_404)
        assert missing.status == "missing_404"
        assert missing.local_path is None

    def test_cli_offline_exports_phone_packages_json(self, tmp_path: Path) -> None:
        json_file = tmp_path / "phone_packages.json"
        rc = nmhh_cli_main(
            [
                "--mode",
                "core_3",
                "--fixtures-dir",
                str(FIXTURES_DIR),
                "--output",
                str(json_file),
            ]
        )
        assert rc == 0
        assert json_file.exists()

        exported = json.loads(json_file.read_text(encoding="utf-8"))
        assert exported["profile_count"] == 3
        assert exported["total_tariffs"] == 56
        assert {p["profile_id"] for p in exported["profiles"]} == {
            "unlimited_talk",
            "unlimited_data",
            "unlimited_both",
        }
