"""Enable Banking adapter (read-only PSD2 AIS) implementing myner.ports.BankSource.

All credentials, keys, and bank choices come from configuration / environment / CLI input—
never hardcoded in source files.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from myner.bank.parser import Rules, load_rules, parse_transactions
from myner.models import Account, Transaction
from myner.ports import BlobStore

log = logging.getLogger(__name__)
# Accounts read from the bank at once. Revolut lists one account per currency (8-10 is common), and each
# request takes seconds, so one after another made the first sync wait 35-60 s.
MAX_PARALLEL = 8


def _session_key(user_id: str) -> str:
    return f"users/{user_id}/enable_banking/session.json"


@dataclass
class EnableBankingConfig:
    app_id: str
    private_key_pem: str
    base_url: str = "https://api.enablebanking.com"
    country: str = "HU"
    bank_name: str | None = None
    redirect_url: str = "https://localhost:8000/callback"
    consent_days: int = 85
    rules_path: Path | None = None


def extract_auth_code(code_or_url: str) -> str:
    """Accept either a raw Enable Banking code or the full callback redirect URL."""
    raw = code_or_url.strip()
    if "://" in raw or "?" in raw:
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            return qs["code"][0].strip()
    return raw


class EnableBankingClient:
    """Minimal REST client for Enable Banking (JWT RS256 auth + read-only AIS endpoints)."""

    def __init__(self, config: EnableBankingConfig, *, http: httpx.Client | None = None) -> None:
        if not config.app_id:
            raise ValueError("Enable Banking app_id is required (set ENABLE_BANKING_APP_ID)")
        if not config.private_key_pem:
            raise ValueError("Enable Banking private key PEM is required (set ENABLE_BANKING_PEM_PATH or PEM)")
        self.config = config
        self._http = http or httpx.Client(base_url=config.base_url.rstrip("/"), timeout=30.0)

    def _headers(self) -> dict[str, str]:
        try:
            import jwt
        except ImportError as exc:  # pragma: no cover - optional dependency guard
            raise RuntimeError(
                "Install pyjwt[crypto] (e.g. `uv sync --extra banking`) to sign Enable Banking JWTs"
            ) from exc

        now = int(time.time())
        token = jwt.encode(
            {
                "iss": "enablebanking.com",
                "aud": "api.enablebanking.com",
                "iat": now,
                "exp": now + 3600,
            },
            self.config.private_key_pem,
            algorithm="RS256",
            headers={"kid": self.config.app_id},
        )
        return {"Authorization": f"Bearer {token}"}

    def list_aspsps(self, country: str | None = None) -> list[dict[str, Any]]:
        target_country = (country or self.config.country).upper()
        resp = self._http.get("/aspsps", headers=self._headers(), params={"country": target_country})
        resp.raise_for_status()
        return list(resp.json().get("aspsps") or [])

    def start_auth(
        self,
        *,
        bank_name: str | None = None,
        country: str | None = None,
        redirect_url: str | None = None,
        state: str = "myner",
        psu_type: str = "personal",
    ) -> dict[str, Any]:
        bank = bank_name or self.config.bank_name
        if not bank:
            raise ValueError("bank_name is required (pass --bank or set ENABLE_BANKING_BANK)")
        target_country = (country or self.config.country).upper()
        target_redirect = redirect_url or self.config.redirect_url
        valid_until = (datetime.now(UTC) + timedelta(days=self.config.consent_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = {
            "access": {"valid_until": valid_until},
            "aspsp": {"name": bank, "country": target_country},
            "state": state,
            "redirect_url": target_redirect,
            "psu_type": psu_type,
        }
        resp = self._http.post("/auth", headers=self._headers(), json=body)
        resp.raise_for_status()
        return resp.json()

    def create_session(self, code_or_url: str) -> dict[str, Any]:
        code = extract_auth_code(code_or_url)
        resp = self._http.post("/sessions", headers=self._headers(), json={"code": code})
        resp.raise_for_status()
        return resp.json()

    def get_balances(self, account_uid: str) -> dict[str, Any]:
        started = time.monotonic()
        resp = self._http.get(f"/accounts/{account_uid}/balances", headers=self._headers())
        log.info("bank balances %s: %s in %.2fs", account_uid[:8], resp.status_code, time.monotonic() - started)
        resp.raise_for_status()
        return resp.json()

    def get_transactions(self, account_uid: str, date_from: date) -> list[dict[str, Any]]:
        txs: list[dict[str, Any]] = []
        continuation_key: str | None = None
        started, pages = time.monotonic(), 0
        while True:
            pages += 1
            params: dict[str, str] = {"date_from": date_from.isoformat()}
            if continuation_key:
                params["continuation_key"] = continuation_key
            resp = self._http.get(f"/accounts/{account_uid}/transactions", headers=self._headers(), params=params)
            resp.raise_for_status()
            page = resp.json()
            txs.extend(page.get("transactions") or [])
            continuation_key = page.get("continuation_key")
            if not continuation_key:
                break
        took = time.monotonic() - started
        log.info("bank transactions %s: %d in %d page(s), %.2fs", account_uid[:8], len(txs), pages, took)
        return txs


class EnableBankingSource:
    """BankSource backed by Enable Banking sessions stored in BlobStore."""

    def __init__(
        self,
        client: EnableBankingClient,
        blobs: BlobStore,
        *,
        rules: Rules | None = None,
    ) -> None:
        self.client = client
        self.blobs = blobs
        self.rules = rules or load_rules(client.config.rules_path)

    def save_session(self, user_id: str, session: dict[str, Any]) -> None:
        self.blobs.put(_session_key(user_id), json.dumps(session, indent=2).encode("utf-8"))

    def forget(self, user_id: str) -> None:
        """The user disconnected: drop the stored session so nothing can read their bank again."""
        self.blobs.delete(_session_key(user_id))

    def load_session(self, user_id: str) -> dict[str, Any]:
        got = self.blobs.get(_session_key(user_id))
        if got is None:
            raise KeyError(f"no Enable Banking session for user {user_id!r}; run connect flow first")
        return json.loads(got[0].decode("utf-8"))

    def start_connect(
        self,
        user_id: str,
        *,
        bank_name: str | None = None,
        country: str | None = None,
        redirect_url: str | None = None,
        state: str | None = None,
    ) -> str:
        auth = self.client.start_auth(
            bank_name=bank_name,
            country=country,
            redirect_url=redirect_url,
            state=state or user_id,
        )
        return str(auth["url"])

    def complete_connect(self, user_id: str, code_or_url: str) -> dict[str, Any]:
        session = self.client.create_session(code_or_url)
        self.save_session(user_id, session)
        return session

    def users(self) -> list[str]:
        keys = self.blobs.list("users/")
        out = []
        for k in keys:
            if k.endswith("/enable_banking/session.json"):
                out.append(k.split("/")[1])
        return sorted(set(out))

    def display_name(self, user_id: str) -> str:
        try:
            session = self.load_session(user_id)
        except KeyError:
            return ""
        for acct in session.get("accounts") or []:
            if acct.get("name"):
                return str(acct["name"])
        return ""

    def accounts(self, user_id: str) -> list[Account]:
        listed = self.listed_accounts(user_id)
        if not listed:
            return []
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(listed))) as pool:
            balances = list(pool.map(lambda a: self._balance(a.id), listed))
        return [
            a.model_copy(update={"balance": balance, "balance_date": as_of})
            for a, (balance, as_of) in zip(listed, balances, strict=True)
        ]

    def listed_accounts(self, user_id: str) -> list[Account]:
        """The accounts the consent covers, from the saved session alone: no call to the bank, so
        finishing a connect doesn't wait on a balance request per account (8 for a Revolut user)."""
        session = self.load_session(user_id)
        out: list[Account] = []
        for acct in session.get("accounts") or []:
            currency = str(acct.get("currency") or "EUR")
            out.append(
                Account(
                    id=str(acct["uid"]),
                    name=str(acct.get("product") or acct.get("name") or f"Account {currency}"),
                    iban=str((acct.get("account_id") or {}).get("iban") or ""),
                    currency=currency,
                )
            )
        return out

    # Booked balances first; banks differ in which types they report.
    BALANCE_TYPES = ("CLBD", "ITBD", "XPCD", "ITAV", "CLAV", "OTHR")

    def _balance(self, account_uid: str) -> tuple[float | None, date | None]:
        """The account's current balance, or (None, None) when the bank won't say (never fails the sync)."""
        try:
            rows = self.client.get_balances(account_uid).get("balances") or []
        except httpx.HTTPError:
            return None, None
        rank = {t: i for i, t in enumerate(self.BALANCE_TYPES)}
        rows = sorted(rows, key=lambda b: rank.get(str(b.get("balance_type")), len(rank)))
        for b in rows:
            try:
                amount = float((b.get("balance_amount") or {}).get("amount"))
            except (TypeError, ValueError):
                continue
            ref = b.get("reference_date")
            return amount, date.fromisoformat(str(ref)[:10]) if ref else None
        return None, None

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        session = self.load_session(user_id)
        accounts = session.get("accounts") or []
        owners = {str(a["name"]) for a in accounts if a.get("name")}
        own_ibans = {
            str((a.get("account_id") or {}).get("iban")) for a in accounts if (a.get("account_id") or {}).get("iban")
        }
        raw_txns = self.client.get_transactions(account_id, since)
        this = next((a for a in accounts if str(a.get("uid")) == account_id), {})
        iban = str((this.get("account_id") or {}).get("iban") or "").replace(" ", "")
        return parse_transactions(
            raw_txns,
            account_id,
            owners=owners,
            own_ibans=own_ibans,
            rules=self.rules,
            account_key=iban or None,
        )
