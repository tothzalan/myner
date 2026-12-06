import Foundation
import Testing
@testable import Companion

private func glance(safe: Double?, days: Int?, paused: Bool = false, mood: Glance.Mood = .calm, open: Int = 0) -> Glance {
    Glance(
        safeToSpend: safe, low: nil, high: nil, currency: "EUR", payday: nil, daysToPayday: days, computedAt: nil,
        mood: mood, headline: "", openProposals: open, topProposal: nil, paused: paused
    )
}

@Suite struct GlanceCopyTests {
    @Test func fullForecast() {
        let spend = GlanceCopy.spend(glance(safe: 212.7, days: 8))
        #expect(spend == .init(title: "Safe to spend until payday", amount: "about €212", detail: "8 days ≈ €26 a day"))
        #expect(GlanceCopy.widgetNumber(glance(safe: 212.7, days: 8)) == "≈ €212")
        #expect(GlanceCopy.widgetCaption(glance(safe: 212, days: 8)) == "safe to spend · 8 days to payday")
    }

    @Test func noForecastFallsBackToDaysThenNothing() {
        #expect(GlanceCopy.spend(glance(safe: nil, days: 8)) == nil)
        #expect(GlanceCopy.daysToPayday(8) == "8 days to payday")
        #expect(GlanceCopy.widgetNumber(glance(safe: nil, days: 8)) == nil)
        #expect(GlanceCopy.widgetCaption(glance(safe: nil, days: 8)) == "8 days to payday")
        #expect(GlanceCopy.daysToPayday(nil) == nil)
        #expect(GlanceCopy.widgetCaption(glance(safe: nil, days: nil)) == "Watching your money")
    }

    @Test func forecastWithoutPaydayHasNoDetail() {
        #expect(GlanceCopy.spend(glance(safe: 2840, days: nil)) == .init(title: "Safe to spend until payday", amount: "about €2,840", detail: nil))
        #expect(GlanceCopy.widgetCaption(glance(safe: 10, days: nil)) == "safe to spend")
    }

    @Test func edgeDays() {
        #expect(GlanceCopy.daysToPayday(1) == "1 day to payday")
        #expect(GlanceCopy.daysToPayday(0) == "Payday today")
        #expect(GlanceCopy.spend(glance(safe: 50, days: 0))?.detail == "Payday today")
        #expect(GlanceCopy.perDay(-20, days: 5, currency: "EUR") == nil)
    }

    @Test func pausedShowsNoNumber() {
        let g = glance(safe: 212, days: 8, paused: true, mood: .sleeping)
        #expect(GlanceCopy.spend(g) == nil && GlanceCopy.widgetNumber(g) == nil)
        #expect(GlanceCopy.widgetCaption(g) == "Resting until you wake me")
        #expect(GlanceCopy.moodLine(g) == "Sleeping")
    }

    @Test func moodLines() {
        #expect(GlanceCopy.moodLine(glance(safe: nil, days: nil, mood: .peeking, open: 1)) == "Peeking: one thing for you")
        #expect(GlanceCopy.moodLine(glance(safe: nil, days: nil, mood: .peeking, open: 2)) == "Peeking: 2 things for you")
        #expect(GlanceCopy.moodLine(glance(safe: nil, days: nil)) == "All calm")
        #expect(OtisView.Mood(Glance.Mood.peeking) == .thinking)
        #expect(OtisView.Mood(Glance.Mood.sleeping) == .sleeping)
    }

    @Test func money() {
        #expect(Money.format(12.99, currency: "EUR") == "€12.99")
        #expect(Money.format(-4.9, currency: "EUR") == "\u{2212}€4.90")
        #expect(Money.format(2840, currency: "EUR") == "€2,840")
        #expect(Money.format(12, currency: "EUR", cents: true) == "€12.00")
        #expect(Money.format(1000, currency: "HUF") == "1\u{00A0}000\u{00A0}Ft")
    }
}

@Suite struct RedactionTests {
    @Test func amountsLeaveTheLockScreen() {
        #expect(Redaction.money("Storytel charges €12.99 on Friday") == "Storytel charges … on Friday")
        #expect(Redaction.money("Salary of 3 240.00 EUR landed, €40 left") == "Salary of … landed, … left")
        #expect(Redaction.money("Storytel renews Friday") == "Storytel renews Friday")
    }

