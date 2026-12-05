# Enable Banking Integration & Risk Assessment

## Structure

- `src/myner/bank/enable_banking.py` — `EnableBankingClient` (JWT RS256 + read-only AIS endpoints) and `EnableBankingSource` implementing `myner.ports.BankSource`. Sessions are saved per user in `BlobStore` (`users/{user_id}/enable_banking/session.json`).
- `src/myner/bank/parser.py` — Pure-Python deterministic normalisation, classification (`spend`, `salary`, `bank_fee`, `groceries`, `utilities`, `subscription`, `exchange`, `savings`, `investment`, `topup`, `internal`), monthly spending aggregation (`monthly_spending`), recurring detection (`detect_recurring`), and bank fee detection (`detect_fees`).
- `src/myner/bank/cli.py` — Interactive/CLI helper (`python -m myner.bank.cli`) to list banks (`banks`), connect a bank (`connect`), and inspect monthly spending (`summary`).
- `config.py` & `container.py` — `EnableBankingSource` activates automatically when `ENABLE_BANKING_APP_ID` and a PEM key (`ENABLE_BANKING_PEM_PATH`, `ENABLE_BANKING_PEM`, or `SecretsManager`) are provided; otherwise `FixtureBank` stays active so tests and local dev need zero credentials.

## Configuration (no hardcoded IDs, keys, or bank names)

Set in `backend/.env` (git-ignored) or pass via CLI flags:

- `ENABLE_BANKING_APP_ID` — Enable Banking application UUID
- `ENABLE_BANKING_PEM_PATH` (or `ENABLE_BANKING_PEM` / Secrets Manager `myner/bank/enable-banking-pem`)
- `ENABLE_BANKING_BANK` — Optional default bank name (can be entered per connect call)
- `ENABLE_BANKING_COUNTRY` — Default `HU`
- `ENABLE_BANKING_REDIRECT_URL` — Default `https://localhost:8000/callback`

Install optional JWT dependency when using real Enable Banking APIs:

```bash
uv sync --extra banking
```

## Disclosed Limitations & Risks

1. **Consent expiry (PSD2 90-day rule):** Consents are requested for 85 days; background sync fails once expired until the user re-authenticates via SCA.
2. **Single-provider blind spots:** Connecting only a secondary fintech card (e.g., Revolut) shows card top-ups rather than primary-bank salary deposits, utility direct debits, or traditional account maintenance fees.
3. **Hidden FX vs explicit fees:** Neobanks often show few explicit `FEE` rows while embedding costs in FX spreads (`EXCHANGE` rows); traditional Hungarian banks surface explicit `díj` / `jutalék` lines.
4. **Data quality & privacy:** Counterparty names may be absent (`To HUF MB:<uuid>`). Deterministic rules in `parser.py` keep numbers out of LLM prompts, and `local_rules.json` / `.pem` / raw transaction JSONs must stay git-ignored and local/encrypted.
