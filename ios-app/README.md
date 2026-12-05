# iOS app (SwiftUI)

The companion app, with Otis the tortoise. It talks to the local backend in `../backend` through its
platform API (`backend/src/myner/api/platform.py`). "Glance, Tap, Done": Otis works on his own; the app shows
what needs you (at most three things), what he is watching, and the controls.

## Run it locally

```bash
cd backend && make dev        # API + in-process worker on memory adapters, http://127.0.0.1:8000
cd ios-app && xcodegen            # generate Companion.xcodeproj from project.yml (brew install xcodegen)
open Companion.xcodeproj      # run the Companion scheme on an iPhone simulator
```

The simulator reaches the Mac's `127.0.0.1`. To change the server, the test user (alice or bob) or the
token (when the backend sets `MYNER_API_TOKEN`), edit the scheme's environment variables
`MYNER_SERVER`, `MYNER_USER` and `MYNER_TOKEN` in `project.yml`, then run `xcodegen`. The app writes them
to the App Group `group.com.otis.companion` at launch so the widget uses the same backend (defaults:
`http://127.0.0.1:8000`, alice).

The **Demo** menu (wand, top left of Home, Debug builds only) drives the real pipeline: Payday lands,
Price rise, Sync bank, Run scheduled check-ins, Run recap, and Start over (forgets the user on the
backend and shows onboarding again).

## Tests

```bash
xcodebuild test -project Companion.xcodeproj -scheme Companion -destination 'platform=iOS Simulator,name=iPhone 17 Pro' -derivedDataPath build
```

## Screens

| Screen | What it shows | Backend calls |
|---|---|---|
| First run | Ask what to call the user, then age group, situation, spending habits, multiple financial challenges, goals, and up to three app priorities → save the self-reported profile to the backend → read-only explainer → bank picker → bank consent (in-app web view for Enable Banking, ephemeral system browser for the fixture bank) → Connected → first-look story and decision. The preferred name is shown in the app instead of the demo user ID. Bank connection is required before Home. Returning users with a completed profile aren't asked again. | `GET/PUT onboarding-profile`, `GET /banks`, `POST sources/connect`, `POST sources/callback`, `GET stories/latest?kind=first_look`, `GET proposals`, `POST proposals/{pid}/decision`, `POST stories/{sid}/seen` |
| Home | Otis's line and mood (`glance.headline`), "Safe to spend until payday · about €212 · 8 days ≈ €26 a day" with a native runway sparkline (tapping opens **Your money**: interactive Swift Charts for Balance Runway, Everyday Pace vs. Usual, Fixed vs. Everyday Breakdown, and Otis's saved charts), "Your week" banner while the recap is unseen, Otis's live work, "Needs you · n of 3" cards (approve / Not now), a toast after each answer, "Ask Otis anything" bar (opens Ask as a sheet) | `GET glance`, `GET insights?period=cycle`, `GET proposals?status=open` every poll; `GET stories/latest?kind=recap`; `POST …/decision` |
| Your money | Segmented period switcher (`This cycle` · `30 days` · `3 months`), interactive Swift Charts with touch scrubbing (`chartXSelection`) and `.privacySensitive()` amounts: Balance Runway to Payday, Everyday Spending Pace vs. Usual, Where It Goes (Fixed vs. Everyday + tap-to-expand top payees), and Charts Otis Made | `GET insights?period=cycle\|30d\|90d`, `GET dashboards`, `GET dashboards/{name}` |
| Approval sheet | Title, Because, "If you say yes" (effect), "What changes", Otis's attached chart or automatic multi-charge receipt history chart, the payments behind it, "Ask about this" (chat prefilled with "About: …"), Yes / Not now / Fewer like this | `GET transactions?ids=…`, `GET dashboards/{name}` |
| Recap | The same story pager, ending on its one decision | `POST stories/{sid}/seen` |
| Ask (sheet) | Chat with live steps, unchanged | `POST chat`, `GET chats`, `GET activity` |
| Watching | "What I'm watching for you": promise, "Last: … · summary", Paused / Preview / Fixing pills. Detail: recent runs, the chart it made, Pause/Resume, Less often/Normal, Remove | `GET watchers`, `GET watchers/{wid}`, `PATCH watchers/{wid}`, `DELETE watchers/{wid}`, `GET dashboards/{name}` |
| You | Sources (Active / Reconfirm, accounts; adding more is "soon"), How often (4 options, weekly default, the one-a-day cap), Show amounts on the Lock Screen, My tone, Pause Otis, What I remember (edit, swipe to delete), Everything I did | `GET sources`, `GET/PATCH settings`, `GET memory…`, `PUT/DELETE memory/topics/{path}`, `GET /dev/users/{id}/runs` |

