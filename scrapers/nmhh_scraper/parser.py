"""Excel parser & enrichment engine for NMHH mobile tariff workbooks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl

from .models import TariffRecord

SPEED_CAP_RE = re.compile(r"(\d+)\s*Mbit/s", re.IGNORECASE)
UNLIMITED_DOMESTIC_VOICE_RE = re.compile(r"korlátlan\s+perc\s+belföldön", re.IGNORECASE)
ON_NET_UNLIMITED_VOICE_RE = re.compile(
    r"korlátlan\s+perc\s+(?:hálón|a\s+szolgáltató\s+mobilhálózatán)\s+belül", re.IGNORECASE
)
APP_ONLY_RE = re.compile(r"mobil\s+applikációból\s+vásárolható", re.IGNORECASE)
NO_OVERAGE_RE = re.compile(r"nem\s+tartalmaz\s+percdíjas\s+hívást", re.IGNORECASE)
PROMO_DISCOUNT_RE = re.compile(r"első\s+\d+\s+hónapban", re.IGNORECASE)
CURRENCY_CLEAN_RE = re.compile(r"(?:forint|ft)\.?$", re.IGNORECASE)
GB_CLEAN_RE = re.compile(r"gb\.?$", re.IGNORECASE)

EXTRAS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("HBO Max", re.compile(r"hbo\s*max", re.IGNORECASE)),
    ("Netpajzs", re.compile(r"netpajzs", re.IGNORECASE)),
    ("készülékkedvezmény", re.compile(r"készülékkedvezmény", re.IGNORECASE)),
    ("biztosítási díj kedvezmény", re.compile(r"biztosítási\s+díj\s+kedvezmény", re.IGNORECASE)),
    (
        "EU-ba nemzetközi hívás",
        re.compile(
            r"belföldről\s+(?:az\s+eu-ba|nemzetközi\s+irányba)|nemzetközi,\s*normál\s+díjas\s+hívás",
            re.IGNORECASE,
        ),
    ),
    ("MobilPlusz", re.compile(r"mobilplusz", re.IGNORECASE)),
    ("adatkeret görgethető", re.compile(r"adatkeret\s+görgethető", re.IGNORECASE)),
    ("megosztható EU adatkeret", re.compile(r"megosztható\s+adatkeret", re.IGNORECASE)),
)


class ExcelParseError(ValueError):
    """Raised when an NMHH workbook has missing headers or invalid cell values."""


def parse_nmhh_workbook(xlsx_path: Path) -> list[TariffRecord]:
    """Parse `Munka1` (or active sheet) into validated TariffRecord objects."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    try:
        ws = wb["Munka1"] if "Munka1" in wb.sheetnames else wb.active
        if ws is None:
            raise ExcelParseError(f"Workbook {xlsx_path} contains no worksheets")

        all_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    if not all_rows:
        raise ExcelParseError(f"Worksheet in {xlsx_path} is empty")

    header_row_idx, col_map = _discover_header_columns(all_rows, xlsx_path)
    tariffs: list[TariffRecord] = []

    for raw_row in all_rows[header_row_idx + 1 :]:
        if raw_row is None or all(_is_blank(c) for c in raw_row):
            continue

        provider_raw = _cell_at(raw_row, col_map["provider"])
        plan_raw = _cell_at(raw_row, col_map["plan_name"])
        if _is_blank(provider_raw) and _is_blank(plan_raw):
            continue

        provider = _clean_str(provider_raw, field_name="Szolgáltató", xlsx_path=xlsx_path)
        plan_name = _clean_str(plan_raw, field_name="Díjcsomag neve", xlsx_path=xlsx_path)
        cost_huf = _parse_cost_huf(_cell_at(raw_row, col_map["cost"]), xlsx_path=xlsx_path)
        domestic_gb, is_unlimited_data = _parse_domestic_data(
            _cell_at(raw_row, col_map["domestic_data"]), xlsx_path=xlsx_path
        )
        eu_gb = _parse_eu_data(_cell_at(raw_row, col_map["eu_data"]), xlsx_path=xlsx_path)

        voice_sms_raw = _optional_str(_cell_at(raw_row, col_map.get("voice_sms")))
        other_info_raw = _optional_str(_cell_at(raw_row, col_map.get("other_info")))

        enrichment = extract_caveats_and_features(voice_sms_raw, other_info_raw)
        rank = len(tariffs) + 1

        tariffs.append(
            TariffRecord(
                rank_in_profile=rank,
                provider=provider,
                plan_name=plan_name,
                avg_monthly_cost_huf=cost_huf,
                domestic_data_gb=domestic_gb,
                is_unlimited_data=is_unlimited_data,
                eu_data_gb=eu_gb,
                voice_sms_raw=voice_sms_raw,
                other_info_raw=other_info_raw,
                **enrichment,
            )
        )

    if not tariffs:
        raise ExcelParseError(f"Zero tariff rows extracted from {xlsx_path}")

    return tariffs


