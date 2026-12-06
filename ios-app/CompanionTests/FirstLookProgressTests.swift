import Foundation
import Testing
@testable import Companion

private let t0 = Date(timeIntervalSince1970: 1_800_000_000)

private func step(_ tool: String, _ label: String = "Working on it") -> WakeActivity.Step {
    WakeActivity.Step(label: label, tool: tool, status: .done, at: "")
}

private func progress(_ steps: [WakeActivity.Step], after seconds: TimeInterval, ready: Bool = false) -> FirstLookProgress {
    FirstLookProgress(steps: steps, since: t0, now: t0.addingTimeInterval(seconds), ready: ready)
}

struct FirstLookProgressTests {
    @Test func theStepsMoveTheStageForward() {
        #expect(progress([], after: 2).stage == .reading)
        #expect(progress([step("shell", "Reading your transactions")], after: 5).stage == .payments)
        let helpers = [step("edit_file", "Building a helper"), step("shell"), step("edit_file", "Building a helper")]
        #expect(progress(helpers, after: 20).stage == .payday)
        #expect(progress(helpers + [step("watch")], after: 30).stage == .watching)
        #expect(progress(helpers + [step("watch"), step("tell_story")], after: 40).stage == .writing)
    }

    @Test func theBarNeverGoesBackwardsWithinAStageAndNeverFillsEarly() {
        let early = progress([], after: 1).fraction
        let later = progress([], after: 30).fraction
        #expect(early >= FirstLookProgress.Stage.reading.floor)
        #expect(later > early)
        #expect(progress([step("tell_story")], after: 5).fraction >= FirstLookProgress.Stage.writing.floor)
        #expect(progress([step("tell_story")], after: 10_000).fraction <= 0.95)
        #expect(progress([], after: 10, ready: true).fraction == 1)
    }

    @Test func theTimeLeftIsAnHonestRoughEstimate() {
        #expect(progress([], after: 5).remaining == "About 30 seconds left")
        #expect(progress([], after: 15).remaining == "About 20 seconds left")
        #expect(progress([], after: 22).remaining == "About 10 seconds left")
        #expect(progress([], after: 27).remaining == "Almost there")
        #expect(progress([], after: 200).remaining == "Almost there")
        #expect(progress([step("tell_story")], after: 5).remaining == "Almost there")
        #expect(progress([], after: 5, ready: true).remaining == nil)
    }

    @Test func bankNamesFindTheirBundledIcons() {
        #expect(BankIcon.asset(for: "Revolut") == "bank-revolut")
        #expect(BankIcon.asset(for: "K&H") == "bank-kh")
        #expect(BankIcon.asset(for: "Gránit Bank") == "bank-granit")
        #expect(BankIcon.asset(for: "MBH Bank (ex-MKB Bank)") == "bank-mbh")
        #expect(BankIcon.asset(for: "Erste Bank") == "bank-erste")
        #expect(BankIcon.asset(for: "Triodos Bank") == nil)
    }

    @Test func findingsFillInWithRealValuesAsTheyLand() throws {
        // Before the sync lands: the platform rows are working, Otis's are waiting.
        let before = FirstLookFindings.rows(facts: nil, story: nil, stage: .reading)
        #expect(before.map(\.state) == [.working, .waiting, .waiting, .waiting, .waiting])

        let facts = try Fixtures.decode(FirstLookFacts.self, """
        {"ready": true, "currency": "HUF", "transactions": 412, "accounts": 1,
         "payday": {"day": 10, "next": "2026-12-10"},
         "recurring": [{"counterparty": "Netflix", "amount": 4490, "previous": 3490},
                       {"counterparty": "HBO Max", "amount": 2990, "previous": null}],
         "recurring_total": 7480}
        """)
        let counted = FirstLookFindings.rows(facts: facts, story: nil, stage: .payments)
        #expect(counted.map(\.text).prefix(3) == [
            "Read 412 transactions", "Payday: around the 10th", "2 regular payments · 7\u{00A0}480\u{00A0}Ft a month",
        ])
        #expect(counted[2].detail == "Netflix went up: 3\u{00A0}490\u{00A0}Ft → 4\u{00A0}490\u{00A0}Ft")
        #expect(counted[3].origin == .otis && counted[3].state == .working)

        let story = Story(
            id: "s", kind: .firstLook, title: "First look", createdAt: "",
            cards: [StoryCard(headline: "4 subscriptions", number: "23 670 Ft", caption: nil,
                              lines: ["Netflix", "HBO Max", "iCloud+", "AllYouCanMove"].map { StoryLine(label: $0, value: "") },
                              evidence: nil)],
            proposalId: "p1", seen: false
        )
        let done = FirstLookFindings.rows(facts: facts, story: story, stage: .writing)
        #expect(done.allSatisfy { $0.state == .done })
        #expect(done[3].text == "Subscriptions: Netflix, HBO Max, iCloud+ and 1 more")
        #expect(FirstLookFindings.ordinal(1) == "1st" && FirstLookFindings.ordinal(12) == "12th" && FirstLookFindings.ordinal(23) == "23rd")
    }
}
