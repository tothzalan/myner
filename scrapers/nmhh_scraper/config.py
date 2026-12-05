"""Declarative configuration and parameter-space URL generator for NMHH AHK sheets."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

RunMode = Literal["core_3", "full_100"]


class DimensionsConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    voice: list[int] = Field(default=[15, 50, 150, 350, 1000], min_length=1)
    sms: list[int] = Field(default=[5, 15, 25, 200], min_length=1)
    data: list[int] = Field(default=[0, 5, 15, 30, 999], min_length=1)


class NamedProfileSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    voice: int
    sms: int = 5
    data: int
    description: str = ""


class HttpSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_concurrency: int = Field(default=3, ge=1, le=3)
    min_delay_seconds: float = Field(default=0.5, ge=0.0)
    max_delay_seconds: float = Field(default=1.0, ge=0.0)
    timeout_seconds: float = Field(default=20.0, gt=0.0)
    max_retries: int = Field(default=3, ge=0)
    backoff_factor: float = Field(default=1.0, ge=0.0)
    user_agent: str = "myner-nmhh-tariff-sync/1.0 (+https://nmhh.hu/upload/ahk)"

    @model_validator(mode="after")
    def validate_delays(self) -> HttpSettings:
        if self.max_delay_seconds < self.min_delay_seconds:
            raise ValueError("max_delay_seconds must be >= min_delay_seconds")
        return self


class StoragePaths(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_dir: Path = Path("data/raw")
    manifest_path: Path = Path("data/nmhh_manifest.json")
    json_output_path: Path = Path("data/phone_packages.json")


class NmhhConfig(BaseModel):
    """Top-level configuration for the NMHH tariff acquisition & advisor system."""

    model_config = ConfigDict(frozen=True)

    base_url_template: str = "https://nmhh.hu/upload/ahk/ahk_{voice}_{sms}_{data}_0_0.xlsx"
    dimensions: DimensionsConfig = Field(default_factory=DimensionsConfig)
    core_profiles: dict[str, NamedProfileSpec] = Field(
        default_factory=lambda: {
            "unlimited_talk": NamedProfileSpec(
                voice=1000,
                sms=5,
                data=0,
                description="Voice-heavy, minimal data (1000 min, 5 SMS, 0 GB)",
            ),
            "unlimited_data": NamedProfileSpec(
                voice=15,
                sms=5,
                data=999,
                description="Data-heavy, minimal voice (15 min, 5 SMS, unlimited data)",
            ),
            "unlimited_both": NamedProfileSpec(
                voice=1000,
                sms=5,
                data=999,
                description="Heavy all-rounder (1000 min, 5 SMS, unlimited data)",
            ),
        }
    )
    http: HttpSettings = Field(default_factory=HttpSettings)
    expected_providers: list[str] = Field(default=["One", "Yettel", "Telekom"])
    paths: StoragePaths = Field(default_factory=StoragePaths)

    @model_validator(mode="after")
    def validate_core_profiles_in_dimensions(self) -> NmhhConfig:
        for name, spec in self.core_profiles.items():
            if spec.voice not in self.dimensions.voice:
                raise ValueError(f"Preset {name} voice={spec.voice} not in dimensions.voice")
            if spec.sms not in self.dimensions.sms:
                raise ValueError(f"Preset {name} sms={spec.sms} not in dimensions.sms")
            if spec.data not in self.dimensions.data:
                raise ValueError(f"Preset {name} data={spec.data} not in dimensions.data")
        return self


class ProfileTarget(BaseModel):
    """Resolved download and cache target for a single (voice, sms, data) combination."""

    model_config = ConfigDict(frozen=True)

    profile_id: str
    preset_name: str | None = None
    description: str = ""
    voice: int
    sms: int
    data: int
    url: str
    filename: str
    local_cache_path: Path


def load_config(config_path: Path | None = None) -> NmhhConfig:
    """Load NmhhConfig from YAML file, or return defaults if None."""
    if config_path is None:
        default_yaml = Path("config.yaml")
        if default_yaml.exists():
            config_path = default_yaml
        else:
            return NmhhConfig()

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return NmhhConfig.model_validate(raw)


def generate_profile_targets(
    config: NmhhConfig,
    *,
    mode: RunMode = "core_3",
    snapshot_month: str | None = None,
    sms_override: int | None = None,
) -> list[ProfileTarget]:
    """Generate (profile_id, voice, sms, data, url, local_cache_path) targets for core_3 or full_100."""
    if sms_override is not None and sms_override not in config.dimensions.sms:
        raise ValueError(
            f"sms_override={sms_override} is not a valid NMHH SMS bucket {config.dimensions.sms}"
        )

    month_folder = snapshot_month or datetime.now(timezone.utc).strftime("%Y-%m")
    snapshot_dir = config.paths.raw_dir / month_folder

    preset_lookup: dict[tuple[int, int, int], tuple[str, str]] = {}
    for name, spec in config.core_profiles.items():
        effective_sms = sms_override if sms_override is not None else spec.sms
        preset_lookup[(spec.voice, effective_sms, spec.data)] = (name, spec.description)

    targets: list[ProfileTarget] = []

    if mode == "core_3":
        for name, spec in config.core_profiles.items():
            effective_sms = sms_override if sms_override is not None else spec.sms
            filename = f"ahk_{spec.voice}_{effective_sms}_{spec.data}_0_0.xlsx"
            url = config.base_url_template.format(
                voice=spec.voice, sms=effective_sms, data=spec.data
            )
            targets.append(
                ProfileTarget(
                    profile_id=name,
                    preset_name=name,
                    description=spec.description,
                    voice=spec.voice,
                    sms=effective_sms,
                    data=spec.data,
                    url=url,
                    filename=filename,
                    local_cache_path=snapshot_dir / filename,
                )
            )
        return targets

    for voice, sms, data in product(
        config.dimensions.voice, config.dimensions.sms, config.dimensions.data
    ):
        preset_info = preset_lookup.get((voice, sms, data))
        preset_name = preset_info[0] if preset_info else None
        description = (
            preset_info[1]
            if preset_info
            else f"NMHH bucket: {voice} min, {sms} SMS, {'unlimited' if data == 999 else f'{data} GB'}"
        )
        profile_id = preset_name or f"ahk_{voice}_{sms}_{data}"
        filename = f"ahk_{voice}_{sms}_{data}_0_0.xlsx"
        url = config.base_url_template.format(voice=voice, sms=sms, data=data)
        targets.append(
            ProfileTarget(
                profile_id=profile_id,
                preset_name=preset_name,
                description=description,
                voice=voice,
                sms=sms,
                data=data,
                url=url,
                filename=filename,
                local_cache_path=snapshot_dir / filename,
            )
        )

    return targets
