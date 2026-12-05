"""EU/EEA vs Worldwide region classification and Unicode flag ISO-code helpers."""

from __future__ import annotations

import re
from typing import Literal

RegionLabel = Literal["EU/EEA", "Worldwide"]

# 27 European Union member states + 3 EEA EFTA states (Iceland, Liechtenstein, Norway)
EU_EEA_COUNTRY_CODES: frozenset[str] = frozenset(
    {
        # EU-27
        "AT",  # Austria
        "BE",  # Belgium
        "BG",  # Bulgaria
        "HR",  # Croatia
        "CY",  # Cyprus
        "CZ",  # Czech Republic / Czechia
        "DK",  # Denmark
        "EE",  # Estonia
        "FI",  # Finland
        "FR",  # France
        "DE",  # Germany
        "GR",  # Greece
        "HU",  # Hungary
        "IE",  # Ireland
        "IT",  # Italy
        "LV",  # Latvia
        "LT",  # Lithuania
        "LU",  # Luxembourg
        "MT",  # Malta
        "NL",  # Netherlands
        "PL",  # Poland
        "PT",  # Portugal
        "RO",  # Romania
        "SK",  # Slovakia
        "SI",  # Slovenia
        "ES",  # Spain
        "SE",  # Sweden
        # EEA EFTA-3
        "IS",  # Iceland
        "LI",  # Liechtenstein
        "NO",  # Norway
    }
)

EU_EEA_COUNTRY_NAMES: frozenset[str] = frozenset(
    {
        "austria",
        "belgium",
        "bulgaria",
        "croatia",
        "cyprus",
        "czech republic",
        "czechia",
        "denmark",
        "estonia",
        "finland",
        "france",
        "germany",
        "greece",
        "hungary",
        "iceland",
        "ireland",
        "republic of ireland",
        "italy",
        "latvia",
        "liechtenstein",
        "lithuania",
        "luxembourg",
        "malta",
        "netherlands",
        "the netherlands",
        "norway",
        "poland",
        "portugal",
        "romania",
        "slovakia",
        "slovenia",
        "spain",
        "sweden",
    }
)

_REGIONAL_INDICATOR_START = 0x1F1E6
_REGIONAL_INDICATOR_END = 0x1F1FF
_NON_ALPHA_SPACE_RE = re.compile(r"[^a-z\s]")


def extract_flag_iso_code(text: str) -> str | None:
    """Decode a 2-character Unicode Regional Indicator flag emoji (e.g. '🇭🇺') into ISO alpha-2 ('HU')."""
    indicators = [
        chr(ord(ch) - _REGIONAL_INDICATOR_START + ord("A"))
        for ch in text
        if _REGIONAL_INDICATOR_START <= ord(ch) <= _REGIONAL_INDICATOR_END
    ]
    if len(indicators) >= 2:
        return f"{indicators[0]}{indicators[1]}"
    return None


def is_eu_eea(country_name: str, country_code: str | None = None) -> bool:
    """Return True if the country belongs to the European Union or European Economic Area."""
    if country_code:
        code_upper = country_code.strip().upper()
        if len(code_upper) == 2 and code_upper.isalpha():
            return code_upper in EU_EEA_COUNTRY_CODES

    normalized_name = " ".join(_NON_ALPHA_SPACE_RE.sub(" ", country_name.lower()).split())
    return normalized_name in EU_EEA_COUNTRY_NAMES


def classify_region(country_name: str, country_code: str | None = None) -> RegionLabel:
    """Classify a country as `'EU/EEA'` or `'Worldwide'`."""
    return "EU/EEA" if is_eu_eea(country_name, country_code) else "Worldwide"
