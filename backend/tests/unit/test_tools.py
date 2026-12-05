from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from myner.core import tools
from myner.core.tools import ToolContext
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage


@pytest.fixture
def ctx(c):
    co = c.agent_dbs.checkout("alice")
    with co.connect() as conn:
        c.broker.sync("alice", conn)
    yield ToolContext(
        user_id="alice",
        wake=WakeMessage(user_id="alice", kind="chat", reason="test"),
        checkout=co,
        settings=c.settings,
        sandbox=c.sandbox,
        scheduler=c.scheduler,
        state=c.state,
        blobs=c.blobs,
        gate=c.gate,
        pseudo=Pseudonymiser(ibans=["HU42117730161111101800000000"]),
    )
    c.agent_dbs.release(co)


def run(ctx, tool, **args):
    out, err = tools.execute(ctx, tool, json.dumps(args, default=str))
    return json.loads(out), err


def test_sql_own_tables_ok_bank_tables_read_only(ctx):
    res, err = run(ctx, "sql", query="CREATE TABLE goals (name TEXT, target REAL)")
    assert not err and ctx.db_dirty
    run(ctx, "sql", query="INSERT INTO goals VALUES (?, ?)", params=["house", 50000])
    res, err = run(ctx, "sql", query="SELECT * FROM goals")
    assert res["rows"] == [["house", 50000.0]]
    for q in (
        "DELETE FROM bank_transactions",
        "UPDATE bank_accounts SET name='x'",
        "DROP TABLE bank_transactions",
        "ATTACH DATABASE '/tmp/x.db' AS x",
    ):
        res, err = run(ctx, "sql", query=q)
        assert err and "not authorized" in res["error"], q


def test_get_transactions_filters_and_masks(ctx):
    res, err = run(ctx, "get_transactions", category="subscription", limit=500)
    assert not err and res["count"] > 5
    assert {t["category"] for t in res["transactions"]} == {"subscription"}
    accounts, _ = run(ctx, "sql", query="SELECT iban FROM bank_accounts")
    assert accounts["rows"] == [["ACCT_1"]]  # the real IBAN never reaches the model


def test_run_code_sees_db_and_returns_files(ctx):
    code = (
        "import sqlite3, json, os\n"
        "con = sqlite3.connect(DB_PATH)\n"
        "n = con.execute('select count(*) from bank_transactions').fetchone()[0]\n"
        "con.execute('create table notes(key, value)')\n"
        "con.execute(\"insert into notes(key, value) values ('txn_count', ?)\", (str(n),)); con.commit()\n"
        "spec = {'$schema': 'https://vega.github.io/schema/vega-lite/v5.json', 'data': {'values': [{'n': n}]},"
        " 'mark': 'bar', 'encoding': {'y': {'field': 'n', 'type': 'quantitative'}}}\n"
        "open(os.path.join(OUT_DIR, 'chart.json'), 'w').write(json.dumps(spec))\n"
        "print(n)\n"
    )
    res, err = run(ctx, "run_code", code=code)
    assert not err and res["exit_code"] == 0 and res["db_changed"] and "chart.json" in res["files"]
    mem = ctx.checkout.connect().execute("select value from notes where key='txn_count'").fetchone()[0]
    assert mem == res["stdout"].strip()

    saved, err = run(ctx, "save_dashboard", name="txn-count", title="Transactions", from_file="chart.json")
    assert not err and saved["saved"] == "txn-count"
    assert ctx.blobs.get("users/alice/dashboards/txn-count.json") is not None


def test_save_dashboard_rejects_urls_and_non_vega(ctx):
    res, err = run(
        ctx, "save_dashboard", name="x", title="x", spec={"data": {"url": "https://evil"}, "$schema": "vega-lite"}
    )
    assert err and "url" in res["error"]
    res, err = run(ctx, "save_dashboard", name="x", title="x", spec={"mark": "bar"})
    assert err and "Vega-Lite" in res["error"]


def test_schedule_wakeup_limits(ctx):
    soon = datetime.now(UTC) + timedelta(seconds=5)
    res, err = run(ctx, "schedule_wakeup", at=soon.isoformat(), reason="too soon")
    assert err
    later = datetime.now(UTC) + timedelta(days=1)
    res, err = run(ctx, "schedule_wakeup", at=later.isoformat(), reason="check subscriptions", note="run sub_audit")
    assert not err
    assert len(ctx.state.query("user#alice", "sched#")) == 1
    assert len(ctx.scheduler.schedules) == 1


def test_bad_arguments_are_reported_to_the_model(ctx):
    res, err = run(ctx, "notify_user", template="insight")
    assert err and res["error"] == "invalid arguments"
    res, err = tools.execute(ctx, "nope", "{}")
    assert err
