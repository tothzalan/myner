from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from myner.core import tools
from myner.core.machine import UserMachine, readonly_copy
from myner.core.tools import ToolContext
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage


@pytest.fixture
def ctx(c):
    co = c.agent_dbs.checkout("alice")
    with co.connect() as conn:
        c.broker.sync("alice", conn)
    machine = UserMachine("alice", c.machines, c.blobs, lambda: readonly_copy(co, None))
    yield ToolContext(
        user_id="alice",
        wake=WakeMessage(user_id="alice", kind="chat", reason="test"),
        checkout=co,
        settings=c.settings,
        machine=machine,
        scheduler=c.scheduler,
        state=c.state,
        blobs=c.blobs,
        gate=c.gate,
        pseudo=Pseudonymiser(ibans=["HU42117730161111101800000000"]),
    )
    machine.close()
    c.agent_dbs.release(co)


def run(ctx, tool, **args):
    out, err = tools.execute(ctx, tool, json.dumps(args, default=str))
    return json.loads(out), err


def test_shell_reads_bank_data_and_masks_ibans(ctx):
    script = (
        "import sqlite3; db = sqlite3.connect('readonly/bank.db');"
        " print(db.execute('select count(*), (select id from bank_accounts), "
        "(select id from bank_transactions) from bank_transactions').fetchone())"
    )
    res, err = run(ctx, "shell", command=f'python3 -c "{script}"')
    assert not err and res["exit_code"] == 0, res
    assert "ACCOUNT_" in res["stdout"] and "TXN_" in res["stdout"]
    assert "HU42" not in res["stdout"]  # the real IBAN never reaches the machine or model


def test_shell_reports_failures_and_timeouts(ctx):
    res, err = run(ctx, "shell", command="echo oops >&2; exit 3")
    assert not err and res["exit_code"] == 3 and "oops" in res["stderr"]
    res, _ = run(ctx, "shell", command="sleep 5", timeout_s=1)
    assert res["exit_code"] == 124 and "Timed out" in res["stderr"]


def test_edit_file_create_view_replace_insert(ctx):
    res, err = run(ctx, "edit_file", command="create", path="tools/hello.py", file_text='"""Say hi."""\nprint("hi")\n')
    assert not err, res
    res, err = run(ctx, "edit_file", command="str_replace", path="tools/hello.py", old_str='"hi"', new_str='"hello"')
    assert not err, res
    res, err = run(ctx, "edit_file", command="insert", path="tools/hello.py", insert_line=1, insert_text="import sys")
    assert not err, res
    res, _ = run(ctx, "edit_file", command="view", path="tools/hello.py")
    assert res["content"] == '     1\t"""Say hi."""\n     2\timport sys\n     3\tprint("hello")'
    res, _ = run(ctx, "shell", command="python3 tools/hello.py")
    assert res["stdout"] == "hello\n"
    res, _ = run(ctx, "edit_file", command="view", path=".")
    assert "./tools/hello.py" in res["listing"]
    res, err = run(ctx, "edit_file", command="str_replace", path="tools/hello.py", old_str="nothing", new_str="x")
    assert err and "exactly once" in res["error"]


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "~/.ssh/id", "readonly/bank.db", "readonly/memories/x.md"])
def test_edit_file_stays_in_home_and_off_readonly(ctx, path):
    res, err = run(ctx, "edit_file", command="create", path=path, file_text="x")
    assert err, path


def test_save_dashboard_from_a_file_on_the_machine(ctx):
    spec = {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"values": [{"n": 1}]},
        "mark": "bar",
        "encoding": {"y": {"field": "n", "type": "quantitative"}},
    }
    run(ctx, "edit_file", command="create", path="out/chart.json", file_text=json.dumps(spec))
    saved, err = run(ctx, "save_dashboard", name="txn-count", title="Transactions", from_file="out/chart.json")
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
