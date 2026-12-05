"""CLI helper for Enable Banking: list banks, connect a bank account, and summarise monthly spend.

Credentials, key paths, and bank names come from flags, interactive prompts, or env vars
(ENABLE_BANKING_APP_ID, ENABLE_BANKING_PEM_PATH, ENABLE_BANKING_BANK, ENABLE_BANKING_COUNTRY).

Examples:
  python -m myner.bank.cli banks --country HU
  python -m myner.bank.cli connect --user alice --bank "Your Bank" --country HU
  python -m myner.bank.cli summary --from-dir ./raw-bank-data --currency HUF
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, timedelta
from pathlib import Path

from myner.bank.enable_banking import EnableBankingClient, EnableBankingConfig, EnableBankingSource
from myner.bank.parser import (
    detect_fees,
    detect_recurring,
    load_rules,
    monthly_spending,
    parse_transactions,
)
from myner.config import Settings, load_dotenv
from myner.container import build
from myner.models import Transaction


def _client_from_args(args: argparse.Namespace) -> EnableBankingClient:
    load_dotenv()
    app_id = (
        getattr(args, "app_id", None)
        or os.environ.get("ENABLE_BANKING_APP_ID")
        or input("Enable Banking App ID: ").strip()
    )
    pem_path_raw = getattr(args, "pem", None) or os.environ.get("ENABLE_BANKING_PEM_PATH")
    pem = os.environ.get("ENABLE_BANKING_PEM")
    if not pem:
        if not pem_path_raw:
            pem_path_raw = input("Path to Enable Banking private key (.pem): ").strip()
        pem = Path(pem_path_raw).expanduser().read_text(encoding="utf-8")
    country = (getattr(args, "country", None) or os.environ.get("ENABLE_BANKING_COUNTRY") or "HU").upper()
    bank = getattr(args, "bank", None) or os.environ.get("ENABLE_BANKING_BANK")
    redirect_url = (
        getattr(args, "redirect_url", None)
        or os.environ.get("ENABLE_BANKING_REDIRECT_URL")
        or "https://localhost:8000/callback"
    )
    rules_raw = getattr(args, "rules", None) or os.environ.get("ENABLE_BANKING_RULES_PATH")
    cfg = EnableBankingConfig(
        app_id=app_id,
        private_key_pem=pem,
        country=country,
        bank_name=bank,
        redirect_url=redirect_url,
        rules_path=Path(rules_raw).expanduser() if rules_raw else None,
    )
    return EnableBankingClient(cfg)


def cmd_banks(args: argparse.Namespace) -> None:
    client = _client_from_args(args)
    for aspsp in client.list_aspsps(args.country):
        print(aspsp.get("name", ""))


def cmd_connect(args: argparse.Namespace) -> None:
    client = _client_from_args(args)
    bank = args.bank or client.config.bank_name or input(f"Bank name ({client.config.country}): ").strip()
    auth = client.start_auth(
        bank_name=bank,
        country=client.config.country,
        redirect_url=client.config.redirect_url,
        state=args.user,
    )
    print("\nOpen this URL and log in to your bank:\n", auth["url"])
    code_or_url = input("\nPaste the callback URL or code: ").strip()
    session = client.create_session(code_or_url)

    if args.out_dir:
        out = Path(args.out_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        (out / "session.json").write_text(json.dumps(session, indent=2), encoding="utf-8")
        since = date.fromisoformat(args.date_from) if args.date_from else date.today() - timedelta(days=args.days)
        for acct in session.get("accounts") or []:
            uid = acct["uid"]
            (out / f"balances_{uid}.json").write_text(json.dumps(client.get_balances(uid), indent=2), encoding="utf-8")
            txs = client.get_transactions(uid, since)
            (out / f"tx_{uid}.json").write_text(json.dumps(txs, indent=2), encoding="utf-8")
            print(f"{uid}: {len(txs)} transactions saved under {out}")
        return

    c = build(Settings.from_env(dotenv=False))
    source = EnableBankingSource(client, c.blobs)
    source.save_session(args.user, session)
    co = c.agent_dbs.checkout(args.user)
    try:
        conn = co.connect()
        from myner.bank.broker import BankBroker

        res = BankBroker(source).sync(args.user, conn)
        conn.close()
        c.agent_dbs.commit(co)
    finally:
        c.agent_dbs.release(co)
    print(f"Synced {res.accounts} account(s), {len(res.new)} new transactions for {args.user}")


def _load_from_dir(data_dir: Path, rules_path: Path | None) -> list[Transaction]:
    session_file = data_dir / "session.json"
    owners: set[str] = set()
    own_ibans: set[str] = set()
    if session_file.is_file():
        session = json.loads(session_file.read_text(encoding="utf-8"))
        for acct in session.get("accounts") or []:
            if acct.get("name"):
                owners.add(str(acct["name"]))
            iban = (acct.get("account_id") or {}).get("iban")
            if iban:
                own_ibans.add(str(iban))
    rules = load_rules(rules_path)
    all_txns: list[Transaction] = []
    for path in sorted(data_dir.glob("tx_*.json")):
        uid = path.stem[3:]
        raw = json.loads(path.read_text(encoding="utf-8"))
        all_txns.extend(parse_transactions(raw, uid, owners=owners, own_ibans=own_ibans, rules=rules))
    return sorted(all_txns, key=lambda t: t.booking_date)


def cmd_summary(args: argparse.Namespace) -> None:
    rules_path = Path(args.rules).expanduser() if args.rules else None
    if args.from_dir:
        txns = _load_from_dir(Path(args.from_dir).expanduser(), rules_path)
    else:
        c = build(Settings.from_env())
        co = c.agent_dbs.checkout(args.user)
        try:
            conn = co.connect()
            rows = conn.execute(
                "SELECT id, account_id, booking_date, amount, currency, counterparty, description, category "
                "FROM bank_transactions ORDER BY booking_date"
            ).fetchall()
            conn.close()
        finally:
            c.agent_dbs.release(co)
        txns = [
            Transaction(
                id=r["id"],
                account_id=r["account_id"],
                booking_date=date.fromisoformat(r["booking_date"]),
                amount=r["amount"],
                currency=r["currency"],
                counterparty=r["counterparty"],
                description=r["description"],
                category=r["category"],
            )
            for r in rows
        ]

    months = monthly_spending(txns, currency=args.currency)
    print(f"Loaded {len(txns)} transactions across {len(months)} month(s)\n")
    print("Month     Cur  Net Spend     Income     Top-ups  Savings(net)  Invest(net)  Bank Fees  Tx")
    for m in months:
        print(
            f"{m['month']}  {m['currency']:>3}  "
            f"{m['net_spend']:>10,.0f} {m['income']:>10,.0f} {m['topup']:>10,.0f} "
            f"{m['savings_net']:>13,.0f} {m['investment_net']:>12,.0f} {m['bank_fees']:>10,.0f} {m['tx_count']:>4}"
        )

    rec = detect_recurring(txns)
    print(f"\nRecurring outflows ({len(rec)}):")
    for r in rec:
        status = "active" if r["active"] else "stopped"
        print(f"  {r['merchant'][:32]:32} {r['monthly_median']:>10,.0f} {r['currency']}/mo  ({r['months']}m, {status})")

    fees = detect_fees(txns)
    print(f"\nBank fees: {len(fees['strong'])} flagged, {len(fees['needs_review'])} needs review")


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m myner.bank.cli", description="Enable Banking helper for myner")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name in ("banks", "connect"):
        sp = sub.add_parser(name)
        sp.add_argument("--app-id", help="Enable Banking application UUID (or ENABLE_BANKING_APP_ID)")
        sp.add_argument("--pem", help="Path to private key .pem (or ENABLE_BANKING_PEM_PATH)")
        sp.add_argument("--country", default="HU", help="2-letter ISO country code (default: HU)")
        if name == "connect":
            sp.add_argument("--user", default="alice", help="myner user_id")
            sp.add_argument("--bank", help="ASPSP bank name (prompted if omitted)")
            sp.add_argument("--redirect-url", help="OAuth callback URL")
            sp.add_argument("--out-dir", help="Optional local folder to save raw JSONs instead of agent.db")
            sp.add_argument("--date-from", help="YYYY-MM-DD start date (used with --out-dir)")
            sp.add_argument("--days", type=int, default=180, help="Lookback days if --date-from omitted")
            sp.add_argument("--rules", help="Optional local_rules.json path")

    sm = sub.add_parser("summary")
    sm.add_argument("--user", default="alice", help="myner user_id when reading from agent.db")
    sm.add_argument("--from-dir", help="Read offline tx_*.json + session.json from a local directory")
    sm.add_argument("--currency", help="Optional currency filter (e.g. HUF, EUR)")
    sm.add_argument("--rules", help="Optional local_rules.json path")

    args = p.parse_args()
    if args.cmd == "banks":
        cmd_banks(args)
    elif args.cmd == "connect":
        cmd_connect(args)
    elif args.cmd == "summary":
        cmd_summary(args)


if __name__ == "__main__":
    main()
