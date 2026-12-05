"""Integration tests against the running AWS Emulator and the Docker sandbox: `make up seed test-int`.

These exercise the exact boto3 adapters that run in the cloud, so local/cloud parity is tested, not assumed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta

import pytest

from myner.config import Settings
from myner.container import build
from myner.core.wake import WakeHandler
from myner.models import WakeMessage, new_id
from myner.ports import ConflictError
from tests.conftest import ScriptedModel, answer, call, with_llm

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("AWS_ENDPOINT_URL"), reason="needs the emulator: make up seed test-int"),
]


@pytest.fixture(scope="module")
def c():
    return build(Settings.from_env())


def drain(c, *, want: int, timeout: float = 15.0) -> list[WakeMessage]:
    got, end = [], time.time() + timeout
    while len(got) < want and time.time() < end:
        for r in c.queue.receive(max_messages=10, wait_s=1):
            got.append(r.message)
            c.queue.ack(r.receipt)
    return got


def test_s3_conditional_writes(c):
    key = f"it/{new_id()}"
    etag = c.blobs.put(key, b"v1", if_absent=True)
    with pytest.raises(ConflictError):
        c.blobs.put(key, b"again", if_absent=True)
    c.blobs.put(key, b"v2", if_match=etag)
    with pytest.raises(ConflictError):
        c.blobs.put(key, b"stale", if_match=etag)
    assert c.blobs.get(key)[0] == b"v2"


def test_dynamodb_state(c):
    pk = f"it#{new_id()}"
    c.state.put({"pk": pk, "sk": "a", "v": 1.5}, if_absent=True)
    with pytest.raises(ConflictError):
        c.state.put({"pk": pk, "sk": "a"}, if_absent=True)
    c.state.put({"pk": pk, "sk": "old", "expires_at": int(time.time()) - 1})
    assert c.state.get(pk, "old") is None  # expiry is enforced on read, before TTL deletes it
    c.state.put({"pk": pk, "sk": "old"}, if_absent=True)  # expired counts as absent
    assert c.state.increment(pk, "n") == 1 and c.state.increment(pk, "n", by=2) == 3
    assert [r["sk"] for r in c.state.query(pk)] == ["old", "n", "a"]
    assert c.state.get(pk, "a")["v"] == 1.5


def test_eventbridge_rule_routes_bank_events_to_the_wake_queue(c):
    drain(c, want=100, timeout=1)
    c.bus.publish("myner.bank", "salary.detected", {"user_id": "it-user", "amount": 1})
    (msg,) = drain(c, want=1)
    assert msg.kind == "event" and msg.reason == "salary.detected" and msg.user_id == "it-user"


def test_scheduler_at_delivers_wake_message(c):
    drain(c, want=100, timeout=1)
    sent = WakeMessage(user_id="it-user", kind="schedule", reason="it")
    c.scheduler.schedule_once(f"it-{new_id()[:12]}", datetime.now(UTC) + timedelta(seconds=3), sent)
    (msg,) = drain(c, want=1, timeout=30)
    assert msg.id == sent.id and msg.kind == "schedule"


def _need_image(c) -> None:
    if shutil.which("docker") is None:
        pytest.skip("needs Docker")
    image = c.settings.sandbox_image
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
        pytest.skip(f"build the machine image first: make images ({image})")


def test_docker_machine_is_offline_keeps_home_and_locks_readonly(c):
    _need_image(c)
    m = c.machines.open("it-user")
    try:
        m.restore(None, {"bank.db": b"not really a db", "memories/goals.md": b"- save 6,000"})
        net = m.run(
            "python -c \"import socket\ntry:\n socket.create_connection(('1.1.1.1', 53), timeout=2); print('ONLINE')"
            "\nexcept OSError:\n print('offline')\"",
            timeout_s=30,
        )
        assert net.stdout.strip() == "offline", net
        assert m.run("echo x > readonly/memories/goals.md", timeout_s=10).exit_code != 0
        assert m.run("rm -rf readonly", timeout_s=10).exit_code != 0
        assert m.run("sqlite3 --version && python -c 'import pandas'", timeout_s=30).exit_code == 0
        before = m.fingerprint()
        m.write_file("tools/hello.py", b'"""Say hello."""\nprint("hello")\n')
        assert m.fingerprint() != before
        home = m.archive()
    finally:
        m.close()
    m2 = c.machines.open("it-user")
    try:
        m2.restore(home, {})
        assert m2.run("python tools/hello.py", timeout_s=30).stdout == "hello\n"
        assert m2.read_file("readonly/memories/goals.md") is None  # never archived
    finally:
        m2.close()


def test_salary_wake_builds_a_tool_on_the_machine_and_nudges_once(c):
    """The demo loop on the emulator and a real Docker machine, with a scripted LLM:
    salary lands -> bank sync -> salary.detected -> the agent writes a script, runs it, keeps it as a tool,
    and sends one nudge. The next salary wake finds the tool already saved."""
    _need_image(c)
    user = f"alice-it-{new_id()[:6]}"
    fixtures = c.settings.fixtures_dir
    (fixtures / f"{user}.json").write_text((fixtures / "alice.json").read_text())
    script = (
        '"""Salary-day check: latest salary and how much could go to the retirement goal."""\n'
        "import sqlite3\n"
        "db = sqlite3.connect('readonly/bank.db')\n"
        "amount, day = db.execute(\"select amount, booking_date from bank_transactions where category='salary'"
        ' order by booking_date desc limit 1").fetchone()\n'
        "print(f'salary {amount:.0f} on {day}; invest {amount * 0.1:.0f}')\n"
    )
    try:
        drain(c, want=100, timeout=1)
        handler = WakeHandler(c)
        assert handler.handle(WakeMessage(user_id=user, kind="bank_sync", reason="it")).status == "done"
        (connected,) = drain(c, want=1)
        with_llm(c, ScriptedModel(steps=[answer("connected")]))
        assert handler.handle(connected).status == "done"

        from myner.devclock import inject_salary

        inject_salary(c, user, 3200.0)
        assert handler.handle(WakeMessage(user_id=user, kind="bank_sync", reason="salary")).status == "done"
        events = drain(c, want=1)
        salary = next(e for e in events if e.reason == "salary.detected")

        def nudge(msgs):
            out = msgs[-1].content
            assert "invest" in out, out
            return call(
                "notify_user",
                template="reminder",
                title="Salary day",
                body="Your salary landed: move 320 to your retirement fund today?",
                dedupe_key="salary-it",
            )

        llm = with_llm(
            c,
            ScriptedModel(
                steps=[
                    call("edit_file", command="create", path="tools/salary_check.py", file_text=script),
                    call("shell", command="python tools/salary_check.py"),
                    nudge,
                    answer("Saved tools/salary_check.py and nudged the user once."),
                ]
            ),
        )
        assert handler.handle(salary).status == "done"
        assert "readonly/bank.db" in llm.calls[0][1].content
        assert [i.title for i in c.inbox.list(user)] == ["Salary day"]

        llm = with_llm(c, ScriptedModel(steps=[answer("Tool already saved.")]))
        handler.handle(WakeMessage(user_id=user, kind="event", reason="salary.detected"))
        assert "tools/salary_check.py: Salary-day check" in llm.calls[0][1].content
    finally:
        (fixtures / f"{user}.json").unlink()
