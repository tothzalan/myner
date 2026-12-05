# Otis platform API (watchers, proposals, glance, sources, settings, stories, reminders)

The contract between the backend platform and the iOS app for the "Glance, Tap, Done" concept.
The agent composes (it decides what to watch, writes the scripts, words the proposals); the platform
guarantees (it runs watchers on schedule without a model, caps proposals, keeps read models the app
can show while every LLM is down).

All paths are under `http://127.0.0.1:8000`. JSON keys are snake_case (the app decodes with
`convertFromSnakeCase`). Times are ISO 8601 with timezone. Amounts are numbers in the account
currency (EUR in fixtures). Optional header `X-Myner-Token`.

## Watchers

A watcher is a promise Otis keeps: a script on his machine (`tools/*.py`) plus a trigger. The worker
runs it on its own, without the model. A run that finds nothing is a quiet run (logged, nothing sent).
Findings wake the agent, which may turn them into a proposal.

```json
{
  "id": "subscription-check",
  "title": "Subscription check",
  "promise": "Every Monday I compare your subscriptions with last month and tell you if a price changes.",
  "script": "tools/subscription_audit.py",
  "schedule": "weekly",            // "daily" | "weekly" | "monthly" | null
  "on_events": ["transactions.new"],// any of "salary.detected", "transactions.new", "bank.connected"
  "state": "active",               // "preview" | "active" | "paused" | "broken"
  "frequency": "normal",           // "normal" | "less"
  "created_at": "2026-12-05T09:00:00+00:00",
  "last_run_at": "2026-12-07T08:00:00+00:00",   // null before the first run
  "last_result": "quiet",          // "quiet" | "finding" | "error" | null
  "last_summary": "Nothing new",   // one line, written for the user
  "next_run_at": "2026-12-14T08:00:00+00:00",   // null when paused or event-only
  "runs": [ {"at": "...", "result": "quiet", "summary": "Nothing new"} ],  // newest first, at most 10
  "dashboard": "subscriptions"     // optional: name of a saved chart (GET /users/{id}/dashboards/{name})
}
```

- `GET /users/{id}/watchers` → `[Watcher]`, newest first. Removed watchers are not listed.
- `GET /users/{id}/watchers/{wid}` → `Watcher`
- `PATCH /users/{id}/watchers/{wid}` body `{"state": "paused" | "active"}` and/or `{"frequency": "less" | "normal"}` → `Watcher`
  (`active` is refused with 409 for a watcher in `preview`: the user approves those through their proposal.)
- `DELETE /users/{id}/watchers/{wid}` → 204
- `POST /dev/users/{id}/watchers/{wid}/run` → 202 `{"wake_id": "..."}` (dev: run now)

"Less often" doubles the interval (daily → every 2 days, weekly → every 2 weeks, monthly → every 2
months) and limits event-triggered runs to one a week.

## Proposals

What needs the user. At most three are `open` at a time; more wait as `queued` and are promoted when one
is answered or expires (default expiry 14 days).

```json
{
  "id": "1796460951364-ab12cd34",
  "kind": "action",                // "action" | "watcher" | "question"
  "title": "Storytel renews Friday",                         // the fact, <= 90 chars
  "because": "It has charged €12.99 for 7 months, and in October you said you'd stopped listening.",
  "action": "Remind me Tuesday",   // label of the yes button, <= 40 chars
  "effect": "I'll send you the cancel steps on Tue 22 Dec at 18:00. Nothing changes at your bank.",
  "evidence": ["txn-id-1", "txn-id-2"],   // bank transaction ids behind the numbers
  "amount": 12.99,                 // optional, the money at stake
  "confidence": "high",            // "high" | "medium" | "low"
  "urgency": "soon",               // "now" | "soon" | "whenever"
  "status": "open",                // "open" | "queued" | "approved" | "dismissed" | "muted" | "expired"
  "watcher_id": "subscription-check",     // optional
  "created_at": "...",
  "expires_at": "...",
  "decided_at": null,
  "decision": null                 // "approve" | "not_now" | "never" once answered
}
```

