import Foundation
import Testing
@testable import Companion

private let t0 = Date(timeIntervalSince1970: 1_800_000_000)
private let ing = Bank(id: "ing", name: "ING", short: "ING", color: "#F26A1B", popular: true)
private let authURL = URL(string: "http://127.0.0.1:8000/mock-bank/consent?session=s1")!
private let source = Source(
    id: "src-ing-1", kind: "bank", bank: "ing", name: "ING",
    accounts: [SourceAccount(id: "a1", name: "Betaalrekening", ibanLast4: "4471")],
    status: .active, validUntil: nil, connectedAt: nil, lastSyncedAt: nil
)
private let story = Story(
    id: "st", kind: .firstLook, title: "First look", createdAt: "", cards: [StoryCard(headline: "Hi", number: nil, caption: nil, lines: nil, evidence: nil)],
    proposalId: "p1", seen: false
)

/// A machine walked to the bank's page.
private func authorizing() -> OnboardingMachine {
    var m = OnboardingMachine()
    m.send(.begin)
    m.send(.banksRequested)
    m.send(.banksLoaded([ing]))
    m.send(.picked(ing))
    m.send(.connectStarted(sessionId: "s1", authURL: authURL))
    return m
}

@Suite struct OnboardingMachineTests {
    @Test @MainActor func cancellingAddedSourceKeepsTheCurrentLaunchGate() {
        let store = AppStore()
        let initialGate = store.gate

        store.addSource()
        #expect(store.isAddingSource)
        #expect(store.gate == initialGate)

        store.cancelAddingSource()
        #expect(!store.isAddingSource)
        #expect(store.gate == initialGate)
    }

    @Test func sampleDataGoesThroughTheSameLiveReveal() {
        var m = OnboardingMachine()
        let ok = m.send(.sampleConnected(source, at: t0))
        #expect(ok && m.step == .connected(source, since: t0) && m.waitingForFirstLook)
        let again = m.send(.sampleConnected(source, at: t0))
        #expect(!again)  // only before a bank is connected
        var fromPicker = OnboardingMachine()
        fromPicker.send(.begin)
        let picked = fromPicker.send(.sampleConnected(source, at: t0))
        #expect(picked)
    }

    @Test func happyPathToHome() {
        var m = OnboardingMachine()
        #expect(m.step == .explainer)
        let ok1 = m.send(.begin)
        #expect(ok1)
        #expect(m.step == .picker && m.needsBanks)
        m.send(.banksRequested)
        #expect(m.banks.isLoading && !m.needsBanks)
        m.send(.banksLoaded([ing]))
        #expect(m.banks.value == [ing])
        m.send(.picked(ing))
        #expect(m.step == .connecting(ing))
        m.send(.connectStarted(sessionId: "s1", authURL: authURL))
        #expect(m.pendingAuth?.sessionId == "s1")
        m.send(.authReturned(URL(string: "otis://connected?session=s1")!))
        #expect(m.step == .finishing(ing, sessionId: "s1"))
        m.send(.callbackSucceeded(source, at: t0))
        #expect(m.step == .connected(source, since: t0) && m.waitingForFirstLook && m.source == source)
        let ok2 = m.send(.showStory)
        #expect(!ok2)  // nothing to show yet
        m.send(.firstLookArrived(story))
        #expect(!m.waitingForFirstLook)
        m.send(.proposalLoaded(Fixtures.proposal("p1", kind: "watcher", action: "Yes, watch them")))
        m.send(.showStory)
        #expect(m.step == .story(story))
        let ok3 = m.send(.decide(.approve))
        #expect(ok3)
        #expect(m.decision == .sending(.approve))
        m.send(.decisionSucceeded)
        #expect(m.isDone && m.decision == .idle)
    }

    @Test func cancellingTheBankPageGoesBackToThePickerWithAGentleLine() {
        var m = authorizing()
        m.send(.authCancelled)
        #expect(m.step == .picker)
        #expect(m.note?.contains("No problem") == true)
        #expect(m.banks.value == [ing])  // the list is kept

        var viaURL = authorizing()
        viaURL.send(.authReturned(URL(string: "otis://connected?session=s1&error=cancelled")!))
        #expect(viaURL.step == .picker && viaURL.note?.contains("No problem") == true)
    }

    @Test func errorsAlongTheWayReturnToThePicker() {
        var connect = OnboardingMachine()
        connect.send(.begin)
        connect.send(.picked(ing))
        connect.send(.connectFailed("timeout"))
        #expect(connect.step == .picker && connect.note?.contains("couldn't reach ING") == true)

        var browser = authorizing()
        browser.send(.authFailed("no window"))
        #expect(browser.step == .picker && browser.note != nil)

        var wrongSession = authorizing()
        wrongSession.send(.authReturned(URL(string: "otis://connected?session=other")!))
        #expect(wrongSession.step == .picker)

        var callback = authorizing()
        callback.send(.authReturned(URL(string: "otis://connected?session=s1")!))
        callback.send(.callbackFailed("500"))
        #expect(callback.step == .picker && callback.note?.contains("couldn't finish") == true)

        // Picking again clears the note.
        callback.send(.picked(ing))
        #expect(callback.note == nil)
    }

