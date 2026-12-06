# Otis: a finance companion that keeps track for you

Submission repository for **Group 10** at the **myner** hackathon (AI Builders Hackathon, Startup Hungary × Myner, Create26 Budapest).

## Team Members

- **Toth Zalan**
- **Valcsev Daniel**
- **Balogh Boglarka**
- **Lotz Gabriella**

## The problem

Personal finance is hard because keeping track is hard. A subscription quietly goes up, a bank fee keeps coming every month, and payday comes round before anyone checks. Nobody tells you, and nobody has time to look.

## What we built

Otis is a calm old tortoise who keeps track for you. You spend seconds; he does the work.

- He reads your bank data **read-only**, through regulated open banking (PSD2, via Enable Banking).
- He remembers what you told him and what he learned.
- He **writes his own tools**: small scripts on his own machine that run on a schedule or when new payments land.

When something changes he asks you one thing, as a card with one button. Chat is the escape hatch, not the product.

## The core loop

1. **Onboarding, 3 questions:** your name, what you're working towards, and where Otis should help most. We only ask what your bank can't tell us.
2. **Connect your bank:** Enable Banking, read-only. You approve in your bank's own app.
3. **Live first look, about 30 s:**
   - The platform counts your transactions, payday and regular payments, and they fill in on screen as they land.
   - Otis judges what counts as a subscription, writes a short story that leads with what you said matters, and builds a subscription check.
4. **Proactive cards:** a new payment wakes Otis. If something changed, a card shows the change in numbers. For example: Spotify 1,790 Ft → 2,190 Ft a month, +4,800 Ft a year, with the last charges as a mini chart and one button.
5. **Chat:** for example, "Can I pay less for Spotify?":
   - Otis compares real scraped prices and checks his numbers against your data before answering.
   - The answer starts with the result and ends with where the numbers came from.

## Run it locally

Each of these is one command. No cloud credentials are needed.

```bash
cd backend && make dev      # API + in-process worker on memory adapters, http://127.0.0.1:8000
```

```bash
cd backend && make test     # backend unit tests (scripted LLM, no keys, no Docker)
```

```bash
cd ios-app && xcodegen && open Companion.xcodeproj   # run the Companion scheme on an iPhone simulator
```

**Optional setup:**
- For the agent to run on a real model, put a DeepSeek key in `backend/.env`. The file is git-ignored; see `backend/README.md`.
- For a real bank, add Enable Banking sandbox keys there too.

## What's real and what's mocked

| Real | Mocked (labelled `MOCK` in code) |
|---|---|
| Bank connect and sync through **Enable Banking** (read-only, PSD2) | The **sample bank** (`backend/fixtures/sample.json`, HUF), for demos without a bank login. It goes through the same live first look as a real bank. |
| The **agent loop** on DeepSeek: it reads the data, writes and runs scripts, builds watchers, writes cards and stories | **Demo scenes** (the Spotify price rise, the bank fees, a salary). They inject tagged payments that "Clear demo data" removes. The reaction to them is not scripted. |
| **Market snapshots** (scraped): the MNB account package costs, NMHH mobile tariffs, GeoPriced subscription prices across the EU. Each is cited with its source and date. | **Push notifications**: local notifications stand in for APNs, which needs the paid Apple developer program. |
| The **number check** on chat replies, and the notification gate | The **hidden demo tools** in the app (Control-Option-D on a hardware keyboard): connect the sample bank, wake Otis, start over. They are never shown to users. |

## Trade-offs we chose

- **Cards, not chat.** People don't know what to ask, so Otis asks. Each card has one button and a quiet "Not now", and at most three show at once. Chat opens from a card with its context.
- **The notification gate:**
  - The agent can't notify anyone directly.
  - The platform allows at most 1 notification a day and 5 a week, removes duplicates and refuses links.
  - It mutes a kind of card after repeated dismissals.
  - Only high-confidence cards may interrupt; the rest wait for the weekly recap.
- **No "Pin to Home", on purpose.** Home is Glance, Tap, Done. Pinning would make the user curate it. A chart from a question stays with its answer, and "Your money" lists only charts Otis built on his own.
- **3-question onboarding.** We dropped age, situation and spending habits: the bank data answers those better than a form.
- **Sample data uses the same live reveal.** The fallback demo keeps the best moment (watching Otis earn each fact) instead of skipping straight to a finished story.
- **Platform counts, Otis judges.** The first look labels what the platform counted (payday, regular payments) separately from what Otis concluded (what's a subscription), so it's clear where the AI adds value.
- **Read-only, always.** Otis can't move money. Every card says what changes when you say yes, and that nothing changes at your bank.

More detail: `backend/README.md` (runtime, tools, AWS parity) and `ios-app/README.md` (the app).
