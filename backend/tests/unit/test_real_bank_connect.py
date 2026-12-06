"""Connecting a real bank through Enable Banking, end to end against a fake Enable Banking API."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from myner.bank.enable_banking import EnableBankingClient, EnableBankingConfig, EnableBankingSource
from myner.core import connect as bank_connect
from tests.unit.test_platform import client  # noqa: F401  (fixture)
from tests.unit.test_wake_and_api import drain

SESSION = {
    "session_id": "eb-session",
    "accounts": [
        {
            "uid": "acc1",
            "account_id": {"iban": "HU00 1111 2222 1234"},
            "currency": "HUF",
            "name": "Alice Example",
            "product": "Current account",
        }
    ],
}
TXNS = [
    {
        "entry_reference": "t1",
        "booking_date": "2026-11-10",
        "credit_debit_indicator": "CRDT",
        "transaction_amount": {"amount": "650000", "currency": "HUF"},
        "debtor": {"name": "Example Employer Kft"},
        "remittance_information": ["Monthly salary"],
    },
    {
        "entry_reference": "t2",
        "booking_date": "2026-11-12",
        "credit_debit_indicator": "DBIT",
        "transaction_amount": {"amount": "4990", "currency": "HUF"},
        "creditor": {"name": "Netflix"},
        "remittance_information": ["NETFLIX.COM"],
    },
]


class FakeEnableBanking:
    def __init__(self) -> None:
        self.auth_bodies: list[dict] = []
        self.codes: list[str] = []
        self.paths: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        self.paths.append(path)
        if path == "/aspsps":
            return httpx.Response(
                200,
                json={
                    "aspsps": [
                        {"name": "Revolut", "country": "HU", "psu_types": ["personal", "business"], "logo": "l"},
                        {"name": "SumUp", "country": "HU", "psu_types": ["business"]},
                        {"name": "Gránit Bank", "country": "HU", "psu_types": ["personal"]},
                    ]
                },
            )
        if path == "/auth":
            self.auth_bodies.append(json.loads(req.content))
            return httpx.Response(200, json={"url": "https://bank.example/consent?x=1"})
        if path == "/sessions":
            self.codes.append(json.loads(req.content)["code"])
            return httpx.Response(200, json=SESSION)
        if path == "/accounts/acc1/balances":
            return httpx.Response(
                200,
                json={
                    "balances": [
                        {"balance_type": "ITAV", "balance_amount": {"amount": "1", "currency": "HUF"}},
                        {
                            "balance_type": "CLBD",
                            "balance_amount": {"amount": "123456.50", "currency": "HUF"},
                            "reference_date": "2026-12-05",
                        },
                    ]
                },
            )
        if path == "/accounts/acc1/transactions":
            return httpx.Response(200, json={"transactions": TXNS})
        return httpx.Response(404, json={"error": path})


class UnsignedClient(EnableBankingClient):
    """No JWT signing in tests (no key, no cryptography needed)."""

    def _headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer test"}


@pytest.fixture
def fake(c):
    api = FakeEnableBanking()
    cfg = EnableBankingConfig(app_id="test-app", private_key_pem="unused", country="HU")
    http = httpx.Client(base_url="https://api.enablebanking.test", transport=httpx.MockTransport(api))
    c.bank = EnableBankingSource(UnsignedClient(cfg, http=http), c.blobs)
    bank_connect._catalog.clear()
    yield api
    bank_connect._catalog.clear()


def test_real_bank_connects_and_syncs_into_the_agent_db(c, client, fake):  # noqa: F811
    banks = client.get("/banks").json()
    assert [b["name"] for b in banks] == ["Revolut", "Gránit Bank"]  # personal only, popular first
    assert banks[0]["popular"] and banks[0]["id"] == "Revolut" and banks[1]["short"] == "GB"
    assert client.post("/users/alice/sources/connect", json={"bank": "Nope Bank"}).status_code == 422

    start = client.post("/users/alice/sources/connect", json={"bank": "Revolut"}).json()
    sid = start["session_id"]
    assert start["auth_url"] == "https://bank.example/consent?x=1"
    assert start["redirect_url"] == "https://localhost:8000/callback"
    assert start["return_url"].endswith("/enable-banking/return")
    assert fake.auth_bodies[0]["state"] == sid and fake.auth_bodies[0]["aspsp"] == {"name": "Revolut", "country": "HU"}

    # Before the bank answers, finishing is refused.
    assert client.post("/users/alice/sources/callback", json={"session_id": sid}).status_code == 409

    back = client.get(f"/enable-banking/return?state={sid}&code=one-time-code", follow_redirects=False)
    assert back.status_code == 302 and back.headers["location"] == f"otis://connected?session={sid}"
    assert fake.codes == ["one-time-code"]

    fake.paths.clear()
    src = client.post("/users/alice/sources/callback", json={"session_id": sid}).json()
    # Finishing reads the account list from the saved session: no call to the bank, so the app's
    # "connecting" screen doesn't wait on a balance request per account. The sync reads them next.
    assert fake.paths == []
    assert src["id"] == "src-revolut" and src["name"] == "Revolut" and src["mock"] is False
    assert src["accounts"] == [{"id": "acc1", "name": "Current account", "iban_last4": "1234", "currency": "HUF"}]

    drain(c)
    co = c.agent_dbs.checkout("alice")
    try:
        conn = co.connect()
        rows = conn.execute("SELECT amount, currency, category FROM bank_transactions ORDER BY booking_date").fetchall()
        balance = conn.execute("SELECT amount, as_of FROM bank_balances").fetchone()
        conn.close()
    finally:
        c.agent_dbs.release(co)
    assert [(r[0], r[1]) for r in rows] == [(650000.0, "HUF"), (-4990.0, "HUF")]
    assert rows[0][2] == "salary"
    assert tuple(balance) == (123456.5, "2026-12-05")  # the booked balance wins over "available"


def test_bank_refusal_and_stale_links_go_back_to_the_app(c, client, fake):  # noqa: F811
    sid = client.post("/users/alice/sources/connect", json={"bank": "Revolut"}).json()["session_id"]
    denied = client.get(f"/enable-banking/return?state={sid}&error=access_denied", follow_redirects=False)
    assert parse_qs(urlparse(denied.headers["location"]).query)["error"] == ["cancelled"]
    stale = client.get("/enable-banking/return?state=nope&code=x", follow_redirects=False)
    assert parse_qs(urlparse(stale.headers["location"]).query)["error"] == ["expired"]
    assert fake.codes == []


def test_without_enable_banking_the_mock_bank_stays(client):  # noqa: F811
    banks = client.get("/banks").json()
    assert banks[0]["id"] == "ing"
    start = client.post("/users/alice/sources/connect", json={"bank": "ing"}).json()
    assert "/mock-bank/consent" in start["auth_url"] and "redirect_url" not in start


def test_disconnecting_the_bank_stops_reading_it_and_forgets_its_data(c, client, fake):  # noqa: F811
    sid = client.post("/users/alice/sources/connect", json={"bank": "Revolut"}).json()["session_id"]
    client.get(f"/enable-banking/return?state={sid}&code=one-time-code", follow_redirects=False)
    client.post("/users/alice/sources/callback", json={"session_id": sid})
    drain(c)

    def bank_rows() -> int:
        co = c.agent_dbs.checkout("alice")
        try:
            conn = co.connect()
            n = sum(
                conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("bank_transactions", "bank_balances", "bank_accounts")
            )
            conn.close()
            return n
        finally:
            c.agent_dbs.release(co)

    assert bank_rows() > 0
    assert client.delete("/users/alice/sources/src-revolut").status_code == 204
    assert c.blobs.get("users/alice/enable_banking/session.json") is None
    drain(c)
    assert bank_rows() == 0
    # The app's refresh after disconnecting reads nothing from the bank.
    client.post("/users/alice/bank/sync")
    drain(c)
    assert bank_rows() == 0


def test_sample_data_works_before_a_real_bank_is_connected(c, client, fake):  # noqa: F811
    """With Enable Banking configured and no session yet, "Look around with sample data" reads the fixture
    bank (it used to fail with a 500); once the user connects, syncs read the real bank."""
    from myner.bank.sample import SampleOrRealBank

    r = client.post("/dev/users/alice/sample-data")
    assert r.status_code == 200 and r.json()["transactions"] > 0
    bank = c.overlay.inner
    assert isinstance(bank, SampleOrRealBank) and bank._pick("alice")[0] is bank.fixture
    assert bank._pick("carol")[0] is bank.real  # no sample flag: still the real bank
    c.bank.save_session("alice", {"session_id": "s1", "accounts": []})
    assert bank._pick("alice")[0] is bank.real


def test_sample_connect_goes_through_the_live_first_look(c, client, fake):  # noqa: F811
    """The hidden demo menu's sample data connects like a real bank: a mock source, a sync, and a first
    sync that wakes Otis for the first look, while the facts endpoint fills the Connected screen."""
    assert client.get("/users/alice/first-look/facts").json()["ready"] is False
    r = client.post("/dev/users/alice/sample-data/connect")
    assert r.status_code == 200, r.text
    src = r.json()
    assert src["id"] == "src-sample" and src["mock"] is True
    assert {a.get("currency") for a in src["accounts"]} == {"HUF"}

    drain(c)
    facts = client.get("/users/alice/first-look/facts").json()
    assert facts["ready"] is True and facts["currency"] == "HUF" and facts["transactions"] > 50
    assert facts["payday"]["day"] == 10
    by_name = {r["counterparty"]: r for r in facts["recurring"]}
    assert by_name["Netflix"]["amount"] == 4490 and by_name["Netflix"]["previous"] == 3490
    assert by_name["HBO Max"]["previous"] is None and "Sample Bank" in by_name
    # The first sync woke Otis; if his run wrote no story, the plain fallback did, so onboarding never waits.
    story = client.get("/users/alice/stories/latest", params={"kind": "first_look"})
    assert story.status_code == 200 and story.json()
