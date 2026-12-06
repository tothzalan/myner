import Foundation

/// Whether the app shows first-run questions, bank onboarding, or the tabs.
///
///     checking ──no profile──▶ questionnaire ──saved──▶ onboarding (if no source) / ready
///         │   └─profile + source──────────────────────────────▶ ready
///         └──failed──▶ failed ──retry──▶ checking
enum LaunchGate: Equatable, Sendable {
    case checking
    case questionnaire
    case onboarding
    case ready
    case failed(String)

    enum Event: Equatable, Sendable {
        case retry
        case launchDataLoaded(hasProfile: Bool, hasSources: Bool)
        case questionnaireSaved(hasSources: Bool)
        case loadFailed(String)
        case onboardingFinished
        case reset
    }

    mutating func send(_ event: Event) {
        switch (self, event) {
        case (.failed, .retry): self = .checking
        case (.checking, .launchDataLoaded(let hasProfile, let hasSources)),
            (.failed, .launchDataLoaded(let hasProfile, let hasSources)):
            self = !hasProfile ? .questionnaire : hasSources ? .ready : .onboarding
        case (.questionnaire, .questionnaireSaved(let hasSources)):
            self = hasSources ? .ready : .onboarding
        case (.checking, .loadFailed(let reason)): self = .failed(reason)
        case (.onboarding, .onboardingFinished): self = .ready
        case (_, .reset): self = .questionnaire
        default: break
        }
    }
}

/// First run: explainer → bank picker → the bank's own page → Connected (Otis reads) → first story
/// → the story's one decision → Home. Pure: the store performs each effect and reports back.
struct OnboardingMachine: Equatable, Sendable {
    enum Step: Equatable, Sendable {
        case explainer
        case picker
        /// POST sources/connect in flight.
        case connecting(Bank)
        /// The bank's page is open (ASWebAuthenticationSession).
        case authorizing(Bank, sessionId: String, authURL: URL)
        /// POST sources/callback in flight.
        case finishing(Bank, sessionId: String)
        /// Connected; Otis reads and writes the first look.
        case connected(Source, since: Date)
        /// The first-look story is on screen.
        case story(Story)
        case done
    }

    enum DecisionPhase: Equatable, Sendable {
        case idle
        case sending(Decision)
        case failed(Decision, reason: String)
    }

    enum Event: Equatable, Sendable {
        case begin
        case back
        case banksRequested
        case banksLoaded([Bank])
        case banksFailed(String)
        case picked(Bank)
        case connectStarted(sessionId: String, authURL: URL)
        case connectFailed(String)
        /// The web session returned to otis://…
        case authReturned(URL)
        case authCancelled
        case authFailed(String)
        case callbackSucceeded(Source, at: Date)
        case callbackFailed(String)
        case firstLookArrived(Story)
        /// The hidden demo panel connected the sample bank: the same Connected screen and live first look
        /// as a real bank, from the explainer or the picker.
        case sampleConnected(Source, at: Date)
        case proposalLoaded(Proposal?)
        case tick(Date)
        case showStory
        case decide(Decision)
        case decisionSucceeded
        case decisionFailed(String)
        case skip
    }

    /// After this long without a first look, the Connected screen offers to go on without it. A first look
    /// usually takes about 30 seconds.
    static let firstLookPatience: TimeInterval = 45

    private(set) var step: Step = .explainer
    private(set) var banks: LoadState<[Bank]> = .idle
    /// A gentle line on the picker after a cancel or an error.
    private(set) var note: String?
    private(set) var firstLook: Story?
    private(set) var proposal: Proposal?
    private(set) var decision: DecisionPhase = .idle
    /// The first look is taking longer than expected.
    private(set) var slow = false

    var isDone: Bool { step == .done }

    /// The bank whose page should open, if any: the view starts the web session for it.
    var pendingAuth: (sessionId: String, url: URL)? {
        if case .authorizing(_, let sid, let url) = step { return (sid, url) }
        return nil
    }

    /// Whether the store should load the bank list now (first time on the picker, or after a failure
    /// when the user asks again with `banksRequested`).
    var needsBanks: Bool { step == .picker && banks == .idle }

