"""The platform's pre-run facts (core/briefs.py): deterministic, so the model starts from them."""

from __future__ import annotations

import sqlite3

from myner.config import BACKEND_DIR, Settings
from myner.core import briefs


def bank(rows: list[tuple[str, str, float, str]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE bank_transactions (id TEXT, booking_date TEXT, amount REAL, counterparty TEXT)")
    conn.executemany("INSERT INTO bank_transactions VALUES (?, ?, ?, ?)", rows)
    return conn


def new(id_: str, amount: float, who: str, category: str) -> dict:
    return {"id": id_, "amount": amount, "currency": "HUF", "counterparty": who, "category": category}


def test_a_doubled_subscription_is_a_price_change_even_when_all_its_rows_arrive_at_once():
    conn = bank([(f"s{i}", day, -1000, "Spotify") for i, day in enumerate(("2026-09-06", "2026-10-06", "2026-11-05"))])
    conn.execute("INSERT INTO bank_transactions VALUES ('s3', '2026-12-05', -2000, 'Spotify')")
    out = briefs.new_rows(conn, [new("s3", -2000, "Spotify", "subscription")])
    assert "PRICE CHANGE Spotify: usually 1,000 HUF (3 earlier charges), 2,000 HUF on 2026-12-05" in out
    assert "1,000 HUF a month (up)" in out


def test_a_steady_subscription_and_a_bank_fee_point_at_their_comparison_tools():
    conn = bank([(f"a{i}", f"2026-1{i}-05", -16910, "Adobe") for i in range(3)])
    conn.executemany("INSERT INTO bank_transactions VALUES (?, ?, ?, ?)", [("f1", "2026-12-05", -1176, "UniCredit")])
    out = briefs.new_rows(conn, [new("a2", -16910, "Adobe", "subscription"), new("f1", -1176, "UniCredit", "bank_fee")])
    assert "REGULAR Adobe: 16,910 HUF each time, 3 charges" in out and "find_cheapest_eu_subscription_country" in out
    assert "NEW UniCredit: first charge 1,176 HUF" in out and "compare_bank_account_fees" in out


def test_everyday_spending_is_not_listed():
    conn = bank([("g1", "2026-12-04", -5825.31, "Aldi")])
    assert briefs.new_rows(conn, [new("g1", -5825.31, "Aldi", "groceries")]) == ""


def test_chat_hint_names_the_tool_only_when_the_question_is_about_something_it_covers():
    s = Settings(fixtures_dir=BACKEND_DIR / "fixtures")
    assert "find_cheapest_eu_subscription_country" in briefs.comparison_hint(s, "Can I pay less for Adobe?")
    assert "compare_bank_account_fees" in briefs.comparison_hint(s, "Am I paying too much for my bank account?")
    assert briefs.comparison_hint(s, "How is my spending this week?") == ""
