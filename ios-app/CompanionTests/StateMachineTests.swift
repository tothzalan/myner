import Foundation
import Testing
@testable import Companion

private let t0 = Date(timeIntervalSince1970: 1_800_000_000)

private func run(
    _ id: String,
    kind: String = "chat",
    phase: WakeActivity.Phase,
    messageId: String? = nil,
    steps: [WakeActivity.Step] = [],
    detail: String = "",
    started: Date = t0
) -> WakeActivity {
    let iso = ISO8601DateFormatter().string(from: started)
    return WakeActivity(
        wakeId: id, kind: kind, reason: "r", messageId: messageId, phase: phase, detail: detail,
        steps: steps, startedAt: iso, updatedAt: iso
    )
}

private func step(_ label: String, _ status: WakeActivity.Step.Status) -> WakeActivity.Step {
    .init(label: label, tool: "t", status: status, at: "")
}

@Suite struct ActivityMachineTests {
    @Test func requestQueuesThenWorksThenFinishesThenIdles() {
        var m = ActivityMachine()
        m.send(.requested(label: "Payday lands", at: t0))
        #expect(m.state == .queued(label: "Payday lands", since: t0))
        #expect(m.isBusy)

        let live = run("w1", phase: .working, steps: [step("Checking your bank", .running)])
        m.send(.polled([live], at: t0 + 1))
        #expect(m.state == .working(live))

        let done = run("w1", phase: .done, steps: [step("Checking your bank", .done)])
        m.send(.polled([done], at: t0 + 3))
        #expect(m.state == .finished(done, at: t0 + 3))
        #expect(!m.isBusy)

        m.send(.tick(t0 + 3 + ActivityMachine.linger - 1))
        #expect(m.state == .finished(done, at: t0 + 3))
        m.send(.tick(t0 + 3 + ActivityMachine.linger + 1))
        #expect(m.state == .idle)
    }

    @Test func queuedRunThatFinishedBetweenPollsStillShowsItsResult() {
        var m = ActivityMachine()
        m.send(.requested(label: "Sync bank", at: t0))
        let old = run("old", phase: .done, started: t0 - 600)
        m.send(.polled([old], at: t0 + 1))
        #expect(m.state == .queued(label: "Sync bank", since: t0))  // an old run is not this one
        let fast = run("w2", phase: .done, started: t0 + 0.5)
        m.send(.polled([fast, old], at: t0 + 2))
        #expect(m.state == .finished(fast, at: t0 + 2))
    }

    @Test func queueTimesOutAndFailedRequestsReturnToIdle() {
        var m = ActivityMachine()
        m.send(.requested(label: "x", at: t0))
        m.send(.tick(t0 + ActivityMachine.queueTimeout + 1))
        #expect(m.state == .idle)
        m.send(.requested(label: "x", at: t0))
        m.send(.requestFailed)
        #expect(m.state == .idle)
    }

    @Test func otisStartingOnHisOwnShowsProgressAndOldRunsDoNot() {
        var m = ActivityMachine()
        m.send(.polled([run("old", phase: .done)], at: t0))
        #expect(m.state == .idle)
        let scheduled = run("s", kind: "schedule", phase: .thinking)
        m.send(.polled([scheduled], at: t0))
        #expect(m.state == .working(scheduled))
    }

    @Test func aNewRequestDoesNotHideLiveProgress() {
        var m = ActivityMachine()
        let live = run("w", phase: .thinking)
        m.send(.polled([live], at: t0))
        m.send(.requested(label: "x", at: t0))
        #expect(m.state == .working(live))
    }

    @Test func copyDescribesTheCurrentStep() {
        #expect(ActivityCopy.status(run("w", phase: .thinking)) == "Thinking…")
        let working = run("w", phase: .working, steps: [step("Checking my notes", .done), step("Drawing a chart", .running)])
        #expect(ActivityCopy.status(working) == "Drawing a chart…")
        #expect(ActivityCopy.headline(run("w", kind: "bank_sync", phase: .done)) == "Checking your bank")
    }
}

