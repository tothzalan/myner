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
from myner.core.memory import Memory
from myner.core.wake import WakeHandler
from myner.models import WakeMessage, new_id
from myner.ports import ConflictError
from tests.conftest import ScriptedProvider, answer, call, with_llm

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


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")
def test_docker_sandbox_is_offline_and_round_trips_the_db(c, tmp_path):
    image = c.settings.sandbox_image
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
        pytest.skip(f"build the sandbox image first: make images ({image})")
    import sqlite3

    db = tmp_path / "agent.db"
    sqlite3.connect(db).execute("create table t (x)").connection.commit()
    code = (
        "import sqlite3, socket, pandas\n"
        "con = sqlite3.connect(DB_PATH); con.execute('insert into t values (42)'); con.commit()\n"
        "open(OUT_DIR + '/hello.txt', 'w').write('hi')\n"
        "try:\n    socket.create_connection(('1.1.1.1', 53), timeout=2); print('ONLINE')\n"
        "except OSError:\n    print('offline')\n"
    )
    res = c.sandbox.run("it-user", code, db, timeout_s=60)
    assert res.exit_code == 0, res.stderr
    assert res.stdout.strip() == "offline" and res.db_changed and res.files == {"hello.txt": b"hi"}
    assert sqlite3.connect(db).execute("select x from t").fetchone()[0] == 42


def test_full_wake_on_emulator_with_scripted_llm(c):
    """bank sync -> EventBridge -> SQS -> agent run (scripted LLM, real sandbox) -> agent.db in S3 -> inbox."""
    user = f"alice-it-{new_id()[:6]}"
    fixtures = c.settings.fixtures_dir
    (fixtures / f"{user}.json").write_text((fixtures / "alice.json").read_text())
    try:
        drain(c, want=100, timeout=1)
        llm = ScriptedProvider(
            steps=[
                call(
                    "memory",
                    command="create",
                    path="/memories/agent-notes/plan.md",
                    description="Plan",
                    file_text="- emergency fund",
                ),
                call("notify_user", template="insight", title="Hello", body="All set up.", dedupe_key="it"),
                answer("done"),
            ]
        )
        with_llm(c, llm)
        handler = WakeHandler(c)
        assert handler.handle(WakeMessage(user_id=user, kind="bank_sync", reason="it")).status == "done"
        (event,) = drain(c, want=1)
        assert event.reason == "bank.connected"
        assert handler.handle(event).status == "done"
        co = c.memory_dbs.checkout(user)
        assert Memory(co.connect()).get("/memories/agent-notes/plan.md")["content"] == "- emergency fund"
        c.memory_dbs.release(co)
        assert [i.title for i in c.inbox.list(user)] == ["Hello"]
    finally:
        (fixtures / f"{user}.json").unlink()
