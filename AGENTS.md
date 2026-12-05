# Agent Guidelines

## Tech stack

- **Backend:** Python, FastAPI
- **Cloud:** AWS

## Backend: local first

- The backend must run fully on a local machine, so everything can be checked locally before anything is deployed.
- Don't add hard dependencies on hosted-only services. Put external services (banking APIs, LLM providers, storage, queues) behind interfaces that have a local implementation or a mock/fixture.
- Running the backend, seeding test data and running the tests should each take one command, with no cloud credentials.
- Use only local or sandbox data and keys during development. Never use real user banking data or live keys.

## Hackathon judging criteria

This is a hackathon project (AI Builders Hackathon, Startup Hungary × Myner, Create26 Budapest). Judges score every team 1–5 on each criterion below; scores are weighted and averaged. Use the weights to decide what to work on next and what to cut.

| Criterion | Weight | What judges look for |
|---|---|---|
| Demonstrated value | 20% | A real person is clearly, concretely better off |
| User experience | 20% | Clear from first screen to payoff; works live, no hand-holding |
| AI-native execution | 20% | AI does real work in the product, not decoration |
| Scope: real vs fake | 15% | The right first slice; core loop real, mocks disclosed |
| Judgement & trade-offs | 15% | We can explain our choices, risks and edge cases |
| Originality | 10% | A fresh angle on a real problem |

What this means when building:

- **Make the core loop real end to end** before adding breadth. One working path (onboarding → bank connect → agent builds a tool → useful nudge) beats many half-built features.
- **Show a concrete payoff**: a specific amount saved, fee found or decision made, using realistic sandbox data.
- **Let the AI do the work**: the agent should decide, compose tools and act. Don't hard-code what the agent is supposed to figure out, and don't add AI only as a chat wrapper.
- **Disclose mocks**: anything faked or stubbed (fixtures, sandbox banks, canned data) must be labelled in code and easy to list in the demo/README.
- **The demo must run live without help**: favour reliability, clear empty/error states and fast first-run over extra features.
- **Record decisions**: when you make a notable trade-off or skip an edge case, note it briefly (in the PR, README or `docs/`) so the team can explain it to judges.
