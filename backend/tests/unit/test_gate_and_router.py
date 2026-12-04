from __future__ import annotations

import pytest

from myner.llm.pseudonymise import Pseudonymiser
from myner.llm.router import AllProvidersDown, CircuitBreaker, LLMRouter
from myner.llm.types import Message, ProviderError
from tests.conftest import ScriptedProvider, answer


def notify(
    c, key: str, body: str = "Your salary arrived; invest 300 toward your retirement goal?", template="reminder"
):
    return c.gate.notify("alice", template=template, title="Salary day", body=body, dedupe_key=key)


def test_gate_budget_dedupe_and_links(c):
    assert notify(c, "a").sent
    dup = notify(c, "a")
    assert not dup.sent and "duplicate" in dup.reason
    assert not notify(c, "b", body="Check www.example.com for a deal").sent
    assert not notify(c, "c", template="spam").sent
    assert notify(c, "d").sent  # daily budget is 2 in the test settings
    over = notify(c, "e")
    assert not over.sent and "budget" in over.reason
    assert len(c.inbox.list("alice")) == 2


def test_gate_backs_off_after_dismissals_and_respects_mute(c):
    c.settings.notify_daily_budget = 10
    c.settings.notify_weekly_budget = 10
    for i in range(3):
        d = notify(c, f"k{i}", template="insight")
        c.inbox.feedback("alice", d.item_id, "dismissed")
    assert "backing off" in notify(c, "k9", template="insight").reason
    d = notify(c, "m1", template="alert")
    c.inbox.feedback("alice", d.item_id, "muted")
    assert "muted" in notify(c, "m2", template="alert").reason


def test_router_fails_over_and_opens_breaker(c):
    down = ScriptedProvider("deepseek", [ProviderError("boom")] * 5)
    backup = ScriptedProvider("fallback", [answer("hi")] * 5)
    router = LLMRouter([down, backup], CircuitBreaker(c.state))
    for _ in range(3):
        assert router.complete([Message("user", "x")], []).provider == "fallback"
    assert len(down.calls) == 3
    router.complete([Message("user", "x")], [])
    assert len(down.calls) == 3  # breaker open: deepseek skipped


def test_router_force_fail_and_all_down(c):
    ok = ScriptedProvider("deepseek", [answer("hi")])
    router = LLMRouter([ok], CircuitBreaker(c.state), force_fail={"deepseek"})
    with pytest.raises(AllProvidersDown):
        router.complete([Message("user", "x")], [])
    assert ok.calls == []


def test_pseudonymiser_roundtrip():
    p = Pseudonymiser(ibans=["HU42117730161111101800000000"], names=["Alice Example"])
    masked = p.mask("Alice Example paid from HU42117730161111101800000000 to DE89370400440532013000")
    assert "Alice" not in masked and "HU42" not in masked and "DE89" not in masked
    assert "ACCT_1" in masked and "PERSON_1" in masked and "ACCT_2" in masked
    assert p.unmask(masked) == "Alice Example paid from HU42117730161111101800000000 to DE89370400440532013000"