    @Test func notificationTextFollowsTheSetting() {
        let hidden = Redaction.notification(title: "Basic-Fit up €5", body: "It's **€29.99** from January.", showAmounts: false)
        #expect(hidden.title == "Basic-Fit up …")
        #expect(hidden.body == "It's … from January.")
        #expect(!hidden.body.contains("€"))
        let shown = Redaction.notification(title: "Basic-Fit up €5", body: "It's **€29.99** from January.", showAmounts: true)
        #expect(shown.title == "Basic-Fit up €5" && shown.body == "It's €29.99 from January.")
    }
}

@Suite struct WatcherCopyTests {
    private func watcher(
        state: String, lastRun: String? = nil, summary: String? = nil, result: String? = nil,
        title: String = "Subscription check", nextRun: String? = nil, runs: String = "[]",
        promise: String = "p", does: String? = nil, schedule: String? = "weekly", events: String = #"["transactions.new"]"#
    ) -> Watcher {
        func q(_ v: String?) -> String { v.map { "\"\($0)\"" } ?? "null" }
        return try! Fixtures.decode(Watcher.self, """
        {"id": "w-\(title.count)", "title": "\(title)", "promise": "\(promise)", "state": "\(state)", "frequency": "normal",
         "schedule": \(q(schedule)), "on_events": \(events), "created_at": "2026-12-05T09:00:00+00:00", "does": \(q(does)),
         "last_run_at": \(q(lastRun)), "last_summary": \(q(summary)), "last_result": \(q(result)),
         "next_run_at": \(q(nextRun)), "runs": \(runs), "because": "You pay Netflix and Spotify every month."}
        """)
    }

    @Test func chipsSayWhetherItIsOn() {
        #expect(WatcherCopy.pill(watcher(state: "preview")) == .notOn)
        #expect(WatcherCopy.pill(watcher(state: "active", result: "quiet")) == .on)
        #expect(WatcherCopy.pill(watcher(state: "active", result: "finding")) == .new)
        #expect(WatcherCopy.pill(watcher(state: "paused")) == .paused)
        #expect(WatcherCopy.pill(watcher(state: "broken")) == .fixing)
        #expect(WatcherCopy.label(.notOn) == "Not on yet" && WatcherCopy.label(.new) == "Something new")
    }

    @Test func aCardLeadsWithWhatTheAutomationFound() {
        #expect(WatcherCopy.headline(watcher(state: "preview", summary: " 2 regular payments, 9,844 HUF a month ")) == "2 regular payments, 9,844 HUF a month")
        #expect(WatcherCopy.headline(watcher(state: "preview")) == "Ready when you are")
        #expect(WatcherCopy.headline(watcher(state: "active")) == "Nothing new yet")
        #expect(watcher(state: "active").because == "You pay Netflix and Spotify every month.")
    }

    @Test func statusSaysWhenItLookedAndWhoBuiltIt() {
        let now = ISO8601.parse("2026-12-07T08:00:30+00:00")!
        let on = watcher(state: "active", lastRun: "2026-12-07T08:00:00+00:00", nextRun: "2026-12-14T08:00:00+00:00")
        #expect(WatcherCopy.statusLine(on, now: now) == "Checked just now · Next Mon 14 Dec")
        #expect(WatcherCopy.statusLine(watcher(state: "preview"), now: now) == "Turn it on and it runs by itself.")
        #expect(WatcherCopy.nextRun(watcher(state: "paused", nextRun: "2026-12-14T08:00:00+00:00"), now: now) == nil)
        #expect(WatcherCopy.statusLine(watcher(state: "broken"), now: now).hasPrefix("I'm fixing this one"))
        #expect(WatcherCopy.builtBy(on) == "Built by Otis · 5 Dec")
        #expect(WatcherCopy.builtFrom(on) == "Built by Otis on 5 Dec, from your payments.")
        #expect(WatcherCopy.provenance(on) == "Built by Otis on 5 Dec because you pay Netflix and Spotify every month.")
    }

