"""Pydantic v2 data models and strict type coercions for MNB account package data."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, HttpUrl, model_validator

_CURRENCY_SUFFIX_RE = re.compile(r"(?:forint|ft)\.?$", re.IGNORECASE)


def parse_huf_int(value: int | str) -> int:
    """Coerce Hungarian space-formatted HUF strings (e.g. '128 770', '200\xa0000Ft') to int."""
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid integer HUF value")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = _CURRENCY_SUFFIX_RE.sub("", value.strip()).strip()
        cleaned = "".join(ch for ch in stripped if not ch.isspace())
        if cleaned and (cleaned.isdigit() or (cleaned.startswith("-") and cleaned[1:].isdigit())):
            return int(cleaned)
    raise ValueError(f"Cannot coerce {value!r} into an integer amount")


def clean_text(value: str) -> str:
    """Normalize internal whitespace and reject blank strings."""
    if not isinstance(value, str):
        raise ValueError(f"Expected str, got {type(value).__name__}")
    normalized = " ".join(value.split())
    if not normalized:
        raise ValueError("String value must not be empty")
    return normalized


HufInt = Annotated[int, BeforeValidator(parse_huf_int), Field(ge=0)]
PositiveInt = Annotated[int, BeforeValidator(parse_huf_int), Field(ge=1)]
CleanStr = Annotated[str, BeforeValidator(clean_text)]


class DiscoveredProfileLink(BaseModel):
    """A customer-profile subpage link discovered from the MNB index page."""

    model_config = ConfigDict(frozen=True)

    slug: CleanStr
    url: HttpUrl
    description: CleanStr


class Top20CostDistribution(BaseModel):
    """Summary statistics (in annual HUF) for the top 20 cheapest account packages."""

    model_config = ConfigDict(frozen=True)

    min_annual_cost_huf: HufInt
    max_annual_cost_huf: HufInt
    avg_annual_cost_huf: HufInt
    median_annual_cost_huf: HufInt

    @model_validator(mode="after")
    def validate_distribution_bounds(self) -> Top20CostDistribution:
        if self.min_annual_cost_huf > self.max_annual_cost_huf:
            raise ValueError(
                f"min_annual_cost_huf ({self.min_annual_cost_huf}) exceeds "
                f"max_annual_cost_huf ({self.max_annual_cost_huf})"
            )
        if not (self.min_annual_cost_huf <= self.avg_annual_cost_huf <= self.max_annual_cost_huf):
            raise ValueError(
                f"avg_annual_cost_huf ({self.avg_annual_cost_huf}) outside "
                f"[{self.min_annual_cost_huf}, {self.max_annual_cost_huf}]"
            )
        if not (
            self.min_annual_cost_huf <= self.median_annual_cost_huf <= self.max_annual_cost_huf
        ):
            raise ValueError(
                f"median_annual_cost_huf ({self.median_annual_cost_huf}) outside "
                f"[{self.min_annual_cost_huf}, {self.max_annual_cost_huf}]"
            )
        return self


class AccountPackageCost(BaseModel):
    """A single row from the ranked bank account packages cost table."""

    model_config = ConfigDict(frozen=True)

    rank: PositiveInt
    bank_name: CleanStr
    package_name: CleanStr
    annual_fee_huf: HufInt


class PaymentHabitItem(BaseModel):
    """A monthly payment habit assumption row from the MNB profile specification."""

    model_config = ConfigDict(frozen=True)

    activity: CleanStr
    monthly_count: HufInt
    monthly_value_huf: HufInt


class CustomerProfileCostPage(BaseModel):
    """Structured data extracted from one MNB customer-profile subpage."""

    model_config = ConfigDict(frozen=True)

    slug: CleanStr
    url: HttpUrl
    title: CleanStr
    description: CleanStr
    reference_date: str | None = None
    baseline_attributes: dict[str, str] = Field(default_factory=dict)
    payment_habits: list[PaymentHabitItem] = Field(default_factory=list)
    top_20_cost_distribution: Top20CostDistribution
    packages: list[AccountPackageCost] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_package_ordering(self) -> CustomerProfileCostPage:
        for prev, curr in zip(self.packages, self.packages[1:]):
            if curr.rank < prev.rank:
                raise ValueError(
                    f"Package ranks are out of order ({prev.rank} followed by {curr.rank})"
                )
        return self


class MnbScrapeDataset(BaseModel):
    """Top-level exported dataset containing all MNB customer profile cost benchmarks."""

    model_config = ConfigDict(frozen=True)

    source_url: HttpUrl
    scraped_at_utc: datetime
    profile_count: int = Field(ge=1)
    profiles: list[CustomerProfileCostPage] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_profile_count(self) -> MnbScrapeDataset:
        if self.profile_count != len(self.profiles):
            raise ValueError(
                f"profile_count ({self.profile_count}) != len(profiles) ({len(self.profiles)})"
            )
        return self
