from __future__ import annotations

import json

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from myner.bank.broker import BankBroker
from myner.bank.enable_banking import (
    EnableBankingClient,
    EnableBankingConfig,
    EnableBankingSource,
    extract_auth_code,
)
from myner.bank.parser import Rules, detect_fees, detect_recurring, monthly_spending, parse_transactions


def _test_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def test_extract_auth_code_from_url_or_raw():
    assert extract_auth_code("abc123") == "abc123"
    assert extract_auth_code("https://localhost:8000/callback?code=xyz789&state=alice") == "xyz789"


def test_parse_transactions_monthly_recurring_and_fees():
    raw = [
        {
            "entry_reference": "t1",
            "booking_date": "2026-09-10",
            "credit_debit_indicator": "CRDT",
            "transaction_amount": {"amount": "450000", "currency": "HUF"},
            "debtor": {"name": "Example Employer Kft"},
            "remittance_information": ["Monthly salary"],
            "bank_transaction_code": {"code": "TRANSFER"},
        },
        {
            "entry_reference": "t2",
            "booking_date": "2026-09-12",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "12500", "currency": "HUF"},
            "creditor": {"name": "SimplePay"},
            "remittance_information": ["simplep*SPAR BUDAPEST 12"],
            "bank_transaction_code": {"code": "CARD_PAYMENT"},
        },
        {
            "entry_reference": "t3",
            "booking_date": "2026-09-28",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "1490", "currency": "HUF"},
            "creditor": {"name": "Example Bank"},
            "remittance_information": ["Számlavezetési díj"],
            "bank_transaction_code": {"code": "FEE"},
        },
        # Recurring subscription across 3 months
        {
            "entry_reference": "t4",
            "booking_date": "2026-09-05",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "3990", "currency": "HUF"},
            "remittance_information": ["Netflix.com"],
            "bank_transaction_code": {"code": "CARD_PAYMENT"},
        },
        {
            "entry_reference": "t5",
            "booking_date": "2026-10-05",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "3990", "currency": "HUF"},
            "remittance_information": ["Netflix.com"],
            "bank_transaction_code": {"code": "CARD_PAYMENT"},
        },
        {
            "entry_reference": "t6",
            "booking_date": "2026-11-05",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "3990", "currency": "HUF"},
            "remittance_information": ["Netflix.com"],
            "bank_transaction_code": {"code": "CARD_PAYMENT"},
        },
        # Excluded from spending: exchange + own-account internal transfer
        {
            "entry_reference": "t7",
            "booking_date": "2026-10-08",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "50000", "currency": "HUF"},
            "remittance_information": ["Exchanged to EUR"],
            "bank_transaction_code": {"code": "EXCHANGE"},
        },
        {
            "entry_reference": "t8",
            "booking_date": "2026-10-09",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "25000", "currency": "HUF"},
            "creditor_account": {"iban": "HU00000000000000000000000001"},
            "remittance_information": ["Own transfer"],
            "bank_transaction_code": {"code": "TRANSFER"},
        },
    ]

    txns = parse_transactions(
        raw,
        "acc-huf",
        owners={"Jane Doe"},
        own_ibans={"HU00000000000000000000000001"},
        rules=Rules([], {}, []),
    )
    by_id = {t.id: t for t in txns}
    assert by_id["t1"].category == "salary"
    assert by_id["t2"].category == "groceries"
    assert by_id["t3"].category == "bank_fee"
    assert by_id["t7"].category == "exchange"
    assert by_id["t8"].category == "internal"

    months = {m["month"]: m for m in monthly_spending(txns, currency="HUF")}
    assert months["2026-09"]["income"] == 450000.0
    assert months["2026-09"]["net_spend"] == 12500 + 1490 + 3990
    assert months["2026-09"]["bank_fees"] == 1490.0
    assert months["2026-10"]["net_spend"] == 3990.0  # exchange & internal excluded

    rec = detect_recurring(txns)
    assert len(rec) == 1
    assert rec[0]["merchant_key"] == "netflix"
    assert rec[0]["monthly_median"] == 3990.0

    fees = detect_fees(txns)
    assert [t.id for t in fees["strong"]] == ["t3"]


