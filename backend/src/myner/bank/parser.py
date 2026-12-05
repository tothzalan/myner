"""Deterministic parsing, normalisation, and monthly spending analysis for Enable Banking data.

Pure-Python (stdlib only) so it runs both inside the backend/Lambda runtime and offline
without requiring pandas/matplotlib. No LLM touches numeric aggregations.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from myner.models import Transaction

PROCESSORS = {
    "simplep",
    "otpmobl",
    "helopay",
    "sumup",
    "paypal",
    "sq",
    "zettle",
    "barion",
    "revolut",
}

BRAND_CATEGORIES: dict[str, str] = {
    "spar": "groceries",
    "interspar": "groceries",
    "lidl": "groceries",
    "tesco": "groceries",
    "aldi": "groceries",
    "penny": "groceries",
    "cba": "groceries",
    "auchan": "groceries",
    "dm": "shopping",
    "rossmann": "shopping",
    "muller": "shopping",
    "ikea": "shopping",
    "decathlon": "shopping",
    "zara": "shopping",
    "amazon": "shopping",
    "tiger": "shopping",
    "benu": "shopping",
    "mcd": "takeaway",
    "wolt": "takeaway",
    "foodpanda": "takeaway",
    "foodora": "takeaway",
    "bolt": "transport",
    "uber": "transport",
    "budapestgo": "transport",
    "mav": "transport",
    "wizzair": "transport",
    "ryanair": "transport",
    "booking": "transport",
    "netflix": "subscription",
    "spotify": "subscription",
    "apple": "subscription",
    "google": "subscription",
    "one": "utilities",
}

BRANDS = set(BRAND_CATEGORIES)

STOPWORDS = {
    "kft",
    "zrt",
    "nyrt",
    "bt",
    "ltd",
    "gmbh",
    "inc",
    "hu",
    "com",
    "www",
    "budapest",
    "bp",
    "sz",
    "app",
    "the",
    "to",
    "from",
    "for",
    "o",
    "nkiszolg",
    "onkiszolg",
}

DEFAULT_ALIASES: list[tuple[str, str]] = [
    (r"^(m\?v|máv|mav)|vimpay\.mav|mav-sta", "mav"),
    (r"interactiv", "interactive brokers"),
    (r"kincst", "magyar allamkincstar"),
]

EXCHANGE_RE = re.compile(r"^\s*exchanged to", re.I)
SAVINGS_RE = re.compile(r"savings account|vault", re.I)
INVESTMENT_RE = re.compile(r"interactiv|kincst", re.I)
TOPUP_RE = re.compile(r"^top-up by", re.I)
INTERNAL_RE = re.compile(r"balance migration", re.I)
UNNAMED_RE = re.compile(r"MB:([0-9a-f]{8})[0-9a-f-]*", re.I)
SALARY_RE = re.compile(r"\b(salary|payroll|fizu|munkab[eé]r|b[eé]r)\b", re.I)
UTILITIES_RE = re.compile(r"\b(vodafone|telekom|yettel|digi|mvm|elm[uű]|f[oő]g[aá]z|internet|mobile)\b", re.I)

STRONG_FEE_RE = re.compile(
    r"\b(?:fee|fees|charge|charges|commission)\b"
    r"|jutalék|jutalek|kezelési költség|kezelesi koltseg"
    r"|számlavezet|szamlavezet|kártyadíj|kartyadij|átutalási díj|atutalasi dij"
    r"|készpénzfelvét|keszpenzfelvet",
    re.I,
)
WEAK_FEE_RE = re.compile(r"díj|dij", re.I)


@dataclass
class Rules:
    owner_aliases: list[str]
    merchant_overrides: dict[str, str]
    aliases: list[tuple[str, str]]


def load_rules(path: Path | None = None) -> Rules:
    data: dict[str, Any] = {}
    if path is not None and path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    return Rules(
        owner_aliases=list(data.get("owner_aliases") or []),
        merchant_overrides=dict(data.get("merchant_overrides") or {}),
        aliases=[(p, k) for p, k in (data.get("aliases") or [])],
    )


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def name_tokens(name: str) -> set[str]:
    return set(re.findall(r"[a-z]+", strip_accents(name or "").lower()))


def is_owner(name: str, owners: set[str]) -> bool:
    if not name:
        return False
    flat = re.sub(r"[^a-z]", "", strip_accents(name).lower())
    for owner in owners:
        toks = name_tokens(owner)
        if toks and (
            toks <= name_tokens(name) or flat in {"".join(p) for p in (sorted(toks), sorted(toks, reverse=True))}
        ):
            return True
    return False


def raw_merchant(text: str) -> str:
    cleaned = re.sub(r"^\s*(refund from|payment from|to|from)\s+", "", text.strip(), flags=re.I)
    if "*" in cleaned:
        head, tail = cleaned.split("*", 1)
        cleaned = tail if head.strip().lower() in PROCESSORS else head
    return cleaned.strip()


def merchant_key(text: str, aliases: list[tuple[str, str]] | None = None) -> str:
    unnamed = UNNAMED_RE.search(text)
    if unnamed:
        return f"unknown recipient {unnamed.group(1).lower()}"
    low = text.lower()
    for pattern, key in (aliases or []) + DEFAULT_ALIASES:
        if re.search(pattern, low):
            return key
    s = strip_accents(low).replace("'", "").replace("?", "")
    s = re.sub(r"\d+", " ", s)
    s = re.sub(r"[^a-z\s]", " ", s)
    words = [w for w in s.split() if w not in STOPWORDS and len(w) > 1]
    if not words:
        return ""
    if words[0] in BRANDS:
        return words[0]
    return " ".join(words[:2])


def classify_kind(
    code: str,
    direction: str | None,
    counterparty: str,
    text: str,
    cp_iban: str | None,
    owners: set[str],
    ibans: set[str],
) -> str:
    if code == "EXCHANGE" or EXCHANGE_RE.match(text):
        return "exchange"
    if SAVINGS_RE.search(text):
        return "savings"
    if INVESTMENT_RE.search(f"{counterparty} {text}"):
        return "investment"
    if code == "CARD_REFUND":
        return "refund"
    if code == "ATM":
        return "cash"
    if code in ("CARD_PAYMENT", "REV_PAYMENT"):
        return "spend"
    if TOPUP_RE.match(text):
        return "topup"
    if INTERNAL_RE.search(text) or is_owner(counterparty, owners) or (cp_iban and cp_iban in ibans):
        return "internal"
    if direction == "DBIT":
        return "spend"
    return "income"


def infer_category(kind: str, m_key: str, code: str, text: str, counterparty: str, amount: float) -> str:
    combined = f"{counterparty} {text} {code}".strip()
    if kind in ("exchange", "savings", "investment", "topup", "internal", "refund", "cash"):
        return kind
    if amount < 0 and (code == "FEE" or STRONG_FEE_RE.search(combined)):
        return "bank_fee"
    if amount > 0 and SALARY_RE.search(combined):
        return "salary"
    first_word = m_key.split()[0] if m_key else ""
    if first_word in BRAND_CATEGORIES:
        return BRAND_CATEGORIES[first_word]
    if UTILITIES_RE.search(combined):
        return "utilities"
    return kind  # "spend" or "income"


def _fallback_key(raw: dict[str, Any], account_key: str, booking: str, amount: float, counterparty: str) -> str:
    remit = " ".join(raw.get("remittance_information") or [])
    return f"{account_key}|{booking}|{amount}|{counterparty}|{remit}"


def _txn_id(key: str, occurrence: int) -> str:
    """Id for a transaction the bank sent without a reference. The key uses the account's IBAN when known
    (stable across reconnects, unlike the session's account uid) and the counterparty; `occurrence` tells
    apart identical payments on the same day (two 4.50 coffees), in the order the bank listed them."""
    digest = hashlib.sha1(f"{key}|{occurrence}".encode()).hexdigest()[:16]
    return f"eb-{digest}"


def _id_for(
    raw: dict[str, Any], account_key: str, booking: str, amount: float, counterparty: str, seen: Counter[str]
) -> str:
    ref = raw.get("entry_reference") or raw.get("transaction_id")
    if ref:
        return str(ref)
    key = _fallback_key(raw, account_key, booking, amount, counterparty)
    seen[key] += 1
    return _txn_id(key, seen[key])


def parse_transactions(
    raw_txns: list[dict[str, Any]],
    account_id: str,
    *,
    owners: set[str] | None = None,
    own_ibans: set[str] | None = None,
    rules: Rules | None = None,
    account_key: str | None = None,
) -> list[Transaction]:
    """Convert raw Enable Banking transaction objects into normalised myner Transactions.

    `account_key` (the account's IBAN) keys ids of transactions without a bank reference; default account_id.
    """
    rules = rules or Rules([], {}, [])
    owners_set = set(owners or set()) | set(rules.owner_aliases)
    ibans_set = set(own_ibans or set())

    staged: list[dict[str, Any]] = []
    key_raws: dict[str, Counter[str]] = defaultdict(Counter)
    seen_keys: Counter[str] = Counter()

    for t in raw_txns:
        d_str = t.get("booking_date") or t.get("value_date")
        if not d_str:
            continue
        ta = t.get("transaction_amount") or {}
        if "amount" not in ta:
            continue
        direction = t.get("credit_debit_indicator")
        if direction in ("DBIT", "CRDT"):
            amt = abs(float(ta["amount"])) * (-1 if direction == "DBIT" else 1)
        else:  # no indicator: trust the amount's own sign
            amt = float(ta["amount"])
            direction = "DBIT" if amt < 0 else "CRDT"
        currency = str(ta.get("currency") or "EUR")
        code_obj = t.get("bank_transaction_code") or {}
        code = str(code_obj.get("code") or "") if isinstance(code_obj, dict) else str(code_obj)

        side, acct_key = ("creditor", "creditor_account") if direction == "DBIT" else ("debtor", "debtor_account")
        counterparty = str((t.get(side) or {}).get("name") or "")
        cp_iban = (t.get(acct_key) or {}).get("iban")
        text = " ".join(t.get("remittance_information") or []).strip()

        for needle, name in rules.merchant_overrides.items():
            if needle in text:
                counterparty = name

        if code in ("CARD_PAYMENT", "CARD_REFUND", "REV_PAYMENT", "ATM") or is_owner(counterparty, owners_set):
            source = text or counterparty
        else:
            source = counterparty or text

        raw = raw_merchant(source)
        m_key = merchant_key(raw, rules.aliases)
        if m_key and raw:
            key_raws[m_key][raw] += 1

        kind = classify_kind(code, direction, counterparty, text, cp_iban, owners_set, ibans_set)
        category = infer_category(kind, m_key, code, text, counterparty, amt)

        staged.append(
            {
                "id": _id_for(t, account_key or account_id, d_str, amt, counterparty, seen_keys),
                "account_id": account_id,
                "booking_date": date.fromisoformat(d_str),
                "amount": amt,
                "currency": currency,
                "m_key": m_key,
                "counterparty": counterparty or raw,
                "description": text or code,
                "category": category,
            }
        )

    canonical_name = {k: counts.most_common(1)[0][0] for k, counts in key_raws.items()}
    out: list[Transaction] = []
    for row in staged:
        m_key = row["m_key"]
        if m_key.startswith("unknown recipient"):
            merchant = m_key.capitalize()
        elif m_key in canonical_name:
            merchant = canonical_name[m_key]
        else:
            merchant = row["counterparty"] or "Unknown"

        out.append(
            Transaction(
                id=row["id"],
                account_id=row["account_id"],
                booking_date=row["booking_date"],
                amount=row["amount"],
                currency=row["currency"],
                counterparty=merchant,
                description=row["description"],
                category=row["category"],
            )
        )
    return sorted(out, key=lambda tx: tx.booking_date)


SPEND_CATEGORIES = {
    "spend",
    "groceries",
    "takeaway",
    "transport",
    "shopping",
    "subscription",
    "utilities",
    "bank_fee",
    "cash",
}


def monthly_spending(txns: list[Transaction], *, currency: str | None = None) -> list[dict[str, Any]]:
    """Aggregate real spending, income, savings, investing, and fees by YYYY-MM."""
    buckets: dict[str, dict[str, Any]] = {}
    for t in txns:
        if currency and t.currency != currency:
            continue
        month = t.booking_date.strftime("%Y-%m")
        b = buckets.setdefault(
            month,
            {
                "month": month,
                "currency": t.currency,
                "spend": 0.0,
                "refunds": 0.0,
                "income": 0.0,
                "topup": 0.0,
                "savings_net": 0.0,
                "investment_net": 0.0,
                "bank_fees": 0.0,
                "tx_count": 0,
            },
        )
        b["tx_count"] += 1
        cat = t.category or ("spend" if t.amount < 0 else "income")
        if cat == "bank_fee" and t.amount < 0:
            b["bank_fees"] += -t.amount
            b["spend"] += -t.amount
        elif cat in SPEND_CATEGORIES and t.amount < 0:
            b["spend"] += -t.amount
        elif cat == "refund":
            b["refunds"] += t.amount
        elif cat in ("income", "salary"):
            b["income"] += t.amount
        elif cat == "topup":
            b["topup"] += t.amount
        elif cat == "savings":
            b["savings_net"] += -t.amount
        elif cat == "investment":
            b["investment_net"] += -t.amount

    out = []
    for month in sorted(buckets):
        b = buckets[month]
        b["net_spend"] = round(b["spend"] - b["refunds"], 2)
        for k in ("spend", "refunds", "income", "topup", "savings_net", "investment_net", "bank_fees"):
            b[k] = round(b[k], 2)
        out.append(b)
    return out


def detect_recurring(txns: list[Transaction], *, active_days: int = 45) -> list[dict[str, Any]]:
    """Find recurring outflows across >=3 distinct months with stable monthly totals."""
    excluded = ("exchange", "internal", "savings", "investment", "topup", "cash")
    spend_txns = [t for t in txns if t.amount < 0 and (t.category or "spend") not in excluded]
    if not spend_txns:
        return []
    latest = max(t.booking_date for t in spend_txns)
    cutoff = latest - timedelta(days=active_days)

    by_key: dict[str, list[Transaction]] = defaultdict(list)
    for t in spend_txns:
        k = merchant_key(t.counterparty)
        if k:
            by_key[k].append(t)

    results: list[dict[str, Any]] = []
    for key, items in by_key.items():
        by_month: dict[str, float] = defaultdict(float)
        for t in items:
            by_month[t.booking_date.strftime("%Y-%m")] += -t.amount
        months = len(by_month)
        if months < 3:
            continue
        first_m = min(by_month)
        last_m = max(by_month)
        y1, m1 = map(int, first_m.split("-"))
        y2, m2 = map(int, last_m.split("-"))
        span = (y2 - y1) * 12 + (m2 - m1) + 1
        coverage = months / span
        per_month = len(items) / months
        totals = list(by_month.values())
        mid = median(totals)
        similar = sum(1 for v in totals if abs(v - mid) <= 0.25 * mid) / len(totals)
        if coverage >= 0.6 and per_month <= 3 and similar >= 0.7:
            last_dt = max(t.booking_date for t in items)
            results.append(
                {
                    "merchant": items[0].counterparty,
                    "merchant_key": key,
                    "monthly_median": round(mid, 2),
                    "currency": items[-1].currency,
                    "months": months,
                    "coverage": round(coverage, 2),
                    "last_date": last_dt.isoformat(),
                    "active": last_dt >= cutoff,
                }
            )
    return sorted(results, key=lambda r: -r["monthly_median"])


def detect_fees(txns: list[Transaction]) -> dict[str, list[Transaction]]:
    """Split outflows into strong explicit bank fees vs weak 'díj' matches for review."""
    strong: list[Transaction] = []
    weak: list[Transaction] = []
    for t in txns:
        if t.amount >= 0:
            continue
        blob = f"{t.counterparty} {t.description}".strip()
        if t.category == "bank_fee" or STRONG_FEE_RE.search(blob):
            strong.append(t)
        elif WEAK_FEE_RE.search(blob):
            weak.append(t)
    return {"strong": strong, "needs_review": weak}