def extract_caveats_and_features(
    voice_sms_text: str | None, other_info_text: str | None
) -> dict[str, Any]:
    """Extract structured caveat booleans, speed caps, perks, and human badges from columns F & G."""
    f_str = voice_sms_text or ""
    g_str = other_info_text or ""
    combined = f"{f_str} {g_str}".strip()

    speed_match = SPEED_CAP_RE.search(combined)
    speed_cap_mbps = int(speed_match.group(1)) if speed_match else None

    is_unlimited_voice = bool(UNLIMITED_DOMESTIC_VOICE_RE.search(f_str))
    is_on_net_only = not is_unlimited_voice and bool(ON_NET_UNLIMITED_VOICE_RE.search(f_str))
    app_only = bool(APP_ONLY_RE.search(combined))
    no_overage = bool(NO_OVERAGE_RE.search(combined))
    has_promo = bool(PROMO_DISCOUNT_RE.search(combined))

    extras = [label for label, pattern in EXTRAS_PATTERNS if pattern.search(combined)]

    badges: list[str] = []
    if speed_cap_mbps is not None:
        badges.append(f"Note: {speed_cap_mbps} Mbit/s speed limit")
    if app_only:
        badges.append("App-only plan")
    if no_overage:
        badges.append("Hard cap (no overage calls/SMS)")
    if is_on_net_only:
        badges.append("On-net unlimited voice only")
    if has_promo:
        badges.append("Includes initial promo discount")

    return {
        "speed_cap_mbps": speed_cap_mbps,
        "is_unlimited_voice": is_unlimited_voice,
        "is_on_net_unlimited_only": is_on_net_only,
        "app_only": app_only,
        "no_overage_allowed": no_overage,
        "has_promo_discount": has_promo,
        "has_extras": extras,
        "caveat_badges": badges,
    }


def _discover_header_columns(
    rows: list[tuple[Any, ...]], xlsx_path: Path
) -> tuple[int, dict[str, int]]:
    for row_idx, row in enumerate(rows[:5]):
        normalized = [str(c).strip().lower() if c is not None else "" for c in row]
        if any("szolgáltató" in c for c in normalized) and any(
            "díjcsomag" in c for c in normalized
        ):
            mapping: dict[str, int] = {}
            for col_idx, text in enumerate(normalized):
                if "szolgáltató" in text:
                    mapping["provider"] = col_idx
                elif "díjcsomag" in text:
                    mapping["plan_name"] = col_idx
                elif "havi költség" in text or "költség" in text:
                    mapping["cost"] = col_idx
                elif "belföldön" in text and "adatkeret" in text:
                    mapping["domestic_data"] = col_idx
                elif "eu-ban" in text and "adatkeret" in text:
                    mapping["eu_data"] = col_idx
                elif "leforgalmazható" in text or "percek" in text:
                    mapping["voice_sms"] = col_idx
                elif "egyéb" in text:
                    mapping["other_info"] = col_idx

            required = {"provider", "plan_name", "cost", "domestic_data", "eu_data"}
            missing = required - set(mapping.keys())
            if missing:
                raise ExcelParseError(
                    f"Missing required header columns {sorted(missing)} in {xlsx_path}"
                )
            return row_idx, mapping

    raise ExcelParseError(f"Could not locate NMHH header row in first 5 rows of {xlsx_path}")


def _cell_at(row: tuple[Any, ...], idx: int | None) -> Any:
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _is_blank(val: Any) -> bool:
    return val is None or (isinstance(val, str) and not val.strip())


def _clean_str(val: Any, *, field_name: str, xlsx_path: Path) -> str:
    if val is None:
        raise ExcelParseError(f"Null value in required column '{field_name}' ({xlsx_path})")
    cleaned = " ".join(str(val).split()).strip()
    if not cleaned:
        raise ExcelParseError(f"Blank value in required column '{field_name}' ({xlsx_path})")
    return cleaned


def _optional_str(val: Any) -> str | None:
    if val is None:
        return None
    cleaned = " ".join(str(val).split()).strip()
    return cleaned if cleaned else None


def _parse_cost_huf(val: Any, *, xlsx_path: Path) -> int:
    if isinstance(val, bool) or val is None:
        raise ExcelParseError(f"Invalid monthly cost {val!r} in {xlsx_path}")
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(round(val))
    if isinstance(val, str):
        stripped = CURRENCY_CLEAN_RE.sub("", val.strip()).strip()
        compact = "".join(ch for ch in stripped if not ch.isspace()).replace(",", ".")
        try:
            return int(round(float(compact)))
        except ValueError as exc:
            raise ExcelParseError(f"Unparseable monthly cost {val!r} in {xlsx_path}") from exc
    raise ExcelParseError(f"Unsupported monthly cost type {type(val).__name__} in {xlsx_path}")


def _parse_domestic_data(val: Any, *, xlsx_path: Path) -> tuple[int | None, bool]:
    if val is None:
        return 0, False
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(round(float(val))), False
    if isinstance(val, str):
        text = " ".join(val.split()).strip().lower()
        if not text or text in {"nincs", "-", "0"}:
            return 0, False
        if "korlátlan" in text:
            return None, True
        cleaned = GB_CLEAN_RE.sub("", text).strip()
        compact = "".join(ch for ch in cleaned if not ch.isspace()).replace(",", ".")
        try:
            return int(round(float(compact))), False
        except ValueError as exc:
            raise ExcelParseError(
                f"Unparseable domestic data allowance {val!r} in {xlsx_path}"
            ) from exc
    raise ExcelParseError(f"Unsupported domestic data value {val!r} in {xlsx_path}")


def _parse_eu_data(val: Any, *, xlsx_path: Path) -> float | None:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return round(float(val), 2)
    if isinstance(val, str):
        text = " ".join(val.split()).strip().lower()
        if not text or text in {"nincs", "-"}:
            return 0.0
        if "korlátlan" in text:
            return None
        cleaned = GB_CLEAN_RE.sub("", text).strip()
        compact = "".join(ch for ch in cleaned if not ch.isspace()).replace(",", ".")
        try:
            return round(float(compact), 2)
        except ValueError as exc:
            raise ExcelParseError(f"Unparseable EU data allowance {val!r} in {xlsx_path}") from exc
    raise ExcelParseError(f"Unsupported EU data value {val!r} in {xlsx_path}")