    @Test func theAutomationsHeaderSaysWhatIsWatchedAndFound() {
        #expect(WatcherCopy.watchingHeader(payees: 14, accounts: 2, foundYearly: nil, currency: "HUF") == "I'm watching 14 payees and 2 accounts.")
        #expect(WatcherCopy.watchingHeader(payees: 1, accounts: 1, foundYearly: nil, currency: nil) == "I'm watching 1 payee and 1 account.")
        let found = WatcherCopy.watchingHeader(payees: nil, accounts: 2, foundYearly: 46_800, currency: "HUF")
        #expect(found?.hasPrefix("I'm watching 2 accounts. Found so far: ") == true && found?.hasSuffix(" a year.") == true)
        #expect(WatcherCopy.watchingHeader(payees: 0, accounts: nil, foundYearly: 0, currency: nil) == nil)
    }

    @Test func theTallyCountsChecksAndFindings() {
        let runs = #"[{"at": "2026-12-06T08:00:00+00:00", "result": "finding", "summary": "Netflix went up"}, {"at": "2026-12-05T08:00:00+00:00", "result": "quiet", "summary": ""}, {"at": "2026-12-04T08:00:00+00:00", "result": "quiet", "summary": ""}]"#
        #expect(WatcherCopy.tally(watcher(state: "active", runs: runs)) == "Ran 3 times · found 1 thing")
        #expect(WatcherCopy.tally(watcher(state: "active")) == nil)
    }

    @Test func cardsReadAsWhenThen() {
        let w = watcher(state: "active", does: "Compare your subscriptions with last month and tell you if a price changes.")
        #expect(WatcherCopy.whenLine(w) == "Once a week and when new payments come in")
        #expect(WatcherCopy.whenIcons(w) == ["clock", "creditcard"])
        #expect(WatcherCopy.thenLine(w) == "Compare your subscriptions with last month and tell you if a price changes")
        // Older automations have no does line: the promise loses its timing.
        let old = watcher(state: "active", promise: "Every Monday I compare your subscriptions with last month.")
        #expect(WatcherCopy.thenLine(old) == "Compare your subscriptions with last month")
        #expect(WatcherCopy.thenLine(watcher(state: "active", promise: "Tells you about fees.")) == "Tells you about fees")
        let manualOnly = watcher(state: "active", schedule: nil, events: "[]")
        #expect(WatcherCopy.whenLine(manualOnly) == "Only when you run it" && WatcherCopy.whenIcons(manualOnly) == ["hand.tap"])
    }

    @Test func theRunLogSaysWhatStartedEachRun() {
        let runs = #"[{"at": "2026-12-06T08:00:00+00:00", "result": "quiet", "summary": "", "trigger": "manual"}, {"at": "2026-12-05T08:00:00+00:00", "result": "finding", "summary": "Netflix went up", "trigger": "event"}, {"at": "2026-12-04T08:00:00+00:00", "result": "error", "summary": "x"}]"#
        let log = WatcherCopy.log(watcher(state: "active", runs: runs))
        #expect(log.map(\.text) == ["Nothing new", "Netflix went up", "Couldn't run"])
        #expect(log.map(\.trigger) == ["You ran it", "New payments", "On schedule"])
        #expect(WatcherCopy.triggerLabel("setup") == "First run")
    }

    @Test func ideasSkipWhatTheUserAlreadyHas() {
        let have = [watcher(state: "active")]  // a subscription check
        #expect(!WatcherCopy.ideas(excluding: have).map(\.title).contains("Subscription check"))
        #expect(WatcherCopy.ideas(excluding: []).count == WatcherCopy.ideas.count)
    }

    @Test func somethingNewSortsFirstAndIconsNeverShowAnEye() {
        let list = [
            watcher(state: "paused", title: "Paused one"),
            watcher(state: "active", result: "quiet", title: "Quiet"),
            watcher(state: "active", result: "finding", title: "Found"),
        ]
        #expect(WatcherCopy.sorted(list).map(\.title) == ["Found", "Quiet", "Paused one"])
        #expect(WatcherCopy.icon(watcher(state: "active")) == "arrow.triangle.2.circlepath")
        #expect(WatcherCopy.icon(watcher(state: "active", title: "Safe to spend")) == "calendar.badge.clock")
        #expect(WatcherCopy.icon(watcher(state: "active", title: "Something else")) == "sparkles")
    }
}
