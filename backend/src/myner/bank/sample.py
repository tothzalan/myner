"""Sample data before a real bank is connected. MOCK.

With Enable Banking configured, a user who chose "Look around with sample data first" has no bank
session yet, so a sync would fail. SampleOrRealBank serves the fixture bank for such a user until they
connect a real bank; from then on their syncs read the real one.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from myner.bank.enable_banking import EnableBankingSource
from myner.bank.fixture import FixtureBank
from myner.models import Account, Transaction
from myner.ports import BankSource, StateStore

SAMPLE_FLAG_SK = "sample-data"  # state item at pk user#{id}: the user asked for sample data
# The profile a sample user reads (fixtures/sample.json): a Hungarian account shaped so the first look has
# something clear to find (payday, regular bills, subscriptions, a price rise, a bank fee). MOCK.
SAMPLE_PROFILE = "sample"


def wants_sample(state: StateStore, user_id: str) -> bool:
    return state.get(f"user#{user_id}", SAMPLE_FLAG_SK) is not None


def mark_sample(state: StateStore, user_id: str) -> None:
    state.put({"pk": f"user#{user_id}", "sk": SAMPLE_FLAG_SK})


class SampleOrRealBank:
    def __init__(self, real: EnableBankingSource, fixture: FixtureBank, wants: Callable[[str], bool]) -> None:
        self.real = real
        self.fixture = fixture
        self.wants = wants

    def _connected(self, user_id: str) -> bool:
        try:
            self.real.load_session(user_id)
        except KeyError:
            return False
        return True

    def _pick(self, user_id: str) -> tuple[BankSource, str]:
        if self._connected(user_id) or not self.wants(user_id):
            return self.real, user_id
        users = self.fixture.users()
        if SAMPLE_PROFILE in users:
            return self.fixture, SAMPLE_PROFILE
        return self.fixture, user_id if user_id in users else users[0]  # any user gets a sample profile

    def accounts(self, user_id: str) -> list[Account]:
        bank, uid = self._pick(user_id)
        return bank.accounts(uid)

    def listed_accounts(self, user_id: str) -> list[Account] | None:
        bank, uid = self._pick(user_id)
        listed = getattr(bank, "listed_accounts", None)
        return listed(uid) if listed else None

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        bank, uid = self._pick(user_id)
        return bank.transactions(uid, account_id, since)