- `kind: "watcher"` is a new watcher waiting for approval ("New trick"): `title` is its name, `because`
  why Otis built it, `effect` its promise, `action` is "Keep it". Approving it makes the watcher active and runs it once right away (so its glance shows up within seconds).
- `kind: "question"` is a low-confidence finding phrased as a question; `action` is the yes answer.
- `GET /users/{id}/proposals?status=open` → `[Proposal]` (open ones first by urgency, then newest).
  Without `status`: every proposal from the last 30 days, newest first.
- `POST /users/{id}/proposals/{pid}/decision` body `{"decision": "approve" | "not_now" | "never"}` → `Proposal`
  - `approve`: watcher proposals activate the watcher at once (no model needed); other kinds wake the
    agent to carry out its side (a reminder, a new watcher).
  - `not_now`: dismissed, nothing else happens.
  - `never` ("Fewer like this" / "Stop asking"): muted; the agent is woken to remember the preference,
    and the watcher that raised it goes to `frequency: "less"`.
  - Answering twice returns 409.
- `GET /users/{id}/transactions?ids=a,b,c` → `[{"id", "booking_date", "amount", "currency", "counterparty", "description", "category"}]` (receipts for a proposal).

Channel policy (platform side): a newly opened proposal with `confidence: high` and `urgency: now` (or
`soon`, unless the user picked "Only when it's urgent") becomes one notification through the existing
budgeted gate. Its inbox item has `data.proposal_id`, so notification actions can answer it. Medium
confidence waits for the recap. Low confidence is only shown on Home.

## Glance

What the widget and the top of Home show. Never needs a model at read time.

```json
{
  "safe_to_spend": 212.0,          // null when Otis has no fresh forecast
  "low": 180.0, "high": 240.0,     // range of the forecast, null with safe_to_spend
  "currency": "EUR",
  "payday": "2026-12-25",          // next expected salary date, null if unknown
  "days_to_payday": 8,             // null if unknown
  "computed_at": "...",            // when the forecast was made, null if none
  "mood": "peeking",               // "calm" | "peeking" | "glad" | "sleeping"
  "headline": "Two things need you.",       // short line in Otis's voice
  "open_proposals": 2,
  "top_proposal": { ...Proposal } | null,
  "paused": false
}
```

- `GET /users/{id}/glance`
- Mood: `sleeping` when the user paused Otis; `peeking` with open proposals; `glad` when something
  was approved in the last 24 h; else `calm`.
- A forecast older than 36 hours is dropped (`safe_to_spend: null`); the app then shows days to payday.

## Stories (first look and weekly recap)

```json
{
  "id": "...",
  "kind": "first_look",            // "first_look" | "recap"
  "title": "First look",           // e.g. "Your week · 14 to 20 December"
  "created_at": "...",
  "cards": [
    {
      "headline": "You have 6 subscriptions.",
      "number": "€67.94",          // optional big number, preformatted
      "caption": "a month, about €815 a year",
      "lines": [ {"label": "Netflix", "value": "€13.99"} ],   // optional, at most 6
      "evidence": ["txn-id"]       // optional
    }
  ],
  "proposal_id": "..." | null,     // the one decision this story ends on (often a watcher proposal)
  "seen": false
}
```

