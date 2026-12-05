import Foundation
import Testing
@testable import Companion

private let t0 = Date(timeIntervalSince1970: 1_800_000_000)

private func step(_ label: String, _ status: WakeActivity.Step.Status) -> WakeActivity.Step {
    .init(label: label, tool: "t", status: status, at: "")
}

private func activity(_ messageId: String?, steps: [WakeActivity.Step], seconds: TimeInterval = 5) -> WakeActivity {
    let iso = ISO8601DateFormatter()
    return WakeActivity(
        wakeId: "w", kind: "chat", reason: "r", messageId: messageId, phase: .done, detail: "",
        steps: steps, startedAt: iso.string(from: t0), updatedAt: iso.string(from: t0 + seconds)
    )
}

@Suite struct MessageFormatTests {
    @Test func headingsBecomeLeadsAndListsGroup() {
        let text = """
        ## Your **December**

        Salary landed.
        It was early.

        - Rent €1,100
        - Gym €39
        1. First
        2. Second
        ---
        Done.
        """
        #expect(MessageFormat.blocks(text) == [
            .lead("Your December"),
            .paragraph("Salary landed. It was early."),
            .bullets(["Rent €1,100", "Gym €39"]),
            .numbered(["First", "Second"]),
            .paragraph("Done."),
        ])
    }

    @Test func tablesBecomeRowsWithoutTheHeader() {
        let text = """
        | Item | Amount |
        |---|---:|
        | Netflix | €13.99 |
        | Gym | €39 |
        """
        #expect(MessageFormat.blocks(text) == [.bullets(["Netflix · €13.99", "Gym · €39"])])
    }

    @Test func codeFencesStayVerbatim() {
        #expect(MessageFormat.blocks("```\nx = 1\n- not a bullet\n```") == [.code("x = 1\n- not a bullet")])
    }

    @Test func inlineMarkdownIsParsedAndMoneyIsEmphasised() {
        let attr = MessageFormat.inline("Your **salary** was 3,240.00 EUR, about €40 more.")
        #expect(String(attr.characters) == "Your salary was 3,240.00 EUR, about €40 more.")
        let amounts = MessageFormat.moneyRanges(in: attr).map { String(attr[$0].characters) }
        #expect(amounts == ["3,240.00 EUR", "€40"])
    }

    @Test func plainStripsMarkdownForVoiceOver() {
        #expect(MessageFormat.plain("## Hi\n\n- **one**\n- two") == "Hi\n\none\ntwo")
    }
}

@Suite struct ChatTraceTests {
    @Test func theRunThatWroteAReplyBecomesItsTrace() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "hi"))
        m.send(.accepted(id: "a", messageId: "m1", at: t0))
        let r = activity("m1", steps: [step("Reading your transactions", .done)])
        m.send(.activityPolled([r], at: t0 + 1))
        m.send(.repliesArrived(["m1"]))
        m.send(.historyLoaded([
            ChatLine(id: "1", fromUser: true, text: "old"), ChatLine(id: "2", fromUser: false, text: "old answer"),
            ChatLine(id: "3", fromUser: true, text: "hi"), ChatLine(id: "4", fromUser: false, text: "hello"),
        ]))
        #expect(m.traces == ["4": r])
        #expect(m.outgoing.isEmpty)
    }

    @Test func pastRunsGetFriendlyTitles() {
        #expect(RunCopy.title(kind: "event", reason: "salary.detected") == "Noticed your salary")
        #expect(RunCopy.title(kind: "schedule", reason: "check December salary arrival") == "Did a check-in I'd planned")
    }

    @Test func minutePrecisionTimestampsParse() {
        #expect(ISO8601.parse("2026-12-04T21:27+00:00") == Date(timeIntervalSince1970: 1_796_419_620))
    }

    @Test func relativeTimeSaysJustNowForTheFirstMinute() {
        #expect(RelativeTime.format(t0, now: t0 + 20) == "just now")
        #expect(RelativeTime.format(t0, now: t0 + 180) != "just now")
    }

    @Test func workedSummary() {
        #expect(ActivityCopy.worked(activity(nil, steps: [step("a", .done), step("b", .done)], seconds: 75)) == "Worked 1m 15s · 2 steps")
        #expect(ActivityCopy.worked(activity(nil, steps: [], seconds: 3)) == "Thought for 3s")
    }
}