@Suite struct ChatMachineTests {
    @Test func happyPath() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "  hi  "))
        #expect(m.outgoing.map(\.phase) == [.sending])
        #expect(m.lines.last?.text == "hi")
        #expect(m.isWaiting)

        m.send(.accepted(id: "a", messageId: "m1", at: t0))
        #expect(m.awaitingMessageId == "m1")

        m.send(.repliesArrived(["other"]))
        #expect(m.outgoing.first?.phase == .awaitingReply(messageId: "m1", since: t0))
        m.send(.repliesArrived(["m1"]))
        #expect(m.outgoing.first?.phase == .replied(messageId: "m1"))
        #expect(!m.isWaiting)
        #expect(m.needsHistory)

        let stored = [ChatLine(id: "1", fromUser: true, text: "hi"), ChatLine(id: "2", fromUser: false, text: "hello")]
        m.send(.historyLoaded(stored))
        #expect(m.outgoing.isEmpty)
        #expect(m.lines == stored)
    }

    @Test func emptyMessagesAreIgnored() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "   "))
        #expect(m.outgoing.isEmpty)
    }

    @Test func sendFailureCanBeRetried() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "hi"))
        m.send(.sendFailed(id: "a", reason: "offline"))
        guard case .failed? = m.outgoing.first?.phase else { Issue.record("expected failed"); return }
        #expect(!m.isWaiting)
        m.send(.accepted(id: "a", messageId: "m", at: t0))  // not allowed from failed
        guard case .failed? = m.outgoing.first?.phase else { Issue.record("expected still failed"); return }
        m.send(.retry(id: "a"))
        #expect(m.outgoing.first?.phase == .sending)
        m.send(.discard(id: "a"))
        #expect(m.outgoing.isEmpty)
    }

    @Test func aFailedRunEndsTheWait() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "hi"))
        m.send(.accepted(id: "a", messageId: "m1", at: t0))
        m.send(.activityPolled([run("w", phase: .working, messageId: "m1")], at: t0 + 1))
        #expect(m.isWaiting)
        m.send(.activityPolled([run("w", phase: .failed, messageId: "m1", detail: "Busy")], at: t0 + 2))
        #expect(m.outgoing.first?.phase == .failed("Busy"))
    }

    @Test func aMessageNobodyPicksUpFailsAfterTheTimeout() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "hi"))
        m.send(.accepted(id: "a", messageId: "m1", at: t0))
        m.send(.activityPolled([], at: t0 + ChatMachine.pickupTimeout - 1))
        #expect(m.isWaiting)
        m.send(.activityPolled([], at: t0 + ChatMachine.pickupTimeout + 1))
        #expect(m.outgoing.first?.phase == .failed("Otis didn't pick that up."))
    }

    @Test func aSlowReplyTimesOut() {
        var m = ChatMachine()
        m.send(.submitted(id: "a", text: "hi"))
        m.send(.accepted(id: "a", messageId: "m1", at: t0))
        m.send(.tick(t0 + ChatMachine.replyTimeout + 1))
        #expect(!m.isWaiting)
    }
}

@Suite struct SmallMachineTests {
    @Test func connection() {
        var c = Connection.connecting
        c.send(.pollFailed("down"))
        #expect(c == .offline("down"))
        c.send(.pollSucceeded)
        #expect(c == .online)
    }

    @Test func actionRunsOneAtATime() {
        var a = ActionState.idle
        let started = a.send(.start("one"))
        #expect(started)
        let second = a.send(.start("two"))
        #expect(!second)
        #expect(a.isRunning("one"))
        a.send(.failed("boom"))
        #expect(a == .failed("one", reason: "boom"))
        a.send(.dismiss)
        #expect(a == .idle)
        let late = a.send(.succeeded)
        #expect(!late)
    }

    @Test func feedbackBlocksDoubleTaps() {
        var f = FeedbackState.idle
        let first = f.send(.tapped(.opened))
        #expect(first)
        let double = f.send(.tapped(.muted))
        #expect(!double)
        #expect(f.sending == .opened)
        f.send(.failed("x"))
        #expect(f == .failed(.opened, reason: "x"))
        let again = f.send(.tapped(.dismissed))
        #expect(again)
        f.send(.succeeded)
        #expect(f == .idle)
    }

    @Test func loadKeepsLastGoodValue() {
        var l = LoadState<Int>.idle
        l.send(.start)
        l.send(.succeeded(1))
        #expect(l == .loaded(1))
        l.send(.start)
        #expect(l == .loading(previous: 1))
        l.send(.failed("x"))
        #expect(l.value == 1 && l.error == "x")
        l.send(.succeeded(2))  // ignored: not loading
        #expect(l.value == 1)
    }

    @Test func inboxTrackerAnnouncesOnlyNewNotificationsAfterFirstLoad() throws {
        func item(_ id: String, _ status: String = "new", kind: String = "notification") throws -> InboxItem {
            let json = """
            {"id":"\(id)","user_id":"a","kind":"\(kind)","title":"t","body":"b","template":null,
             "created_at":"","wake_id":null,"status":"\(status)","data":{}}
            """
            let d = JSONDecoder()
            d.keyDecodingStrategy = .convertFromSnakeCase
            return try d.decode(InboxItem.self, from: Data(json.utf8))
        }
        var t = InboxTracker()
        let history = t.ingest([try item("1")])
        #expect(history.isEmpty)
        let announced = t.ingest([try item("1"), try item("2"), try item("3", "opened"), try item("4", kind: "chat_reply")])
        #expect(announced.map(\.id) == ["2"])
        let repeated = t.ingest([try item("2")])
        #expect(repeated.isEmpty)
    }

    @Test func pollFasterWhileOtisWorks() {
        var a = ActivityMachine()
        #expect(PollPolicy.interval(connection: .online, activity: a, chat: ChatMachine()) == .seconds(4))
        a.send(.requested(label: "x", at: t0))
        #expect(PollPolicy.interval(connection: .online, activity: a, chat: ChatMachine()) == .milliseconds(800))
        #expect(PollPolicy.interval(connection: .offline("x"), activity: a, chat: ChatMachine()) == .seconds(5))
    }
}