- `GET /users/{id}/stories/latest?kind=first_look|recap` → `Story` or 404 when there is none yet.
- `POST /users/{id}/stories/{sid}/seen` → 204
- `POST /dev/users/{id}/recap` → 202 (dev: compose this week's recap now)

## Sources and connecting a bank

```json
{
  "id": "src-ing-1",
  "kind": "bank",                  // "bank" (more kinds later)
  "bank": "ing",
  "name": "ING",
  "accounts": [ {"id": "...", "name": "Betaalrekening", "iban_last4": "4471"} ],
  "status": "active",              // "active" | "reconfirm" | "expired"
  "valid_until": "2027-06-03",
  "connected_at": "...",
  "last_synced_at": "..." | null
}
```

- `GET /banks?country=NL` → `[{"id": "ing", "name": "ING", "short": "ING", "color": "#F26A1B", "popular": true}]`
  (mock catalog; disclosed).
- `GET /users/{id}/sources` → `[Source]`. Empty means the user has not connected anything: the app
  shows onboarding.
- `POST /users/{id}/sources/connect` body `{"bank": "ing"}` → `{"session_id": "...", "auth_url": "http://127.0.0.1:8000/mock-bank/consent?session=..."}`
- The app opens `auth_url` in `ASWebAuthenticationSession` with callback scheme `otis`. The mock bank
  page has an Approve button that redirects to `otis://connected?session=<session_id>` (or
  `otis://connected?session=<id>&error=cancelled`).
- `POST /users/{id}/sources/callback` body `{"session_id": "..."}` → `Source`. This enqueues the first
  bank sync; the `bank.connected` event wakes Otis for the first look (visible in `/activity` as usual),
  which writes a `first_look` story and usually one watcher proposal.
- `DELETE /users/{id}/sources/{sid}` → 204

## Settings

```json
{
  "frequency": "weekly",           // "urgent" | "weekly" | "few" | "daily"
  "paused": false,
  "lock_screen_amounts": false,
  "tone": "warm",                  // "warm" | "direct"
  "timezone": "Europe/Budapest"    // IANA name; the app sends TimeZone.current at launch. Default "UTC"
}
```

- `GET /users/{id}/settings`, `PATCH /users/{id}/settings` (any subset) → `Settings`
- `paused`: the worker skips every wake for this user except chat; watchers keep their schedule but
  do not run; the widget shows a sleeping Otis. Reminders still fire (see below).
- `timezone`: unknown names are refused with 422. Reminder times and the agent's "Now" use it.

## Reminders

A reminder is a dated note the phone delivers by itself. When the user asks to be told something at a
time and nothing needs checking then ("remind me on the 18th to cancel Netflix"), the agent calls its
`remind` tool instead of waking itself later. The app lists reminders and schedules each as a local
notification (`UNCalendarNotificationTrigger`), so it fires on time even when the phone is offline or the
backend is down, costs no model run and is not counted against the notification budget.

```json
{
  "id": "01JF...",
  "title": "Cancel Netflix today",     // ≤ 60 chars, the notification title
  "body": "It renews tomorrow.",       // ≤ 180 chars
  "fire_at": "2026-12-17T09:00:00+01:00",
  "timezone": "Europe/Budapest",       // the zone it was set in
  "because": "You asked me in chat.",
  "watcher_id": null,
  "status": "scheduled",
  "created_at": "2026-12-05T10:12:00+00:00"
}
```

- `GET /users/{id}/reminders` → `[Reminder]`, scheduled ones soonest first, including ones that fired
  in the last two days. The app treats this list as the truth: it adds local notifications for new
  ones and removes pending ones that are no longer listed.
- `DELETE /users/{id}/reminders/{rid}` → 204 (404 if unknown). Cancels it; the app removes the
  pending notification.
- Limits: 1-5 per tool call, at most 20 upcoming, between 1 minute and a year ahead.
- Which tool keeps which promise: `remind` for a time with nothing to check, `watch` for checks on the
  user's data, `schedule_wakeup` only when the agent itself must do work later.
- Decision: reminders fire even while Otis is paused, because the user asked for them explicitly.
  Cancelling one is the way to stop it.

## Dev

- `POST /dev/users/{id}/reset` → 204: forget everything about the user (agent.db, memory, machine
  home, watchers, proposals, stories, sources, inbox, activity), so onboarding starts fresh. Fixture
  bank data stays available to connect again.
- Existing: `POST /dev/users/{id}/salary`, `POST /dev/schedules/fire?user=`, `GET /dev/users/{id}/runs`.
- `POST /dev/users/{id}/price-rise` → 202: inject a price rise on the user's largest subscription and
  sync (demo trigger for the subscription watcher).

## Existing endpoints the app keeps using

`POST /users/{id}/chat`, `GET /users/{id}/inbox`, `POST /users/{id}/inbox/{item}/feedback`,
`GET /users/{id}/activity` (now also `kind: "watch" | "finding" | "decision" | "recap"`),
`GET /users/{id}/dashboards[/name]`, `GET /users/{id}/chats`, the memory API (`/users/{id}/memory…`).
