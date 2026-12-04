# Agent Guidelines

## Tech stack

- **Backend:** Python, FastAPI
- **Cloud:** AWS

## Backend: local first

- The backend must run fully on a local machine, so everything can be checked locally before anything is deployed.
- Don't add hard dependencies on hosted-only services. Put external services (banking APIs, LLM providers, storage, queues) behind interfaces that have a local implementation or a mock/fixture.
- Running the backend, seeding test data and running the tests should each take one command, with no cloud credentials.
- Use only local or sandbox data and keys during development. Never use real user banking data or live keys.
