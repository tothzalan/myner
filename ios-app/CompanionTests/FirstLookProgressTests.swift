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
        #expect(progress([], after: 5).remaining == "About a minute left")
        #expect(progress([], after: 50).remaining == "Less than a minute left")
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
}
