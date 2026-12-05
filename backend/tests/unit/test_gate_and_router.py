from __future__ import annotations

import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import FallbackExceptionGroup

from myner.core.inbox import mark_active
from myner.llm.pseudonymise import Pseudonymiser
from myner.llm.router import AllProvidersDown, CircuitBreaker, ProviderDown, failover_model, provider_of
from tests.conftest import ScriptedModel, answer, down


def notify(
    c, key: str, body: str = "Your salary arrived; invest 300 toward your retirement goal?", template="reminder"
):
    return c.gate.notify("alice", template=template, title="Salary day", body=body, dedupe_key=key)


def test_gate_budget_dedupe_and_links(c):
    first = notify(c, "a")
    assert first.sent
    c.inbox.feedback("alice", first.item_id, "opened")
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


def _ask(model) -> str:
    out = Agent(model).run_sync("x")
    return provider_of(out.all_messages()[-1])


def test_failover_skips_a_down_provider_and_opens_its_breaker(c):
    dead = ScriptedModel("deepseek", [down("boom")] * 5)
    backup = ScriptedModel("fallback", [answer("hi")] * 5)
    model = failover_model([dead.named(), backup.named()], CircuitBreaker(c.state))
    for _ in range(3):
        assert _ask(model) == "fallback"
    assert len(dead.calls) == 3
    _ask(model)
    assert len(dead.calls) == 3  # breaker open: deepseek skipped


def test_force_fail_and_all_down(c):
    ok = ScriptedModel("deepseek", [answer("hi")])
    model = failover_model([ok.named()], CircuitBreaker(c.state), force_fail={"deepseek"})
    with pytest.raises((FallbackExceptionGroup, ProviderDown)):
        _ask(model)
    assert ok.calls == []
    with pytest.raises(AllProvidersDown):
        failover_model([], CircuitBreaker(c.state))


def test_pseudonymiser_roundtrip():
    p = Pseudonymiser(ibans=["HU42117730161111101800000000"], names=["Alice Example"])
    masked = p.mask("Alice Example paid from HU42117730161111101800000000 to DE89370400440532013000")
    assert "Alice" not in masked and "HU42" not in masked and "DE89" not in masked
    assert "ACCT_1" in masked and "PERSON_1" in masked and "ACCT_2" in masked
    assert p.unmask(masked) == "Alice Example paid from HU42117730161111101800000000 to DE89370400440532013000"


def test_bank_identifiers_are_stably_pseudonymised_and_reversible():
    p = Pseudonymiser(
        account_ids=["account-123"],
        transaction_ids=["transaction-456"],
        scope="alice",
    )
    masked = p.mask("Account account-123 had transaction transaction-456")
    assert "account-123" not in masked and "transaction-456" not in masked
    assert "ACCOUNT_" in masked and "TXN_" in masked
    assert p.unmask(masked) == "Account account-123 had transaction transaction-456"
    stable = Pseudonymiser(
        account_ids=["account-123", "another-account"],
        transaction_ids=["transaction-456", "another-transaction"],
        scope="alice",
    )
    assert stable.mask("account-123") == p.mask("account-123")
    assert stable.mask("transaction-456") == p.mask("transaction-456")
    assert Pseudonymiser(account_ids=["account-123"], scope="bob").mask("account-123") not in masked


def test_gate_sends_one_follow_up_then_waits_for_the_user(c):
    c.settings.notify_daily_budget = 10
    c.settings.notify_weekly_budget = 10
    assert notify(c, "n1", template="insight").sent
    assert notify(c, "n2", template="insight").sent  # the one follow-up
    quiet = notify(c, "n3", template="insight")
    assert not quiet.sent and "not reacted" in quiet.reason
    assert notify(c, "n4", template="alert").sent  # money about to leave still gets through
    mark_active(c.state, "alice")  # the user answered a card or chatted
    assert notify(c, "n5", template="insight").sent
