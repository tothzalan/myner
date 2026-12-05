"""Replace direct identifiers with stable tokens before text reaches an LLM provider.

Tokens are reversed when the agent's output reaches the user (notifications, chat replies). Merchant
names stay: the agent needs them to find subscriptions and fees.
"""

from __future__ import annotations

import hashlib
import re

IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")


class Pseudonymiser:
    def __init__(
        self,
        ibans: list[str] | None = None,
        names: list[str] | None = None,
        account_ids: list[str] | None = None,
        transaction_ids: list[str] | None = None,
        scope: str = "",
    ) -> None:
        self._fwd: dict[str, str] = {}
        self._rev: dict[str, str] = {}
        self._scope = scope
        for iban in ibans or []:
            self._token(iban.replace(" ", ""), "ACCT")
        for name in names or []:
            if name.strip():
                self._token(name.strip(), "PERSON")
        for account_id in account_ids or []:
            self._token(account_id, "ACCOUNT")
        for transaction_id in transaction_ids or []:
            self._token(transaction_id, "TXN")

    def _token(self, value: str, kind: str) -> str:
        if value not in self._fwd:
            if kind in {"ACCOUNT", "TXN"}:
                scoped = f"{self._scope}\0{value}".encode()
                token = f"{kind}_{hashlib.sha256(scoped).hexdigest()[:24]}"
            else:
                n = sum(1 for t in self._rev if t.startswith(kind)) + 1
                token = f"{kind}_{n}"
            self._fwd[value] = token
            self._rev[token] = value
        return self._fwd[value]

    def mask(self, text: str) -> str:
        if not text:
            return text
        text = IBAN_RE.sub(lambda m: self._token(m.group(0).replace(" ", ""), "ACCT"), text)
        for value, token in sorted(self._fwd.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(value, token)
        return text

    def unmask(self, text: str) -> str:
        if not text:
            return text
        for token, value in sorted(self._rev.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(token, value)
        return text