Every network screen has loading, empty and error (with retry) states.

## State

All UI state is an explicit, pure state machine in `Companion/State/`, unit-tested in `CompanionTests/`.
`AppStore` only runs the effects (HTTP, the bank's web page, notifications, polling, widget reloads)
and feeds results back as events.

- `LaunchGate`: checking → questionnaire (no saved profile) → bank onboarding (no source) / ready; returning users with a profile and source go straight to the tabs. Server failures require retry.
- `OnboardingMachine`: explainer → picker → connecting → authorizing → finishing → connected (waits for
  the first look; after 90 s offers to go on) → story → done. Cancel and errors return to the picker
  with a gentle line; the story's decision ignores double taps and can be retried after a failure.
- `ProposalList` (open only, urgency then newest, cap 3) and `DecisionBook` (optimistic hide, rollback
  on failure, 409 = already answered, toast copy).
- `SettingsMachine`: optimistic edits with numbered saves; a failed save rolls back to the server's copy.
- `ActivityMachine`, `ChatMachine`, `Connection`, `ActionState`, `FeedbackState`, `LoadState`,
  `InboxTracker`, `PollPolicy` as before.
- Pure copy: `GlanceCopy` and `Money` (shared with the widget), `Redaction`, `WatcherCopy`,
  `SettingsCopy`, `DecisionCopy`.

## Notifications

New inbox notifications show as local iOS notifications (the local stand-in for APNs). A plain nudge
has Done / Not now / Fewer tips like this (inbox feedback). One whose `data.proposal_id` is set gets the
three decisions instead (the proposal's own action label, else "Yes"; "Not now"; "Fewer like this"),
which post the decision without opening the app. Unless "Show amounts on the Lock Screen" is on, every
amount in the title and body is replaced with "…".

## Widget

`Widget/` is a WidgetKit extension (`OtisWidget`, small and medium). It reads `GET /users/{id}/glance`
itself, with the server, user and token from the App Group.

- Small: Otis's mood, "≈ €212", "safe to spend · 8 days to payday" (or just days to payday; a sleeping
  Otis and no number while paused).
- Medium: the top proposal with two buttons that run `DecideProposalIntent` in place (posts the decision,
  reloads the timeline).
- Amounts are marked `.privacySensitive()`, so they are redacted on a locked device.
- The app calls `WidgetCenter.shared.reloadAllTimelines()` when the glance changes or after a decision.

Code shared by the app and the widget lives in `Shared/` (glance copy, App Group config, the intent);
the widget also compiles `Companion/API` and `Companion/Theme`.

## Notes

- The app name is a placeholder: the target is `Companion`, and the display name is "Otis".
- `/dev/...` endpoints (Demo menu, Everything I did) only exist outside the cloud.
- The first-run flow intentionally requires a bank connection after the questionnaire. Use the local
  fixture bank for demos; questionnaire answers are self-reported and included in the agent's context
  to prioritize analysis, not treated as verified financial facts.
- All charts render natively with **Swift Charts** (`Views/MoneyOverviewView.swift`, `Views/DashboardView.swift`, `State/ChartSpec.swift`)—both deterministic bank-data charts (`GET /users/{id}/insights`) and Otis's custom `save_dashboard` specs (Myner Chart v1 templates + Vega-Lite v5 adapter), completely offline with zero `WKWebView` or CDN dependencies.
- The Otis artwork in `Resources/Assets.xcassets` is exported from the design canvas component; the
  sleeping mood is the calm face dimmed with a "z".
