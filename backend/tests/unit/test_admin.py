"""The admin page's API: demo overlay and scenarios, run traces, and who may use it (local vs cloud)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from myner.api import app as api
from myner.core import demo, market_data
from myner.core.product import Source, SourceStore, consent_until
from tests.conftest import ScriptedModel, answer, call, with_llm
from tests.unit.test_platform import connect_with_watcher
from tests.unit.test_wake_and_api import drain


@pytest.fixture
def client(c):
    api.app.dependency_overrides[api.container] = lambda: c
    with TestClient(api.app) as cl:
        yield cl
    api.app.dependency_overrides.clear()


def rows(c, sql: str, args: tuple = ()) -> list[tuple]:
    co = c.agent_dbs.checkout("alice")
    try:
        conn = co.connect()
        out = [tuple(r) for r in conn.execute(sql, args).fetchall()]
        conn.close()
        return out
    finally:
        c.agent_dbs.release(co)


def balance(c) -> float:
    return sum(r[0] for r in rows(c, "SELECT amount FROM bank_balances"))


def test_scenarios_need_bank_data(c, client):
    assert client.post("/dev/users/alice/admin/scenarios/salary").status_code == 409
    assert client.post("/dev/users/alice/admin/scenarios/nope").status_code == 404
    names = [s["name"] for s in client.get("/dev/admin/scenarios").json()]
    assert names == ["adobe", "spotify_rise", "bank_fees", "price_rise", "impulse_spree", "hidden_fee", "salary"]


def test_expiry_simulator_only_changes_fixture_sources(c, client):
    missing = client.post("/dev/users/alice/admin/sources/src-ing/expiry", json={"days_until_expiry": 6})
    assert missing.status_code == 404
    source = SourceStore(c.state).put(
        "alice", Source(id="src-ing", bank="ing", name="ING", valid_until=consent_until(), mock=True)
    )
    SourceStore(c.state).put(
        "alice", Source(id="src-real", bank="revolut", name="Revolut", valid_until=consent_until(), mock=False)
    )
    real = client.post("/dev/users/alice/admin/sources/src-real/expiry", json={"days_until_expiry": 6})
    assert real.status_code == 409

    soon = client.post(f"/dev/users/alice/admin/sources/{source.id}/expiry", json={"days_until_expiry": 6})
    assert soon.status_code == 200 and soon.json()["status"] == "reconfirm"

    expired = client.post(f"/dev/users/alice/admin/sources/{source.id}/expiry", json={"days_until_expiry": -1})
    assert expired.status_code == 200 and expired.json()["status"] == "expired"

    stored = SourceStore(c.state).get("alice", source.id)
    assert stored and stored.status == "expired"


def test_salary_scenario_arrives_as_new_bank_data_and_clears_out(c, client):
    connect_with_watcher(c)
    before = balance(c)
    with_llm(c, ScriptedModel(steps=[answer("ok")] * 10))
    r = client.post("/dev/users/alice/admin/scenarios/salary").json()
    (txn,) = r["added"]
    assert txn["id"].startswith("demo-") and txn["category"] == "salary"
    # Picking a scenario puts the row in Otis's data quietly: nothing wakes.
    assert r["wake_id"] is None and drain(c) == []
    assert rows(c, "SELECT 1 FROM bank_transactions WHERE id = ?", (txn["id"],)) == [(1,)]
    bank = client.get("/dev/users/alice/admin/bank").json()
    assert bank["unannounced"] == 1 and next(t for t in bank["transactions"] if t["id"] == txn["id"])["quiet"]

    # Waking Otis announces it as new, so the payday flow runs as it would for a real salary.
    assert client.post("/dev/users/alice/admin/wake").json()["announced"] == 1
    out = drain(c)
    assert any(m.kind == "event" and m.reason == "salary.detected" for m, _ in out)
    assert client.get("/dev/users/alice/admin/bank").json()["unannounced"] == 0
    assert rows(c, "SELECT category FROM bank_transactions WHERE id = ?", (txn["id"],)) == [("salary",)]
    assert balance(c) == pytest.approx(before + txn["amount"])

    bank = client.get("/dev/users/alice/admin/bank").json()
    assert bank["demo_changes"] == 1
    assert next(t for t in bank["transactions"] if t["id"] == txn["id"])["source"] == "added"

    client.delete("/dev/users/alice/admin/bank/demo")
    drain(c)
    assert rows(c, "SELECT 1 FROM bank_transactions WHERE id = ?", (txn["id"],)) == []
    assert balance(c) == pytest.approx(before)
    assert client.get("/dev/users/alice/admin/bank").json()["demo_changes"] == 0


def test_every_scenario_adds_demo_rows_in_the_accounts_currency(c, client):
    connect_with_watcher(c)
    with_llm(c, ScriptedModel(steps=[answer("ok")] * 40))
    scenes = (("hidden_fee", 1), ("impulse_spree", 6), ("adobe", 3), ("spotify_rise", 4), ("bank_fees", 3))
    for name, n in scenes:
        added = client.post(f"/dev/users/alice/admin/scenarios/{name}").json()["added"]
        assert len(added) == n and all(t["id"].startswith("demo-") and t["amount"] < 0 for t in added)
    assert rows(c, "SELECT count(*) FROM bank_transactions WHERE id LIKE 'demo-%'") == [(17,)]


def test_the_price_rise_raises_the_latest_charge_instead_of_adding_one(c, client):
    connect_with_watcher(c)
    total = rows(c, "SELECT count(*) FROM bank_transactions")
    (edited,) = client.post("/dev/users/alice/admin/scenarios/price_rise").json()["added"]
    assert not edited["id"].startswith("demo-") and rows(c, "SELECT count(*) FROM bank_transactions") == total
    history = rows(
        c,
        "SELECT amount FROM bank_transactions WHERE counterparty = ? ORDER BY booking_date",
        (edited["counterparty"],),
    )
    assert history[-1] == (edited["amount"],) and len({a for (a,) in history[:-1]}) == 1
    assert edited["amount"] < history[0][0]  # dearer than every earlier month
    bank = client.get("/dev/users/alice/admin/bank").json()
    assert bank["unannounced"] == 1
    assert client.post("/dev/users/alice/admin/wake").json()["announced"] == 1


def test_the_adobe_scenario_charges_the_hungarian_price_every_month(c, client):
    connect_with_watcher(c)
    added = client.post("/dev/users/alice/admin/scenarios/adobe?wake=true").json()["added"]
    cur = added[0]["currency"]
    assert {t["counterparty"] for t in added} == {"Adobe"} and {t["category"] for t in added} == {"subscription"}
    assert {t["amount"] for t in added} == {-demo._from_huf(demo.adobe_hungary_huf(c), cur)}
    # The same Hungarian price the EU country comparison starts from, so the two tell one story.
    hu = market_data.evaluate_eu_subscription_savings(market_data.store_for(c.settings), subscriptions=["Adobe"])
    assert demo.adobe_hungary_huf(c) == hu["baseline_monthly_total_huf"] == 16910
    assert len({t["booking_date"] for t in added}) == 3


def test_a_scene_goes_in_quietly_and_no_sync_turns_it_into_news(c, client):
    """The demo adds Adobe; Otis finds it the next time he runs, but nothing wakes him until asked."""
    connect_with_watcher(c)
    r = client.post("/dev/users/alice/admin/scenarios/adobe").json()
    assert r["wake_id"] is None and c.queue.pending() == 0
    assert rows(c, "SELECT count(*) FROM bank_transactions WHERE id LIKE 'demo-%' AND counterparty = 'Adobe'") == [(3,)]

    # A later sync finds the rows already there: no transactions.new, no agent run.
    client.post("/dev/users/alice/admin/sync")
    assert [(m.kind, o.detail) for m, o in drain(c)] == [("bank_sync", "0 new transactions")]
    assert client.get("/dev/users/alice/admin/bank").json()["unannounced"] == 3


def test_spotify_doubles_and_bank_fees_name_the_bank(c, client):
    connect_with_watcher(c)
    spotify = client.post("/dev/users/alice/admin/scenarios/spotify_rise").json()["added"]
    cur = spotify[0]["currency"]
    by_date = sorted(spotify, key=lambda t: t["booking_date"])
    before, now = demo.spotify_prices(c)
    old, new = -demo._from_huf(before, cur), -demo._from_huf(now, cur)
    assert [t["amount"] for t in by_date] == [old, old, old, new] and abs(new) > abs(old)
    assert (before, now) == (1790, 2190)  # Spotify Premium HU in the GeoPriced snapshot, and a realistic rise

    fees = client.post("/dev/users/alice/admin/scenarios/bank_fees").json()["added"]
    pkg = demo.bank_package(c, "alice")
    assert {t["category"] for t in fees} == {"bank_fee"} and {t["counterparty"] for t in fees} == {pkg["bank"]}
    assert "Részvénytársaság" not in pkg["bank"] and pkg["rank"] == demo.BANK_PACKAGE_RANK
    assert len(fees) == 3 and {t["description"] for t in fees} == {
        f"{pkg['package_name']} account package, monthly fee"
    }
    # A real package from the MNB snapshot, dearer than the cheapest one the comparison will offer.
    profiles = {p["slug"]: p for p in market_data.store_for(c.settings).bank_packages()["profiles"]}
    cheapest = profiles[pkg["profile"]]["packages"][0]
    assert cheapest["annual_fee_huf"] < pkg["annual_fee_huf"]
    assert {t["amount"] for t in fees} == {-demo._from_huf(round(pkg["annual_fee_huf"] / 12), fees[0]["currency"])}


def test_edit_hide_and_restore_a_real_transaction(c, client):
    connect_with_watcher(c)
    with_llm(c, ScriptedModel(steps=[answer("ok")] * 10))
    tid, amount = rows(c, "SELECT id, amount FROM bank_transactions WHERE amount < 0 LIMIT 1")[0]
    before = balance(c)

    r = client.patch(f"/dev/users/alice/admin/bank/transactions/{tid}", json={"amount": amount - 10, "category": "x"})
    assert r.status_code == 202
    drain(c)
    assert rows(c, "SELECT amount, category FROM bank_transactions WHERE id = ?", (tid,)) == [(amount - 10, "x")]
    assert balance(c) == pytest.approx(before - 10)
    row = next(t for t in client.get("/dev/users/alice/admin/bank").json()["transactions"] if t["id"] == tid)
    assert row["source"] == "edited" and row["original"]["amount"] == amount

    client.post(f"/dev/users/alice/admin/bank/transactions/{tid}/hide")
    drain(c)
    assert rows(c, "SELECT 1 FROM bank_transactions WHERE id = ?", (tid,)) == []
    bank = client.get("/dev/users/alice/admin/bank").json()
    assert [t["id"] for t in bank["hidden"]] == [tid] and bank["hidden"][0]["amount"] == amount  # the bank's row

    client.post(f"/dev/users/alice/admin/bank/transactions/{tid}/restore")
    drain(c)
    assert rows(c, "SELECT amount, category FROM bank_transactions WHERE id = ?", (tid,))[0][0] == amount
    assert balance(c) == pytest.approx(before)
    assert client.patch("/dev/users/alice/admin/bank/transactions/missing", json={"amount": 1}).status_code == 404


def test_a_run_trace_keeps_what_the_llm_saw_and_the_real_values(c, client):
    connect_with_watcher(c)
    with_llm(
        c,
        ScriptedModel(
            steps=[
                call("shell", command="sqlite3 readonly/bank.db 'select count(*) from bank_transactions'"),
                answer("You have some payments."),
            ]
        ),
    )
    client.post("/users/alice/chat", json={"message": "How many payments?"})
    drain(c)
    feed = client.get("/dev/users/alice/admin/feed").json()
    chat = next(w for w in feed["wakes"] if w["kind"] == "chat")
    assert chat["has_trace"]
    assert not next(w for w in feed["wakes"] if w["kind"] == "bank_sync")["has_trace"]
    assert any(i["kind"] == "chat_reply" for i in feed["inbox"])

    t = client.get(f"/dev/users/alice/admin/traces/{chat['wake_id']}").json()
    assert t["status"] == "done" and "How many payments?" in t["context"]["real"]
    assert t["instructions"]
    (tool,) = [e for e in t["events"] if e["type"] == "tool"]
    assert tool["tool"] == "shell" and tool["status"] in ("done", "error") and tool["output"]["masked"]
    assert [e["tool_calls"] for e in t["events"] if e["type"] == "model"][0] == ["shell"]
    assert t["result"]["text"] == "You have some payments." and t["result"]["turns"] == 2
    assert client.get("/dev/users/alice/admin/traces/nope").status_code == 404


def test_overview_and_machine(c, client):
    connect_with_watcher(c)
    o = client.get("/dev/users/alice/admin/overview").json()
    assert o["env"] == "memory" and o["counts"]["watchers"] == 1 and o["counts"]["tools"] == 1
    assert "Fixture" in o["bank"]
    files = client.get("/dev/users/alice/admin/machine").json()
    assert files[0]["path"] == "tools/count.py" and "Counts payments" in files[0]["text"]


def test_page_is_served_locally(client):
    r = client.get("/admin")
    assert r.status_code == 200 and "<title>Otis, live</title>" in r.text


def test_no_authentication_anywhere(c, monkeypatch):
    """Hackathon demo: the app, the admin page and the bank-connect pages all work without a token."""
    from myner.api import deps

    monkeypatch.setattr(deps, "get_container", lambda: c)
    c.settings = c.settings.model_copy(update={"env": "cloud"})
    with TestClient(api.app) as cl:
        for path in ("/health", "/banks", "/users/alice/settings", "/admin", "/dev/users/alice/admin/overview"):
            assert cl.get(path).status_code == 200, path
        assert cl.get("/mock-bank/consent?session=nope").status_code == 404  # unknown session, not 401


def test_sync_route_queues_a_bank_sync(c, client):
    r = client.post("/dev/users/alice/admin/sync")
    assert r.status_code == 202
    (m, _), *_ = drain(c)
    assert m.kind == "bank_sync" and m.id == r.json()["wake_id"]


def test_the_agents_readonly_bank_copy_has_balances(c, client):
    """The first-look plan tells Otis to read bank_balances; the copy on its machine must have it."""
    import sqlite3
    import tempfile
    from pathlib import Path

    from myner.core.machine import readonly_copy

    client.post("/users/alice/bank/sync")
    drain(c)
    co = c.agent_dbs.checkout("alice")
    try:
        data = readonly_copy(co, None)["bank.db"]
    finally:
        c.agent_dbs.release(co)
    path = Path(tempfile.mkdtemp()) / "bank.db"
    path.write_bytes(data)
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT count(*) FROM bank_balances").fetchone()[0] >= 1
    conn.close()
