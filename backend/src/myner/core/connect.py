"""Connecting a bank: the catalog the app shows and the consent hand-off, mock or Enable Banking.

The app's flow is the same either way: POST sources/connect gives a consent URL, the bank's pages end
on `otis://connected?session=<id>`, then POST sources/callback finishes. With Enable Banking the bank
redirects to the app's registered redirect URL (e.g. https://localhost:8000/callback, which nothing
serves locally): the app catches that redirect and opens our `return_url` with the same query instead.
That route swaps the code for an Enable Banking session and sends the app on to `otis://connected`.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from myner.bank.enable_banking import EnableBankingSource
from myner.container import Container
from myner.core.product import BANKS, bank_by_id

# Banks people in Hungary use most, shown first. Everything else Enable Banking lists comes after.
POPULAR = {"Revolut", "OTP Bank", "Wise", "N26", "Erste Bank", "K&H", "Raiffeisen", "CIB Bank", "UniCredit Bank"}
_TILE_COLORS = ["#24574A", "#1D3F8F", "#0B8F6A", "#6D4BD8", "#F26A1B", "#18A0A8", "#1F1C2C"]
_CACHE_S = 3600
_catalog: dict[str, tuple[float, list[dict[str, Any]]]] = {}


class ConnectError(Exception):
    """The bank provider refused or failed; the message is safe to show."""


def enable_banking(c: Container) -> EnableBankingSource | None:
    return c.bank if isinstance(c.bank, EnableBankingSource) else None


def is_real(c: Container) -> bool:
    return enable_banking(c) is not None


def _short(name: str) -> str:
    words = re.findall(r"[\w&]+", name)
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return (words[0][:3] if words else name[:2]).title() if len(name) > 3 else name


def _tile(a: dict[str, Any]) -> dict[str, Any]:
    name = str(a["name"])
    return {
        "id": name,  # Enable Banking identifies a bank by name + country
        "name": name,
        "short": _short(name),
        "color": _TILE_COLORS[sum(map(ord, name)) % len(_TILE_COLORS)],
        "popular": name in POPULAR,
        "logo": a.get("logo"),
    }


def banks(c: Container) -> list[dict[str, Any]]:
    """The banks the user can pick: Enable Banking's list for the configured country, or the mock catalog."""
    eb = enable_banking(c)
    if eb is None:
        return BANKS
    country = eb.client.config.country
    cached = _catalog.get(country)
    if cached and time.monotonic() - cached[0] < _CACHE_S:
        return cached[1]
    try:
        aspsps = eb.client.list_aspsps(country)
    except httpx.HTTPError as e:
        raise ConnectError(f"Enable Banking didn't list banks: {e}") from e
    tiles = [_tile(a) for a in aspsps if "personal" in (a.get("psu_types") or ["personal"])]
    tiles.sort(key=lambda b: (not b["popular"], b["name"].lower()))
    _catalog[country] = (time.monotonic(), tiles)
    return tiles


def bank_info(c: Container, bank: str) -> dict[str, Any] | None:
    if not is_real(c):
        return bank_by_id(bank)
    return next((b for b in banks(c) if b["id"] == bank), None)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "bank"


def start(c: Container, user_id: str, bank: str, session_id: str, request_base: str | None = None) -> dict[str, Any]:
    """The consent URL for this connect session, plus what the app needs to catch the redirect.

    `request_base` is the base URL the app used to reach us; MYNER_PUBLIC_BASE_URL overrides it."""
    base = (c.settings.public_base_url or request_base or "http://127.0.0.1:8000").rstrip("/")
    eb = enable_banking(c)
    if eb is None:
        return {"auth_url": f"{base}/mock-bank/consent?session={session_id}"}
    try:
        url = eb.start_connect(user_id, bank_name=bank, state=session_id)
    except httpx.HTTPStatusError as e:
        raise ConnectError(f"{bank} isn't available right now ({e.response.status_code})") from e
    except httpx.HTTPError as e:
        raise ConnectError(f"couldn't reach Enable Banking: {e}") from e
    return {
        "auth_url": url,
        "redirect_url": eb.client.config.redirect_url,
        "return_url": f"{base}/enable-banking/return",
    }


def finish(c: Container, user_id: str, code: str) -> None:
    """Swap the bank's one-time code for an Enable Banking session (stored per user)."""
    eb = enable_banking(c)
    if eb is None:
        raise ConnectError("Enable Banking is not configured")
    try:
        eb.complete_connect(user_id, code)
    except httpx.HTTPError as e:
        raise ConnectError(f"Enable Banking didn't accept the bank's answer: {e}") from e
