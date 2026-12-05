"""Scenario evals for Otis: run the real agent on a synthetic bank user and grade what it did.

Everything here runs locally on memory adapters with the fixture bank (MYNER_ENV=memory). The eval user
`eva` (evals/fixtures/eva.json) is synthetic, a HUF account built for the demo scenarios. MOCK: no real
bank data is ever read. See evals/README.md.
"""
