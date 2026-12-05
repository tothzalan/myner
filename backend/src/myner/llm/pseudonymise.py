"""Replace direct identifiers with stable tokens before text reaches an LLM provider.

Tokens are reversed when the agent's output reaches the user (notifications, chat replies). Merchant
names stay: the agent needs them to find subscriptions and fees.
"""

from __future__ import annotations

import hashlib
import json
import re

IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")

_UP = "A-ZÁÉÍÓÖŐÚÜŰ"
_LOW = "a-záéíóöőúüű"
# Two to four capitalised words, like "Kovács Anna" or "Anna Kovács-Tóth".
PERSON_RE = re.compile(rf"^[{_UP}][{_LOW}]+\.?(?:[ -][{_UP}][{_LOW}]+\.?){{1,3}}$")
BUSINESS_RE = re.compile(
    r"\b(kft|zrt|nyrt|bt|ltd|llc|inc|gmbh|ag|sa|plc|bank|pay|payment|payments|services?|shop|store|market|"
    r"food|foods|group|holding|company|co|online|digital|app|apps|budapest|hungary|magyarország|europe|"
    r"insurance|biztosító|energy|telecom|mobile|airlines|air|hotel|cafe|café|bistro|restaurant|pizza|"
    r"pharmacy|patika|gyógyszertár|posta|tesco|lidl|aldi|spar|auchan|penny|rossmann|dm|ikea|decathlon|"
    r"revolut|wise|paypal|google|apple|amazon|netflix|spotify|adobe|microsoft|uber|bolt|wolt|foodora)\b",
    re.IGNORECASE,
)


def looks_like_person(name: str) -> bool:
    """A counterparty that reads as a person's name rather than a business. A heuristic: it masks a few
    small businesses named after their owner too, which only costs the agent the merchant's name."""
    name = name.strip()
    return bool(PERSON_RE.match(name)) and not BUSINESS_RE.search(name)


def name_variants(name: str) -> list[str]:
    """A full name and its reversed order: banks write "Valcsev Dániel" or "Dániel Valcsev"."""
    parts = name.split()
    out = [name.strip()]
    if len(parts) == 2:
        out.append(f"{parts[1]} {parts[0]}")
    return out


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
        self._compiled: re.Pattern[str] | None = None
        self._compiled_size = -1
        self._lookup: dict[str, str] = {}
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
        pattern, lookup = self._pattern()
        return pattern.sub(lambda m: lookup[m.group(0)], text) if lookup else text

    def _pattern(self) -> tuple[re.Pattern[str], dict[str, str]]:
        """One regex for every known value, longest first, matched only as a whole word: a short bank
        reference like "2026" must not rewrite dates, a name must not rewrite part of a merchant.
        Each value is also matched in its JSON-escaped form ("D\\u00e1niel"): tool results are JSON."""
        if self._compiled is None or self._compiled_size != len(self._fwd):
            lookup: dict[str, str] = {}
            for value, token in self._fwd.items():
                lookup[value] = token
                lookup.setdefault(json.dumps(value)[1:-1], token)
            alts = "|".join(re.escape(v) for v in sorted(lookup, key=len, reverse=True))
            self._compiled = re.compile(rf"(?<![\w-])(?:{alts})(?![\w-])") if alts else re.compile(r"(?!)")
            self._compiled_size = len(self._fwd)
            self._lookup = lookup
        return self._compiled, self._lookup

    def unmask(self, text: str) -> str:
        if not text:
            return text
        for token, value in sorted(self._rev.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(token, value)
        return text
