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
        #expect(ProposalList.header == "Needs you")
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
        #expect(book.toast?.text == "On it. I'll show you what I find." && book.toast?.failed == false)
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
        #expect(DecisionBook.confirmation(watcher, .approve) == "Done. Storytel renews Friday is on. You'll find it in Automations.")
        #expect(DecisionBook.confirmation(p, .notNow) == "Okay, I'll leave it for now.")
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
        #expect(rows.map(\.label) == ["Runs", "Reads", "May message you", "Never", "Turn it off"])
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
        #expect("A few charges".lowercasedFirst == "a few charges")
        #expect("".lowercasedFirst == "")
    }
}

@Suite struct CardCopyTests {
    @Test func eachKindHasItsOwnTag() {
        #expect(CardCopy.tag(Fixtures.proposal("a")).text == "Heads-up")
        #expect(CardCopy.tag(Fixtures.proposal("w", kind: "watcher")).text == "New automation")
        #expect(CardCopy.tag(Fixtures.proposal("q", kind: "question")).text == "Quick question")
    }

    @Test func theMoneyLineUsesTheCardsOwnCurrency() {
        let huf = Fixtures.proposal("a", extra: #""amount": 6900, "currency": "HUF", "#)
        #expect(CardCopy.moneyLine(huf, fallbackCurrency: "EUR") == "6\u{00A0}900\u{00A0}Ft")
        // Older cards without a currency take the user's main one; with neither, no line rather than a guess.
        let old = Fixtures.proposal("b", extra: #""amount": 12.5, "#)
        #expect(CardCopy.moneyLine(old, fallbackCurrency: "EUR") == "€13")
        #expect(CardCopy.moneyLine(old, fallbackCurrency: nil) == nil)
        #expect(CardCopy.moneyLine(Fixtures.proposal("c"), fallbackCurrency: "EUR") == nil)
    }

    @Test func aNewAutomationShowsWhatItGivesYouRightNow() {
        let helper = Fixtures.proposal("w", kind: "watcher", action: "Keep it", extra: #""preview": "Safe to spend: 412,000 HUF until 10 Dec", "#)
        #expect(CardCopy.moneyLine(helper, fallbackCurrency: "HUF") == "Right now: Safe to spend: 412,000 HUF until 10 Dec")
        #expect(CardCopy.moneyLine(Fixtures.proposal("x", kind: "watcher"), fallbackCurrency: "HUF") == nil)
        #expect(DecisionCopy.label(.approve, proposal: helper) == "Turn on")  // older cards said "Keep it"
    }
}


@Suite struct CalmCardTests {
    @Test func theCalmLineIsNeverShownTwice() {
        #expect(!ProposalList.showsCalmCard(headline: "All calm. Nothing needs you."))
        #expect(!ProposalList.showsCalmCard(headline: " All calm. Nothing needs you. "))
        #expect(ProposalList.showsCalmCard(headline: "Payday in 5 days"))
        #expect(ProposalList.showsCalmCard(headline: nil))
    }
}

private func card(_ title: String, _ fields: String) -> Proposal {
    try! Fixtures.decode(Proposal.self, """
    {"id": "c", "kind": "action", "title": "\(title)", "because": "it changed", "action": "See cheaper plans",
     "effect": "I'll compare.", "confidence": "high", "urgency": "soon", "status": "open",
     "created_at": "2026-12-05T09:00:00+00:00", \(fields)}
    """)
}

private func priceRise(title: String = "Spotify went up") -> Proposal {
    card(title, """
    "currency": "HUF", "was": 1990, "now": 2490, "period": "month", "yearly_impact": 6000,
    "why_now": "Charged yesterday", "history": [1990, 1990, 1990, 2490]
    """)
}

@Suite struct HeroCardCopyTests {
    @Test func aPriceChangeReadsAsWasNowAndAYear() {
        let p = priceRise()
        #expect(p.whyNow == "Charged yesterday" && p.history == [1990, 1990, 1990, 2490])
        #expect(CardCopy.change(p, fallbackCurrency: nil) == "1\u{00A0}990\u{00A0}Ft → 2\u{00A0}490\u{00A0}Ft a month")
        #expect(CardCopy.yearly(p, fallbackCurrency: nil) == "+6\u{00A0}000\u{00A0}Ft a year if nothing changes")
        #expect(CardCopy.promise(p) == "Nothing changes until you say so.")
        #expect(CardCopy.question(p) == "Can I pay less for Spotify?")
        // A plain card keeps its old shape.
        let plain = Fixtures.proposal("x")
        #expect(CardCopy.change(plain, fallbackCurrency: "EUR") == nil && CardCopy.yearly(plain, fallbackCurrency: "EUR") == nil)
        #expect(CardCopy.question(plain) == "Tell me more about this: Storytel renews Friday")
    }

    @Test func aSavingOnOfferIsNotAWarning() {
        let fee = card("You pay more in bank fees than you need to", """
        "currency": "HUF", "now": 2900, "alternative": 0, "period": "month", "yearly_impact": 34800
        """)
        #expect(CardCopy.yearly(fee, fallbackCurrency: nil) == "About 34\u{00A0}800\u{00A0}Ft a year")
        #expect(CardCopy.change(fee, fallbackCurrency: nil) == "2\u{00A0}900\u{00A0}Ft a month · from 0\u{00A0}Ft elsewhere")
        #expect(CardCopy.payee(fee) == nil)
    }
}

@Suite struct HomeCopyTests {
    @Test func otisFaceIsTheStatusLight() {
        #expect(HomeCopy.mood(glance: .sleeping, busy: true, waiting: 2, paused: false) == .thinking)
        #expect(HomeCopy.mood(glance: .sleeping, busy: false, waiting: 2, paused: false) == .glad)
        #expect(HomeCopy.mood(glance: .sleeping, busy: false, waiting: 0, paused: false) == .calm)
        #expect(HomeCopy.mood(glance: .calm, busy: false, waiting: 0, paused: true) == .sleeping)
    }

    @Test func theBubbleStatesTheFindingNotACount() {
        let g = HomeCopy.greeting(hour: 9, name: "Dani")
        #expect(g == "Morning, Dani.")
        #expect(HomeCopy.bubble(greeting: g, working: nil, top: priceRise(), paused: false, headline: "2 things need you")
            == "Morning, Dani. Spotify went up.")
        #expect(HomeCopy.bubble(greeting: g, working: "Checking your subscriptions…", top: priceRise(), paused: false, headline: nil)
            == "Checking your subscriptions…")
        #expect(HomeCopy.bubble(greeting: g, working: nil, top: nil, paused: false, headline: "Payday in 5 days")
            == "Morning, Dani. Payday in 5 days.")
    }

    @Test func suggestionsComeFromTheUsersOwnCards() {
        let s = HomeCopy.suggestions(cards: [priceRise()], glance: nil)
        #expect(s.first == "Can I pay less for Spotify?" && s.count == 3)
        #expect(HomeCopy.guardrail(queued: 0) == "I interrupt you at most once a day.")
        #expect(HomeCopy.guardrail(queued: 3).hasSuffix("3 more are waiting for your weekly recap."))
    }
}
