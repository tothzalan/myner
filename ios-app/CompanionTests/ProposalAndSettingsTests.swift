import Foundation
import Testing
@testable import Companion

@Suite struct ProposalListTests {
    @Test func capsAtThreeAndOrdersByUrgencyThenNewest() {
        let list = [
            Fixtures.proposal("old-soon", urgency: "soon", created: "2026-12-01T09:00:00+00:00"),
            Fixtures.proposal("whenever", urgency: "whenever", created: "2026-12-05T09:00:00+00:00"),
            Fixtures.proposal("new-soon", urgency: "soon", created: "2026-12-04T09:00:00+00:00"),
            Fixtures.proposal("now", urgency: "now", created: "2026-11-01T09:00:00+00:00"),
            Fixtures.proposal("queued", urgency: "now", status: "queued"),
        ]
        let visible = ProposalList.visible(list)
        #expect(visible.map(\.id) == ["now", "new-soon", "old-soon"])
        #expect(ProposalList.header(count: visible.count) == "Needs you · 3 of 3")
    }

    @Test func hiddenOnesMakeRoomButNeverQueuedOnes() {
        let list = [Fixtures.proposal("a"), Fixtures.proposal("b", status: "approved"), Fixtures.proposal("c")]
        #expect(ProposalList.visible(list, hiding: ["a"]).map(\.id) == ["c"])
    }
}

@Suite struct DecisionBookTests {
    let p = Fixtures.proposal("p1")

    @Test func optimisticHideThenToastOnSuccess() {
        var book = DecisionBook()
        let ok1 = book.send(.tapped(p, .approve))
        #expect(ok1)
        #expect(book.hidden == ["p1"] && book.isSending("p1"))
        book.send(.succeeded(p, .approve))
        #expect(!book.isSending("p1") && book.hidden == ["p1"])
        #expect(book.toast?.text == "Done. I'll take it from here." && book.toast?.failed == false)
    }

    @Test func doubleTapIsIgnored() {
        var book = DecisionBook()
        let ok2 = book.send(.tapped(p, .approve))
        #expect(ok2)
        let ok3 = book.send(.tapped(p, .notNow))
        #expect(!ok3)
        #expect(book.sending["p1"] == .approve)
        book.send(.succeeded(p, .approve))
        let ok4 = book.send(.tapped(p, .approve))
        #expect(!ok4)  // already decided
    }

    @Test func failureRollsBackAndExplains() {
        var book = DecisionBook()
        book.send(.tapped(p, .never))
        book.send(.failed(p, .never, reason: "offline"))
        #expect(book.hidden.isEmpty)
        #expect(book.failures["p1"] == "offline")
        #expect(book.toast?.failed == true)
        // Trying again clears the failure.
        let ok5 = book.send(.tapped(p, .never))
        #expect(ok5)
        #expect(book.failures["p1"] == nil)
    }

    @Test func alreadyAnsweredElsewhereCountsAsDone() {
        var book = DecisionBook()
        book.send(.tapped(p, .approve))
        book.send(.alreadyAnswered(p))
        #expect(book.hidden == ["p1"] && book.toast?.failed == false)
    }

    @Test func pollsForgetDecisionsTheServerHasDropped() {
        var book = DecisionBook()
        book.send(.tapped(p, .notNow))
        book.send(.succeeded(p, .notNow))
        book.send(.polled(open: ["p1"]))  // a poll that raced the decision still hides it
        #expect(book.hidden == ["p1"])
        book.send(.polled(open: []))
        #expect(book.hidden.isEmpty)
    }

    @Test func toastsSayWhatHappensNextAndCanBeDismissed() {
        let watcher = Fixtures.proposal("w", kind: "watcher")
        #expect(DecisionBook.confirmation(watcher, .approve).hasPrefix("Done. I'm watching storytel"))
        #expect(DecisionBook.confirmation(p, .notNow).contains("not now"))
        #expect(DecisionBook.confirmation(p, .never).contains("fewer like this"))
        var book = DecisionBook()
        book.send(.tapped(p, .approve))
        book.send(.succeeded(p, .approve))
        let first = book.toast?.id
        let ok6 = book.send(.dismissToast)
        #expect(ok6 && book.toast == nil)
        let ok7 = book.send(.dismissToast)
        #expect(!ok7)
        let q = Fixtures.proposal("p2")
        book.send(.tapped(q, .approve))
        book.send(.succeeded(q, .approve))
        #expect(book.toast?.id != first)
    }

    @Test func decisionLabels() {
        #expect(DecisionCopy.label(.approve, proposal: p) == "Remind me Tuesday")
        #expect(DecisionCopy.label(.approve, proposal: Fixtures.proposal("x", action: " ")) == "Yes")
        #expect(DecisionCopy.label(.approve, proposal: nil) == "Yes")
        #expect(DecisionCopy.label(.notNow, proposal: p) == "Not now")
        #expect(DecisionCopy.label(.never, proposal: p) == "Fewer like this")
    }
}

@Suite struct SettingsMachineTests {
    private func loaded() -> SettingsMachine {
        var m = SettingsMachine()
        m.send(.start)
        m.send(.loaded(.defaults))
        return m
    }