    /// Whether the store should poll for the first-look story.
    var waitingForFirstLook: Bool {
        if case .connected = step { return firstLook == nil }
        return false
    }

    /// The source connected in this run (Connected screen).
    var source: Source? {
        if case .connected(let s, _) = step { return s }
        return nil
    }

    /// Returns false when the event does not apply in this state (e.g. a second tap while sending).
    @discardableResult
    mutating func send(_ event: Event) -> Bool {
        switch (step, event) {
        case (.explainer, .begin):
            step = .picker
            note = nil
        case (.picker, .back):
            step = .explainer

        case (.picker, .banksRequested), (.connecting, .banksRequested):
            guard !banks.isLoading else { return false }
            banks.send(.start)
        case (_, .banksLoaded(let list)):
            guard banks.isLoading else { return false }
            banks.send(.succeeded(list))
        case (_, .banksFailed(let reason)):
            guard banks.isLoading else { return false }
            banks.send(.failed(reason))
        case (.picker, .picked(let bank)):
            note = nil
            step = .connecting(bank)
        case (.connecting(let bank), .connectStarted(let sid, let url)):
            step = .authorizing(bank, sessionId: sid, authURL: url)
        case (.connecting(let bank), .connectFailed):
            note = "I couldn't reach \(bank.name) just now. Try again in a moment?"
            step = .picker

        case (.authorizing(let bank, let sid, _), .authReturned(let url)):
            switch Self.callback(url, expecting: sid) {
            case .approved(let session):
                step = .finishing(bank, sessionId: session)
            case .cancelled:
                note = "No problem. Nothing was shared. Pick a bank whenever you're ready."
                step = .picker
            case .invalid:
                note = "\(bank.name) sent me back something I didn't understand. Let's try once more."
                step = .picker
            }
        case (.authorizing, .authCancelled):
            note = "No problem. Nothing was shared. Pick a bank whenever you're ready."
            step = .picker
        case (.authorizing(let bank, _, _), .authFailed):
            note = "I couldn't open \(bank.name)'s page. Try again?"
            step = .picker

        case (.finishing, .callbackSucceeded(let source, let at)):
            slow = false
            step = .connected(source, since: at)
        case (.finishing(let bank, _), .callbackFailed):
            note = "\(bank.name) said yes, but I couldn't finish connecting. Try again?"
            step = .picker

        case (.connected, .firstLookArrived(let story)), (.done, .firstLookArrived(let story)):
            firstLook = story
        case (.explainer, .sampleConnected(let source, let at)), (.picker, .sampleConnected(let source, let at)):
            slow = false
            note = nil
            step = .connected(source, since: at)
        case (_, .proposalLoaded(let p)):
            proposal = p
        case (.connected(_, let since), .tick(let now)):
            slow = firstLook == nil && now.timeIntervalSince(since) > Self.firstLookPatience
        case (.connected, .showStory):
            guard let story = firstLook else { return false }
            step = .story(story)

        case (.story, .decide(let d)):
            if case .sending = decision { return false }
            decision = .sending(d)
        case (.story, .decisionSucceeded):
            guard case .sending = decision else { return false }
            decision = .idle
            step = .done
        case (.story, .decisionFailed(let reason)):
            guard case .sending(let d) = decision else { return false }
            decision = .failed(d, reason: reason)

        case (.explainer, .skip), (.picker, .skip), (.connected, .skip), (.story, .skip):
            if case .sending = decision { return false }
            step = .done
        default:
            return false
        }
        return true
    }

    enum Callback: Equatable, Sendable {
        case approved(sessionId: String)
        case cancelled
        case invalid
    }

    /// Reads `otis://connected?session=<id>` (or `…&error=cancelled`).
    static func callback(_ url: URL, expecting sessionId: String?) -> Callback {
        guard url.scheme == "otis", let comps = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return .invalid }
        let items = comps.queryItems ?? []
        if let error = items.first(where: { $0.name == "error" })?.value, !error.isEmpty {
            return error == "cancelled" || error == "access_denied" ? .cancelled : .invalid
        }
        guard let session = items.first(where: { $0.name == "session" })?.value, !session.isEmpty else { return .invalid }
        if let sessionId, sessionId != session { return .invalid }
        return .approved(sessionId: session)
    }
}
