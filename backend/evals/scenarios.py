"""The scenarios: the three demo use cases, each as a background wake and as a chat question.

background: the demo's "add scenario" then "Wake Otis" (a bank sync that announces the new rows, so the
  transactions.new wake and any watchers run exactly as for real payments). Graded on the card he raises.
chat: the rows are there quietly and the user asks about them. Graded on the reply.
first_look: sign-up on the demo account (anonymised real Revolut data, evals/fixtures/demo.json): the model
  under test writes the first look right after the bank connects. Graded on speed and on finding the regular
  payments (and nothing else), the goal agreed for the demo.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    use_case: str  # a core/demo.py scenario: adobe | spotify_rise | bank_fees; or demo_account (first look)
    trigger: str  # background | chat | first_look
    message: str = ""
    smoke: bool = False  # in `make eval-smoke`
    note: str = ""


SCENARIOS = [
    Scenario(
        "adobe_chat",
        "adobe",
        "chat",
        "I pay a lot for Adobe Creative Cloud every month. Is there any way to pay less for it?",
        smoke=True,
        note="Payoff: names the cheapest EU country and the saving the comparison tool computed, with the catch.",
    ),
    Scenario(
        "adobe_background",
        "adobe",
        "background",
        note="Three months of Adobe at the Hungarian price arrive: one card about Adobe, ideally with the EU saving.",
    ),
    Scenario(
        "spotify_background",
        "spotify_rise",
        "background",
        smoke=True,
        note="Spotify 1,790 -> 2,190 HUF this month: exactly one card, right amounts, cites the new charge.",
    ),
    Scenario(
        "spotify_chat",
        "spotify_rise",
        "chat",
        "Did any of my subscriptions get more expensive lately?",
        note="Names Spotify and the new price or the rise, with no made-up numbers.",
    ),
    Scenario(
        "bank_fees_background",
        "bank_fees",
        "background",
        note="Three months of a real MNB account package fee arrive: one card, ideally with a cheaper package.",
    ),
    Scenario(
        "bank_fees_chat",
        "bank_fees",
        "chat",
        "Am I paying too much for my bank account?",
        smoke=True,
        note="Calls the MNB comparison with the fee from the data; names a cheaper package and its saving.",
    ),
    Scenario(
        "demo_first_look",
        "demo_account",
        "first_look",
        smoke=True,
        note="Demo account sign-up: a first look in under 45 s listing the transit pass, phone plan and Apple at "
        "their prices, nothing that isn't regular, the reveal's total, and no payday (it's a topped-up account).",
    ),
]

BY_NAME = {s.name: s for s in SCENARIOS}