def test_enable_banking_source_syncs_into_agent_db(c):
    pytest.importorskip("jwt")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"].startswith("Bearer ")
        if request.url.path == "/aspsps":
            return httpx.Response(200, json={"aspsps": [{"name": "Sandbox Bank", "country": "HU"}]})
        if request.url.path == "/auth":
            return httpx.Response(200, json={"url": "https://bank.example/auth?state=alice"})
        if request.url.path == "/sessions":
            return httpx.Response(
                200,
                json={
                    "session_id": "sess-1",
                    "accounts": [
                        {
                            "uid": "acc-1",
                            "product": "Current HUF",
                            "currency": "HUF",
                            "name": "Alice Example",
                            "account_id": {"iban": "HU42117730161111101800000000"},
                        }
                    ],
                },
            )
        if request.url.path == "/accounts/acc-1/transactions":
            if request.url.params.get("continuation_key") == "p2":
                return httpx.Response(
                    200,
                    json={
                        "transactions": [
                            {
                                "entry_reference": "eb-2",
                                "booking_date": "2026-11-12",
                                "credit_debit_indicator": "DBIT",
                                "transaction_amount": {"amount": "4500", "currency": "HUF"},
                                "remittance_information": ["SPAR BUDAPEST"],
                                "bank_transaction_code": {"code": "CARD_PAYMENT"},
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "continuation_key": "p2",
                    "transactions": [
                        {
                            "entry_reference": "eb-1",
                            "booking_date": "2026-11-10",
                            "credit_debit_indicator": "CRDT",
                            "transaction_amount": {"amount": "500000", "currency": "HUF"},
                            "debtor": {"name": "Acme Kft"},
                            "remittance_information": ["Salary"],
                            "bank_transaction_code": {"code": "TRANSFER"},
                        }
                    ],
                },
            )
        if request.url.path.endswith("/balances"):
            return httpx.Response(200, json={"balances": []})  # a bank that reports no balance
        raise AssertionError(f"unexpected request {request.url}")

    cfg = EnableBankingConfig(app_id="test-app-id", private_key_pem=_test_pem(), bank_name="Sandbox Bank")
    http = httpx.Client(base_url=cfg.base_url, transport=httpx.MockTransport(handler))
    source = EnableBankingSource(EnableBankingClient(cfg, http=http), c.blobs)

    url = source.start_connect("alice")
    assert "bank.example" in url
    source.complete_connect("alice", "https://localhost:8000/callback?code=demo-code&state=alice")

    co = c.agent_dbs.checkout("alice")
    conn = co.connect()
    res = BankBroker(source).sync("alice", conn)
    assert res.first_sync and len(res.new) == 2
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM bank_transactions")}
    assert json.loads(json.dumps(rows["eb-1"]["category"])) == "salary"
    assert rows["eb-2"]["category"] == "groceries"
    conn.close()


def test_balances_for_every_account_are_read_at_once(c):
    pytest.importorskip("jwt")
    import threading

    n = 3
    barrier = threading.Barrier(n, timeout=5)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/balances"):
            barrier.wait()  # only passes if all three balance requests are in flight together
            row = {"balance_type": "CLBD", "balance_amount": {"amount": "10", "currency": "EUR"}}
            return httpx.Response(200, json={"balances": [row]})
        raise AssertionError(f"unexpected request {request.url}")

    cfg = EnableBankingConfig(app_id="test-app-id", private_key_pem=_test_pem(), bank_name="Sandbox Bank")
    http = httpx.Client(base_url=cfg.base_url, transport=httpx.MockTransport(handler))
    source = EnableBankingSource(EnableBankingClient(cfg, http=http), c.blobs)
    source.save_session(
        "alice", {"accounts": [{"uid": f"acc-{i}", "currency": "EUR", "account_id": {}} for i in range(n)]}
    )
    accounts = source.accounts("alice")
    assert [a.id for a in accounts] == ["acc-0", "acc-1", "acc-2"]
    assert all(a.balance == 10.0 for a in accounts)
