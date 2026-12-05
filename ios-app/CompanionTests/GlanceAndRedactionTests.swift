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
        #expect(Money.format(-4.9, currency: "EUR") == "-€4.90")
        #expect(Money.format(2840, currency: "EUR") == "€2,840")
        #expect(Money.format(12, currency: "EUR", cents: true) == "€12.00")
        #expect(Money.format(1000, currency: "HUF") == "1,000 HUF")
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
    private func watcher(state: String, lastRun: String? = nil, summary: String? = nil) -> Watcher {
        let run = lastRun.map { "\"\($0)\"" } ?? "null"
        let sum = summary.map { "\"\($0)\"" } ?? "null"
        return try! Fixtures.decode(Watcher.self, """
        {"id": "subscription-check", "title": "Subscription check", "promise": "p", "state": "\(state)",
         "frequency": "normal", "last_run_at": \(run), "last_summary": \(sum)}
        """)
    }

    @Test func pills() {
        #expect(WatcherCopy.pill(watcher(state: "active")) == nil)
        #expect(WatcherCopy.pill(watcher(state: "paused")) == .paused)
        #expect(WatcherCopy.pill(watcher(state: "preview")) == .preview)
        #expect(WatcherCopy.pill(watcher(state: "broken")) == .fixing)
        #expect(WatcherCopy.label(.fixing) == "Fixing")
    }

    @Test func lastLine() {
        let now = ISO8601.parse("2026-12-07T08:00:30+00:00")!
        #expect(WatcherCopy.lastLine(watcher(state: "active", lastRun: "2026-12-07T08:00:00+00:00", summary: "Nothing new"), now: now)
            == "Last: just now · Nothing new")
        #expect(WatcherCopy.lastLine(watcher(state: "broken", lastRun: "2026-12-07T08:00:00+00:00"), now: now) == "I'm fixing this one")
        #expect(WatcherCopy.lastLine(watcher(state: "active"), now: now) == "Not run yet")
        #expect(WatcherCopy.lastLine(watcher(state: "preview"), now: now) == "Waiting for your yes")
        #expect(WatcherCopy.icon(watcher(state: "active")) == "arrow.triangle.2.circlepath")
    }
}
