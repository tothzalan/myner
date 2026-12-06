"""Demo overlay: bank data changed from the admin page, laid over the real bank at sync. MOCK.

The real bank (Enable Banking or the fixture bank) is never changed. The overlay holds, per user:
  added   transactions the bank never sent (scenario buttons, the add form). Ids start with "demo-".
  edits   changes to real transactions (amount, counterparty, description, category), with the original
  hidden  real transactions to leave out, with the original

The broker syncs through DemoOverlay outside the cloud, so the agent sees the overlay as bank data.
Added rows are offered on every sync whatever their date, so the next sync inserts them as new and
the usual bank events fire. Edits and hides of rows already in agent.db are written there directly
(apply_to_db), because the broker never rewrites a row it already has.
Balances move by what the overlay adds, changes and hides, so safe-to-spend follows the demo data.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Any, Literal

from myner.models import Account, Transaction, new_id
from myner.ports import BankSource, BlobStore

EDITABLE = ("amount", "counterparty", "description", "category", "booking_date")
Mark = Literal["added", "edited", "hidden"]


def overlay_key(user_id: str) -> str:
    # Under bank/: a dev reset keeps the overlay with the bank, like the fixture bank's injected rows.
    return f"users/{user_id}/bank/demo-overlay.json"


def _empty() -> dict[str, Any]:
    return {"added": [], "edits": {}, "hidden": {}}


class DemoOverlay:
    """A BankSource that is the real one plus this user's demo changes."""

    def __init__(self, inner: BankSource, blobs: BlobStore) -> None:
        self.inner = inner
        self.blobs = blobs

    # ---------- storage ----------

    def load(self, user_id: str) -> dict[str, Any]:
        got = self.blobs.get(overlay_key(user_id))
        data = json.loads(got[0]) if got else _empty()
        return {**_empty(), **data}

    def save(self, user_id: str, data: dict[str, Any]) -> None:
        if not (data["added"] or data["edits"] or data["hidden"]):
            self.blobs.delete(overlay_key(user_id))
            return
        self.blobs.put(overlay_key(user_id), json.dumps(data, default=str).encode())

    def marks(self, user_id: str) -> dict[str, Mark]:
        data = self.load(user_id)
        out: dict[str, Mark] = {t["id"]: "added" for t in data["added"]}
        out.update({i: "edited" for i in data["edits"]})
        out.update({i: "hidden" for i in data["hidden"]})
        return out

    # ---------- BankSource ----------

    def accounts(self, user_id: str) -> list[Account]:
        data = self.load(user_id)
        today = date.today()
        delta: dict[str, float] = {}
        for t in data["added"]:
            if date.fromisoformat(str(t["booking_date"])) <= today:
                delta[t["account_id"]] = delta.get(t["account_id"], 0.0) + float(t["amount"])
        for e in data["edits"].values():
            o = e["original"]
            new = float(e["changes"].get("amount", o["amount"]))
            delta[o["account_id"]] = delta.get(o["account_id"], 0.0) + new - float(o["amount"])
        for o in data["hidden"].values():
            delta[o["account_id"]] = delta.get(o["account_id"], 0.0) - float(o["amount"])
        out = []
        for a in self.inner.accounts(user_id):
            if a.balance is not None and a.id in delta:
                a = a.model_copy(update={"balance": round(a.balance + delta[a.id], 2)})
            out.append(a)
        return out

    def listed_accounts(self, user_id: str) -> list[Account] | None:
        """The accounts without their balances, when the bank can say so without a request (see BankBroker)."""
        listed = getattr(self.inner, "listed_accounts", None)
        return listed(user_id) if listed else None

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        data = self.load(user_id)
        out = []
        for t in self.inner.transactions(user_id, account_id, since):
            if t.id in data["hidden"]:
                continue
            if t.id in data["edits"]:
                t = t.model_copy(update=_typed(data["edits"][t.id]["changes"]))
            out.append(t)
        # Every added row, whatever its date: INSERT OR IGNORE dedupes, and a new one counts as new.
        out += [Transaction.model_validate(t) for t in data["added"] if t["account_id"] == account_id]
        return out

    # ---------- changes ----------

    def add(self, user_id: str, txn: Transaction) -> Transaction:
        txn = txn.model_copy(update={"id": f"demo-{new_id()[:12]}"})  # always a fresh demo id
        data = self.load(user_id)
        data["added"].append(txn.model_dump(mode="json"))
        self.save(user_id, data)
        return txn

    def edit(self, user_id: str, current: Transaction, changes: dict[str, Any]) -> Transaction:
        """Change one transaction. current: the row as agent.db has it now."""
        changes = {k: v for k, v in changes.items() if k in EDITABLE and v is not None}
        data = self.load(user_id)
        if current.id.startswith("demo-"):
            for t in data["added"]:
                if t["id"] == current.id:
                    t.update(Transaction.model_validate({**t, **changes}).model_dump(mode="json"))
        elif current.id in data["edits"]:
            data["edits"][current.id]["changes"].update(changes)
        else:
            data["edits"][current.id] = {"original": current.model_dump(mode="json"), "changes": changes}
        if current.id in data["edits"]:
            e = data["edits"][current.id]
            if Transaction.model_validate({**e["original"], **e["changes"]}) == Transaction.model_validate(
                e["original"]
            ):
                del data["edits"][current.id]  # edited back to the bank's values
        self.save(user_id, data)
        return current.model_copy(update=_typed(changes))

    def hide(self, user_id: str, current: Transaction) -> None:
        data = self.load(user_id)
        if current.id.startswith("demo-"):
            data["added"] = [t for t in data["added"] if t["id"] != current.id]
        else:
            original = data["edits"].pop(current.id, {}).get("original") or current.model_dump(mode="json")
            data["hidden"][current.id] = original
        self.save(user_id, data)

    def restore(self, user_id: str, txn_id: str) -> tuple[Transaction | None, bool]:
        """Undo the overlay for one transaction: (the bank's row to put back or None, whether to delete it)."""
        data = self.load(user_id)
        back: Transaction | None = None
        delete = False
        if any(t["id"] == txn_id for t in data["added"]):
            data["added"] = [t for t in data["added"] if t["id"] != txn_id]
            delete = True
        if txn_id in data["edits"]:
            back = Transaction.model_validate(data["edits"].pop(txn_id)["original"])
        if txn_id in data["hidden"]:
            back = Transaction.model_validate(data["hidden"].pop(txn_id))
        self.save(user_id, data)
        return back, delete


