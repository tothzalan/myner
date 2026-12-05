# Project memory

## Product intent & audience

- FutureMe: premium iOS personal finance app — personalized insights + proactive recommendations to improve financial futures.
- Audience: consumers who want a trustworthy, realistic money product; must feel production-grade, not a demo.
- Primary nav: Home, Insights, Goals, Subscriptions, Profile, plus a Future Projection scenario planner (accessed via floating button, not a tab).
- Prototype: fully clickable mobile app in an iPhone-style frame (full screen on mobile), built with Vite + React, realistic demo data hardcoded in-app.

## Brand personality & voice

- Trustworthy, professional, calm; "invisible, helpful AI" — never flashy or chatbot-first.
- Concrete, quantified copy: "You could save approximately $18/month by cancelling unused subscriptions."
- Financial flows should mirror real-world trust patterns (e.g., explicit security/encryption notes, read-only access language) to reinforce credibility.

## Visual design & UX direction

- Inspired by Apple Wallet/Health, Revolut, Monzo, Copilot Money, Wealthfront.
- Palette: warm off-white background, charcoal text, muted sage greens (positive), soft amber (warnings/unused subs), soft grays, minimal accents. No neon, purple gradients, glow, or futuristic AI visuals.
- Clean minimal layout, generous whitespace, simple typography, strong information hierarchy.
- Prefer actionable cards over charts; charts only where needed (projection) and kept simple.
- Interactions: cards actionable/dismissible, subscriptions cancellation updates totals live, goal "+$100" recalculates completion dates, sliders drive projection with 1/5/10-year milestones, working toggles in Profile.
- Multi-step flows use bottom-sheet modals (Plaid-style): bank pick (searchable list of real institutions), credential entry, 6-digit verification, connecting state, success with accounts found. Steps disable controls until valid; sheet dismissible any time before connecting.

## Decisions, constraints & rationale

- Screen set: Home (savings progress, monthly spending, upcoming bills, savings opportunities), Insights (observation + explanation + annual impact + recommended action), Goals (Emergency Fund, Home Down Payment, Travel Fund), Subscriptions (monthly/annual cost, last-used, unused highlighted), Future Projection (monthly savings / salary increase / investment rate scenarios), Profile (preferences, risk tolerance, connected accounts, privacy).
- All state updates are local/in-memory; realistic sample data lives in the app for instant interactivity.
- Bank linking modal (Profile): tapping any account row or "Link another account" opens the flow; completing it adds connected accounts (checking, savings, credit card) to the list; a "needs reconnect" account (Fidelity) jumps straight to sign-in and flips back to Connected on completion.
- Lucide icons for logos/icons; `@/` alias for imports (per `.bolt/prompt`).

## Open questions & assumptions

- No backend/auth assumed; bank linking is fully mocked but styled to feel like a real Plaid-powered flow.
- Currency is USD; single-user demo persona assumed.
- Exact typography scale and dark mode support not yet specified.