    @Test func bankListFailureCanBeRetried() {
        var m = OnboardingMachine()
        m.send(.begin)
        m.send(.banksRequested)
        let ok4 = m.send(.banksRequested)
        #expect(!ok4)  // already loading
        m.send(.banksFailed("offline"))
        #expect(m.banks.error == "offline")
        let ok5 = m.send(.banksRequested)
        #expect(ok5)
        m.send(.banksLoaded([ing]))
        #expect(m.banks == .loaded([ing]))
    }

    @Test func slowFirstLookOffersAWayOnAfterPatience() {
        var m = authorizing()
        m.send(.authReturned(URL(string: "otis://connected?session=s1")!))
        m.send(.callbackSucceeded(source, at: t0))
        m.send(.tick(t0 + OnboardingMachine.firstLookPatience - 1))
        #expect(!m.slow)
        m.send(.tick(t0 + OnboardingMachine.firstLookPatience + 1))
        #expect(m.slow)
        m.send(.firstLookArrived(story))
        m.send(.tick(t0 + OnboardingMachine.firstLookPatience + 2))
        #expect(!m.slow)
        let ok6 = m.send(.skip)
        #expect(ok6 && m.isDone)
    }

    @Test func storyDecisionIgnoresDoubleTapsAndCanBeRetriedAfterFailure() {
        var m = authorizing()
        m.send(.authReturned(URL(string: "otis://connected?session=s1")!))
        m.send(.callbackSucceeded(source, at: t0))
        m.send(.firstLookArrived(story))
        m.send(.showStory)
        let ok7 = m.send(.decide(.approve))
        #expect(ok7)
        let ok8 = m.send(.decide(.notNow))
        #expect(!ok8)
        let ok9 = m.send(.skip)
        #expect(!ok9)  // can't leave mid-send
        m.send(.decisionFailed("offline"))
        #expect(m.decision == .failed(.approve, reason: "offline") && !m.isDone)
        let ok10 = m.send(.decide(.notNow))
        #expect(ok10)
        m.send(.decisionSucceeded)
        #expect(m.isDone)
    }

    @Test func eventsOutOfOrderAreRefused() {
        var m = OnboardingMachine()
        let ok11 = m.send(.picked(ing))
        #expect(!ok11)
        let ok12 = m.send(.authCancelled)
        #expect(!ok12)
        let ok13 = m.send(.decisionSucceeded)
        #expect(!ok13)
        #expect(m.step == .explainer)
        let ok14 = m.send(.skip)
        #expect(ok14 && m.isDone)
    }

    @Test func callbackURLParsing() {
        #expect(OnboardingMachine.callback(URL(string: "otis://connected?session=abc")!, expecting: nil) == .approved(sessionId: "abc"))
        #expect(OnboardingMachine.callback(URL(string: "otis://connected?session=abc")!, expecting: "abc") == .approved(sessionId: "abc"))
        #expect(OnboardingMachine.callback(URL(string: "otis://connected?session=abc&error=cancelled")!, expecting: "abc") == .cancelled)
        #expect(OnboardingMachine.callback(URL(string: "otis://connected?session=abc&error=boom")!, expecting: "abc") == .invalid)
        #expect(OnboardingMachine.callback(URL(string: "otis://connected")!, expecting: nil) == .invalid)
        #expect(OnboardingMachine.callback(URL(string: "https://evil.example/connected?session=abc")!, expecting: nil) == .invalid)
    }
}

@Suite struct LaunchGateTests {
    @Test func questionnairePrecedesBankOnboardingAndRunsOnce() {
        var g = LaunchGate.checking
        g.send(.launchDataLoaded(hasProfile: false, hasSources: false))
        #expect(g == .questionnaire)
        g.send(.questionnaireSaved(hasSources: false))
        #expect(g == .onboarding)
        g.send(.onboardingFinished)
        #expect(g == .ready)

        var h = LaunchGate.checking
        h.send(.launchDataLoaded(hasProfile: true, hasSources: true))
        #expect(h == .ready)
    }

    @Test func existingBankSkipsBankSetupAfterQuestionnaireAndResetStartsOver() {
        var existingBank = LaunchGate.checking
        existingBank.send(.launchDataLoaded(hasProfile: false, hasSources: true))
        #expect(existingBank == .questionnaire)
        existingBank.send(.questionnaireSaved(hasSources: true))
        #expect(existingBank == .ready)

        existingBank.send(.reset)
        #expect(existingBank == .questionnaire)
    }

    @Test func failureCanBeRetried() {
        var g = LaunchGate.checking
        g.send(.loadFailed("404"))
        #expect(g == .failed("404"))
        g.send(.retry)
        #expect(g == .checking)
        g.send(.loadFailed("404"))
        #expect(g == .failed("404"))
    }
}