def _typed(changes: dict[str, Any]) -> dict[str, Any]:
    out = dict(changes)
    if "amount" in out:
        out["amount"] = float(out["amount"])
    if "booking_date" in out and not isinstance(out["booking_date"], date):
        out["booking_date"] = date.fromisoformat(str(out["booking_date"]))
    return out


def apply_to_db(conn: sqlite3.Connection, upserts: list[Transaction], deletes: list[str]) -> None:
    """Write overlay changes into agent.db for rows the broker already has (it never rewrites them)."""
    with conn:
        for i in deletes:
            conn.execute("DELETE FROM bank_transactions WHERE id = ?", (i,))
        for t in upserts:
            conn.execute(
                "INSERT INTO bank_transactions(id, account_id, booking_date, amount, currency, counterparty, "
                "description, category, synced_at) VALUES (?,?,?,?,?,?,?,?,datetime('now')) "
                "ON CONFLICT(id) DO UPDATE SET booking_date=excluded.booking_date, amount=excluded.amount, "
                "counterparty=excluded.counterparty, description=excluded.description, category=excluded.category",
                (
                    t.id,
                    t.account_id,
                    t.booking_date.isoformat(),
                    t.amount,
                    t.currency,
                    t.counterparty,
                    t.description,
                    t.category,
                ),
            )
