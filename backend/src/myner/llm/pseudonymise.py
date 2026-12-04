"""Replace IBANs and the user's own name with stable tokens before text reaches an LLM provider.

Tokens (ACCT_1, PERSON_1) are reversed when the agent's output reaches the user (notifications,
chat replies). Merchant names stay: the agent needs them to find subscriptions and fees.
"""

from __future__ import annotations

import re

IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")


class Pseudonymiser:
    def __init__(self, ibans: list[str] | None = None, names: list[str] | None = None) -> None:
        self._fwd: dict[str, str] = {}
        self._rev: dict[str, str] = {}
        for iban in ibans or []:
            self._token(iban.replace(" ", ""), "ACCT")
        for name in names or []:
            if name.strip():
                self._token(name.strip(), "PERSON")

    def _token(self, value: str, kind: str) -> str:
        if value not in self._fwd:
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
