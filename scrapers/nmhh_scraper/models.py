"""Pydantic v2 schemas for NMHH mobile tariffs, profile benchmarks, and JSON export."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class TariffRecord(BaseModel):
    """Normalized tariff row parsed from an NMHH AHK Excel sheet with structured caveats."""

    model_config = ConfigDict(frozen=True)

    rank_in_profile: int = Field(ge=1)
    provider: str = Field(min_length=1)
    plan_name: str = Field(min_length=1)
    avg_monthly_cost_huf: int = Field(ge=0)
    domestic_data_gb: int | None = Field(default=None, ge=0)
    is_unlimited_data: bool
    eu_data_gb: float | None = Field(default=None, ge=0.0)
    voice_sms_raw: str | None = None
    other_info_raw: str | None = None

    # Structured caveat & feature flags extracted from columns F & G
    speed_cap_mbps: int | None = Field(default=None, ge=1)
    is_unlimited_voice: bool = False
    is_on_net_unlimited_only: bool = False
    app_only: bool = False
    no_overage_allowed: bool = False
    has_promo_discount: bool = False
    has_extras: list[str] = Field(default_factory=list)
    caveat_badges: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_unlimited_data_consistency(self) -> TariffRecord:
        if self.is_unlimited_data and self.domestic_data_gb is not None:
            raise ValueError("domestic_data_gb must be None when is_unlimited_data is True")
        return self


class TariffSummary(BaseModel):
    """Compact summary of a benchmark tariff plan."""

    model_config = ConfigDict(frozen=True)

    rank_in_profile: int
    provider: str
    plan_name: str
    avg_monthly_cost_huf: int
    speed_cap_mbps: int | None = None
    app_only: bool = False
    caveat_badges: list[str] = Field(default_factory=list)


class MarketBenchmarks(BaseModel):
    """Market price benchmarks for a usage profile, avoiding overage distortion."""

    model_config = ConfigDict(frozen=True)

    cheapest_overall: TariffSummary
    cheapest_unthrottled: TariffSummary | None = None
    cheapest_per_provider: dict[str, TariffSummary]
    market_median_top5_huf: int = Field(ge=0)
    qualifying_median_huf: int = Field(ge=0)


class ProfileSnapshot(BaseModel):
    """Full parsed & benchmarked tariff snapshot for one (voice, sms, data) combination."""

    model_config = ConfigDict(frozen=True)

    profile_id: str
    preset_name: str | None = None
    description: str = ""
    voice_minutes: int
    sms_count: int
    data_gb: int
    is_unlimited_data_profile: bool
    source_url: HttpUrl
    local_file: str
    file_sha256: str
    etag: str | None = None
    last_modified: str | None = None
    scraped_at_utc: datetime
    tariff_count: int = Field(ge=1)
    benchmarks: MarketBenchmarks
    tariffs: list[TariffRecord] = Field(min_length=1)


class PhonePackagesDataset(BaseModel):
    """Top-level JSON export schema written to `data/phone_packages.json`."""

    model_config = ConfigDict(frozen=True)

    source: str = "NMHH Mobile Tariff Comparison (AHK)"
    run_mode: Literal["core_3", "full_100"]
    generated_at_utc: datetime
    profile_count: int = Field(ge=1)
    missing_urls: list[str] = Field(default_factory=list)
    total_tariffs: int = Field(ge=1)
    profiles: list[ProfileSnapshot] = Field(min_length=1)


class ManifestEntry(BaseModel):
    """HTTP caching state for a single NMHH Excel URL."""

    url: str
    etag: str | None = None
    last_modified: str | None = None
    file_sha256: str
    local_path: str
    updated_at_utc: datetime