    @Test func editsShowAtOnceAndTheServerCopyWins() {
        var m = loaded()
        let ok8 = m.send(.edit(.paused(true)))
        #expect(ok8)
        #expect(m.shown?.paused == true && m.confirmed?.paused == false && m.isSaving)
        var server = Settings.defaults
        server.paused = true
        m.send(.saved(server, revision: m.revision))
        #expect(m.shown == server && m.confirmed == server && !m.isSaving)
    }

    @Test func failedSaveRollsBack() {
        var m = loaded()
        m.send(.edit(.frequency(.daily)))
        m.send(.saveFailed("offline", revision: m.revision))
        #expect(m.shown?.frequency == .weekly)
        #expect(m.saveError == "offline")
        m.send(.dismissError)
        #expect(m.saveError == nil)
    }

    @Test func anOlderReplyCannotUndoANewerTap() {
        var m = loaded()
        m.send(.edit(.tone(.direct)))
        let first = m.revision
        m.send(.edit(.lockScreenAmounts(true)))
        let second = m.revision
        var afterFirst = Settings.defaults
        afterFirst.tone = .direct
        m.send(.saved(afterFirst, revision: first))
        #expect(m.shown?.lockScreenAmounts == true && m.shown?.tone == .direct)  // newest edit still shown
        m.send(.saveFailed("offline", revision: second))
        #expect(m.shown == afterFirst)  // rolled back to the confirmed copy
    }

    @Test func noOpEditsAndEditsBeforeLoadingAreRefused() {
        var empty = SettingsMachine()
        let ok9 = empty.send(.edit(.paused(true)))
        #expect(!ok9)
        var m = loaded()
        let ok10 = m.send(.edit(.frequency(.weekly)))
        #expect(!ok10)
        let ok11 = m.send(.saved(.defaults, revision: 99))
        #expect(!ok11)
        #expect(m.effective == .defaults)
    }

    @Test func patchesCarryOnlyTheChange() {
        #expect(SettingsMachine.Change.paused(true).patch == SettingsPatch(paused: true))
        #expect(SettingsMachine.Change.frequency(.few).patch == SettingsPatch(frequency: .few))
        #expect(SettingsCopy.title(.urgent) == "Only when it's urgent")
    }
}

@Suite struct MuseLessonsTests {
    @Test func notificationsAreAskedForOnlyWhenAWatcherIsKept() {
        #expect(NotificationAsk.shouldAsk(after: .approve, on: .watcher))
        #expect(!NotificationAsk.shouldAsk(after: .approve, on: .action))
        #expect(!NotificationAsk.shouldAsk(after: .notNow, on: .watcher))
        #expect(!NotificationAsk.shouldAsk(after: .never, on: .watcher))
    }

    @Test func watcherDetailsComeFromItsSpec() throws {
        let json = #"{"id":"forecast","title":"Safe to spend","promise":"p","schedule":"daily","on_events":["salary.detected","transactions.new"],"state":"preview","frequency":"normal"}"#
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        var w = try decoder.decode(Watcher.self, from: Data(json.utf8))
        let rows = WatcherCopy.details(w, frequency: .weekly)
        #expect(rows.map(\.label) == ["Checks", "Reads", "May message you", "Never", "Stop it"])
        #expect(rows[0].value == "Every morning and when your salary lands and when new payments come in")
        #expect(rows[2].value.contains("Sunday recap"))
        #expect(WatcherCopy.details(w, frequency: .urgent)[2].value.hasPrefix("Only if money"))
        w.frequency = .less
        #expect(WatcherCopy.details(w, frequency: .daily)[0].value.hasPrefix("Every other morning"))
    }

    @Test func noticedCorrectionStartsAMessage() {
        let line = StoryLine(label: "Payday", value: "around the 10th")
        #expect(NoticedCopy.correction(line) == "That's not right: Payday isn't around the 10th. It's ")
    }

    @Test func storyFiguresReadLikeWords() {
        #expect(StoryCopy.figure("2026-12-10") == "Thu 10 Dec")
        #expect(StoryCopy.figure("3,200") == "3,200")
        #expect(StoryCopy.figure("2026-13-45") == "2026-13-45")
    }

    @Test func firstLookDecodesWhatOtisNoticed() throws {
        let json = #"{"id":"s1","kind":"first_look","title":"First look","created_at":"2026-12-05T09:00:00+00:00","cards":[{"headline":"h"}],"proposal_id":null,"noticed":[{"label":"Payday","value":"the 10th"}],"seen":false}"#
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let story = try decoder.decode(Story.self, from: Data(json.utf8))
        #expect(story.noticed == [StoryLine(label: "Payday", value: "the 10th")])
    }
}

@Suite struct BecauseCopyTests {
    @Test func lowercasesOnlyOrdinaryFirstWords() {
        #expect("Your salary lands on the 10th".lowercasedFirst == "your salary lands on the 10th")
        #expect("I found four subscriptions".lowercasedFirst == "I found four subscriptions")
        #expect("ING charged a fee".lowercasedFirst == "ING charged a fee")
        #expect("Netflix went up".lowercasedFirst == "Netflix went up")
        #expect("".lowercasedFirst == "")
    }
}
