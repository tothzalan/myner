"""Pydantic v2 models for GeoPriced subscription services and country USD pricing."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from .regions import RegionLabel

RegionSelectMode = Literal["all", "eu_eea", "worldwide"]


class CountrySubscriptionPrice(BaseModel):
    """Single country price row scraped from `tr[data-slot='table-row']`."""

    model_config = ConfigDict(frozen=True)

    rank: int = Field(ge=1)
    country: str = Field(min_length=1)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    region: RegionLabel
    is_eu_eea: bool
    usd_price: float = Field(ge=0.0)
    billing_period: str = "mo"
    local_price: str | None = None


class PriceHighlight(BaseModel):
    """Summary of the cheapest country option within a region scope."""

    model_config = ConfigDict(frozen=True)

    country: str
    country_code: str | None = None
    region: RegionLabel
    usd_price: float
    local_price: str | None = None


class ServiceSubscriptionPrices(BaseModel):
    """All country prices and regional highlights for a single subscription service."""

    model_config = ConfigDict(frozen=True)

    slug: str = Field(min_length=1)
    name: str = Field(min_length=1)
    category: str | None = None
    url: HttpUrl
    country_count: int = Field(ge=0)
    eu_eea_count: int = Field(ge=0)
    worldwide_non_eu_count: int = Field(ge=0)
    cheapest_worldwide: PriceHighlight | None = None
    cheapest_eu_eea: PriceHighlight | None = None
    prices: list[CountrySubscriptionPrice]

    def filter_by_region(self, mode: RegionSelectMode) -> list[CountrySubscriptionPrice]:
        """Filter country prices by `'all'`, `'eu_eea'`, or `'worldwide'` (non-EU/EEA)."""
        if mode == "all":
            return list(self.prices)
        if mode == "eu_eea":
            return [p for p in self.prices if p.is_eu_eea]
        return [p for p in self.prices if not p.is_eu_eea]


class SubscriptionsDataset(BaseModel):
    """Top-level exported JSON structure saved to `data/subscriptions.json`."""

    model_config = ConfigDict(frozen=True)

    source_url: HttpUrl
    scraped_at_utc: datetime
    region_filter: RegionSelectMode = "all"
    service_count: int = Field(ge=1)
    services: list[str] = Field(min_length=1)
    items: list[ServiceSubscriptionPrices] = Field(min_length=1)
