"""The admin page's API: demo overlay and scenarios, run traces, and who may use it (local vs cloud)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from myner.api import admin as admin_routes
from myner.api import app as api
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
    assert names == ["salary", "price_rise", "hidden_fee", "impulse_spree"]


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
    out = drain(c)
    assert any(m.kind == "event" and m.reason == "salary.detected" for m, _ in out)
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
    for name, n in (("hidden_fee", 3), ("impulse_spree", 6), ("price_rise", 1)):
        added = client.post(f"/dev/users/alice/admin/scenarios/{name}").json()["added"]
        assert len(added) == n and all(t["id"].startswith("demo-") and t["amount"] < 0 for t in added)
    drain(c)
    assert rows(c, "SELECT count(*) FROM bank_transactions WHERE id LIKE 'demo-%'") == [(10,)]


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
    assert r.status_code == 200 and "demo control room" in r.text


def test_cloud_needs_an_admin_token(c, client, monkeypatch):
    monkeypatch.setattr(admin_routes, "get_container", lambda: c)
    c.settings = c.settings.model_copy(update={"env": "cloud"})
    assert c.overlay is None
    for path in ("/admin", "/dev/users/alice/admin/overview", "/dev/admin/scenarios"):
        assert client.get(path).status_code == 404, path
    assert client.post("/dev/users/alice/reset").status_code == 404

    c.settings = c.settings.model_copy(update={"admin_token": "s3cret", "api_token": "app"})
    assert c.overlay is not None
    assert client.get("/admin").status_code == 200  # the page itself holds no data
    assert client.get("/dev/admin/scenarios").status_code == 401
    assert client.get("/dev/admin/scenarios", headers={"X-Myner-Token": "app"}).status_code == 401
    assert client.get("/dev/admin/scenarios", headers={"X-Myner-Token": "s3cret"}).status_code == 200


def test_app_routes_accept_the_app_token_or_the_admin_token(c, monkeypatch):
    """The admin page reads memory and watchers through the app's routes with the admin token."""
    from fastapi import HTTPException

    from myner.api import deps

    monkeypatch.setattr(deps, "get_container", lambda: c)
    c.settings = c.settings.model_copy(update={"env": "cloud", "admin_token": "s3cret", "api_token": "app"})
    assert deps.container("app") is c and deps.container("s3cret") is c
    for bad in (None, "wrong"):
        with pytest.raises(HTTPException) as e:
            deps.container(bad)
        assert e.value.status_code == 401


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
