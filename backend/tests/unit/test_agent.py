"""The Pydantic AI loop: limits, the repeat guard and per-wake tools."""

from __future__ import annotations

import time

from myner.core.memory import Memory
from myner.core.product import OnboardingProfileIn, OnboardingProfileStore
from myner.core.wake import WakeHandler
from myner.models import WakeMessage
from tests.conftest import ScriptedModel, answer, call, with_llm


def chat(c, text: str = "hi") -> str:
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": text})
    assert WakeHandler(c).handle(msg).status == "done"
    return c.inbox.list("bob")[0].body


def test_max_turns_stops_the_run(c):
    c.settings.max_turns_chat = 3
    with_llm(c, ScriptedModel(steps=[call("recent_chats", limit=n) for n in range(1, 10)]))
    assert chat(c) == "(run stopped: max_turns)"


def test_chat_budget_allows_a_longer_tool_sequence(c):
    steps = [call("recent_chats", limit=n) for n in range(1, 20)] + [answer("done")]
    with_llm(c, ScriptedModel(steps=steps))
    assert chat(c) == "done"


def test_deadline_stops_the_run(c):
    c.settings.run_timeout_s = 0.3
    counter = iter(range(1, 50))

    def slow(_):
        time.sleep(0.2)
        return call("recent_chats", limit=next(counter))

    with_llm(c, ScriptedModel(steps=[slow] * 10))
    assert chat(c) == "(run stopped: deadline)"


def test_repeated_identical_calls_are_refused(c):
    llm = with_llm(c, ScriptedModel(steps=[call("recent_chats", limit=5)] * 4 + [answer("done")]))
    assert chat(c) == "done"
    assert "repeated too often" in llm.calls[4][-1].content  # the 4th identical call (max 3)


def test_tools_are_chosen_per_wake(c):
    llm = with_llm(c, ScriptedModel(steps=[answer("a"), answer("b")]))
    chat(c)
    assert {"memory", "search_chats", "notify_user"} <= set(llm.tools[0])
    co = c.memory_dbs.checkout("bob")
    conn = co.connect()
    with conn:
        Memory(conn).set_setting("chat_search", "0")
    conn.close()
    c.memory_dbs.commit(co)
    chat(c, "again")
    assert "search_chats" not in llm.tools[1] and "memory" in llm.tools[1]


def test_questionnaire_profile_is_in_agent_context(c):
    profile = OnboardingProfileIn(
        name="Sam",
        age_group="25-34",
        current_situation="Student",
        spending_habits="I don't really track my spending",
        financial_goals=["Build an emergency fund"],
        app_values=["Help me avoid impulse purchases", "Find ways to save money", "Track subscriptions"],
    )
    OnboardingProfileStore(c.state).put("bob", profile)
    llm = with_llm(c, ScriptedModel(steps=[answer("I'll keep your goal in mind.")]))
    chat(c, "help me understand my spending")
    prompt = next(message.content for message in llm.calls[0] if message.role == "user")
    assert "Self-reported onboarding profile" in prompt
    assert "Sam" in prompt and "Build an emergency fund" in prompt and "Help me avoid impulse purchases" in prompt
    assert "not verified" in prompt
