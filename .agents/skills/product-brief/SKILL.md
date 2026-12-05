---
name: product-brief
description: Product brief for the myner hackathon project (Group 10) — a personal, always-on AI finance agent with persistent user memory that builds its own tools (salary-day investing reminders, subscription audits, hidden bank fee detection, provider comparisons, spending prediction). Use when planning, scoping, designing, or building any part of this product (agent runtime, banking integration, iOS app, tool primitives, shared knowledge base), when writing the README/pitch, or when deciding whether a feature fits the product.
---

# myner — Personal Always-On AI Finance Agent

This is the shared product brief for the team. Use it as the source of truth for
*what* we are building and *why*. When a request conflicts with it, point out the
conflict rather than silently diverging. If the team changes direction, update
this file (it lives at `.agents/skills/product-brief/SKILL.md`; `.claude/skills/product-brief` is a symlink to it) so
everyone's Claude sessions stay in sync.

## The idea in one sentence

An AI agent that runs continuously on the user's behalf, remembers who they are,
reads their banking data (read-only), and builds its own custom tools to
proactively improve their finances.

## Core pillars

1. **Persistent memory about the user** — the agent keeps a durable profile
   (income pattern, goals, subscriptions, habits, preferences) and uses it in
   every interaction.
2. **Always on** — it doesn't wait to be asked. It acts on schedules and events
   (salary arrives, a subscription renews, an unusual charge appears).
3. **Builds its own tools** — instead of a fixed feature list, the agent composes
   new tools from a set of primitives to fit each user.
4. **Direction after onboarding** — onboarding sets the user's goals; the agent
   then steers toward them.

## Example tools the agent can build

| Tool | What it does |
|---|---|
| Salary-day investing nudge | Detects incoming salary and reminds the user to invest toward retirement |
| Subscription audit | Periodically checks whether subscriptions are still being used |
| Financial planning | Creates forward-looking financial plans |
| Predictive models | Custom models that anticipate events, e.g. impulsive spending |
| Banking integration | Pulls banking data automatically (**read-only**) |
| Hidden fee finder | Finds hidden bank fees and compares against competing banks |
| Utility comparison | Compares utility providers |
| Custom data sources | Lets the user connect additional data sources |
| On-demand analysis | Answers ad-hoc questions over the user's data |

## Technology needs

- **Banking integration** via Enable Banking (open banking / PSD2 aggregator),
  read-only access only.
- **Persistent execution environment** for the agents, with room for custom tool
  creation.
  - Provide **primitives** the AI composes tools from: time-based hooks (cron-like),
    event triggers (new transaction, salary detected, balance threshold), data
    queries, notifications, and model training/inference.
- **Global source of truth** — a shared, non-personal knowledge base for commonly
  relevant comparisons: bank fees, utility providers, subscription prices. Every
  user's agent reads from it; it holds no personal data.
- **iOS app** as the primary user surface (onboarding, notifications, chat,
  insights).

## Risks and the guardrails they imply

Treat these as design constraints, not footnotes. Any feature proposal should say
how it handles them.

1. **Spamming the user with irrelevant advice**
   - Every proactive message needs a clear trigger and relevance to the user's
     stated goals.
   - Rate-limit notifications, and let the user mute or tune a tool.
   - Prefer fewer, higher-value nudges; measure dismissals and back off.
2. **Data privacy**
   - Open question: **local-first?** Keep personal financial data and memory on
     device where possible; send only what a task needs to the server or the LLM.
   - Banking access stays read-only. The agent never moves money.
   - Keep personal data (memory, transactions) strictly separate from the global
     source of truth.

## How to use this brief

- **Scoping a feature:** map it to a pillar and an example tool, name the primitive(s)
  it needs, and check it against both risks.
- **Building agent tools:** express them as compositions of primitives
  (trigger + data query + logic + notification), not hard-coded features, so
  the agent can create similar tools itself.
- **Hackathon prioritisation:** a strong demo path is
  onboarding → banking connect → agent creates a tool (e.g. salary-day nudge or
  subscription audit) → proactive notification on iOS. Weigh choices against
  the judging criteria in `AGENTS.md` (value, UX and AI-native execution at 20%
  each; real-vs-fake scope and trade-offs at 15%; originality at 10%): a real
  core loop with a concrete payoff and disclosed mocks beats extra features.
- **README / pitch:** the repo `README.md` still has placeholder Overview,
  Features and Tech Stack sections; fill them from this brief when asked.

## Open questions

- Local-first vs. server-side agent execution, and where the LLM runs.
- How agent-created tools are sandboxed, reviewed, and persisted.
- How the global source of truth is sourced and kept current.
- Which bank(s) and country to target for the demo through Enable Banking.
