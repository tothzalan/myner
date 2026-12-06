import Foundation
import Observation
import WidgetKit

/// App state. All UI state lives in the explicit machines in `State/`; this store only runs the
/// effects (HTTP calls, the bank's web page, local notifications, the poll loop, widget reloads)
/// and feeds their results back as events.
@MainActor
@Observable
final class AppStore {
    // Connection settings are developer configuration, not UI: they come from the Xcode scheme's
    // environment variables (MYNER_SERVER, MYNER_USER), with local defaults.
    let serverURL: String
    let userId: String

    private(set) var connection: Connection = .connecting
    private(set) var activity = ActivityMachine()
    private(set) var chat = ChatMachine()
    private(set) var action: ActionState = .idle
    private(set) var feedbackStates: [String: FeedbackState] = [:]
    private(set) var inbox: [InboxItem] = []
    private(set) var recentActivity: [WakeActivity] = []

    private(set) var gate: LaunchGate = .checking
    private(set) var onboarding = OnboardingMachine()
    private(set) var isAddingSource = false
    private(set) var glance: LoadState<Glance> = .idle
    private(set) var insights: LoadState<MoneyInsights> = .idle
    private(set) var proposals: LoadState<[Proposal]> = .idle
    private(set) var decisions = DecisionBook()
    private(set) var settings = SettingsMachine()
    /// The user's latest pause choice wins over what the last glance said.
    var isPaused: Bool { settings.shown?.paused ?? glance.value?.paused ?? false }
    private(set) var sources: LoadState<[Source]> = .idle
    private(set) var questionnaireSaving = false
    private(set) var questionnaireError: String?
    /// The demo panel's sample bank is connecting, or why it failed.
    private(set) var seedingSample = false
    private(set) var sampleError: String?
    /// What the platform has counted so far, for the Connected screen (nil until the first poll answers).
    private(set) var firstLookFacts: FirstLookFacts?
    /// Polls for the first look that failed in a row: two or more and the Connected screen says so.
    private(set) var firstLookPollFailures = 0
    /// The hidden demo tools (Control-Option-D on a hardware keyboard). Not reachable from any button.
    var demoPanelOpen = false

    /// The user chose "Not now, continue without a bank": launch opens Home (with a connect card), not
    /// the bank screen again.
    private static let bankSkippedKey = "otis.bankSkipped"
    private var bankSkipped: Bool {
        get { UserDefaults.standard.bool(forKey: Self.bankSkippedKey) }
        set { UserDefaults.standard.set(newValue, forKey: Self.bankSkippedKey) }
    }

    /// Loaded, and no bank connected: Home shows the connect card instead of empty sections.
    var hasNoBank: Bool { sources.value?.isEmpty == true }
    private(set) var onboardingProfile: OnboardingProfile?
    private(set) var reconnectingSources: Set<String> = []
    private(set) var sourceReconnectErrors: [String: String] = [:]
    private(set) var recap: Story?
    /// Reminders Otis set; each is also a pending local notification on this phone.
    private(set) var reminders: LoadState<[Reminder]> = .idle
    private var remindersSyncedFor: String?

    private var tracker = InboxTracker()
    private var pollTask: Task<Void, Never>?
    private var firstLookTask: Task<Void, Never>?
    private var started = false
    private let webAuth = WebAuth()
    let notifier = Notifier()

    init() {
        let env = ProcessInfo.processInfo.environment
        serverURL = env["MYNER_SERVER"] ?? SharedConfig.defaultServer
        userId = env["MYNER_USER"] ?? SharedConfig.defaultUser
    }

    var api: APIClient {
        APIClient(baseURL: URL(string: serverURL) ?? URL(string: SharedConfig.defaultServer)!, userId: userId)
    }

    var displayName: String {
        if let name = onboardingProfile?.name?.trimmingCharacters(in: .whitespacesAndNewlines), !name.isEmpty {
            return name
        }
        return userId.prefix(1).uppercased() + userId.dropFirst()
    }

    /// What Home shows under "Needs you": at most three, minus the ones being answered.
    var needsYou: [Proposal] { ProposalList.visible(proposals.value ?? [], hiding: decisions.hidden) }

    /// Cards waiting behind the three on Home, for the weekly recap.
    var queuedCount: Int { (proposals.value ?? []).filter { $0.status == .queued }.count }

    /// Cards the user has opened: the rest wear a "New" pill, and the Home tab counts them.
    private static let openedKey = "otis.openedProposals"
    private(set) var openedProposals: Set<String> = Set(UserDefaults.standard.stringArray(forKey: AppStore.openedKey) ?? [])
    var unseenCount: Int { needsYou.filter { !openedProposals.contains($0.id) }.count }
    func markOpened(_ id: String) {
        guard openedProposals.insert(id).inserted else { return }
        UserDefaults.standard.set(Array(openedProposals), forKey: Self.openedKey)
    }

    /// A tapped notification about a card: Home opens that card.
    var proposalToOpen: String?

    /// The newest run that has ended: screens that show Otis's work reload when it changes.
    var lastFinishedRun: String {
        recentActivity.first { !$0.phase.isActive }?.wakeId ?? userId
    }

    func feedbackState(_ itemId: String) -> FeedbackState { feedbackStates[itemId] ?? .idle }

    /// The live run for the chat message Otis is answering, once the backend has started it.
    func awaitingRun(for out: ChatMachine.Outgoing) -> WakeActivity? {
        guard case .awaitingReply(let mid, _) = out.phase else { return nil }
        return recentActivity.first { $0.messageId == mid }
    }

    // MARK: Launch and polling

    func start() {
        if !started {
            started = true
            SharedConfig.write(server: serverURL, user: userId)
            notifier.onFeedback = { [weak self] itemId, action in
                Task { await self?.feedback(itemId, action) }
            }
            notifier.onDecision = { [weak self] proposalId, itemId, decision in
                Task { await self?.decideFromNotification(proposalId, itemId: itemId, decision) }
            }
            notifier.onOpenProposal = { [weak self] proposalId, itemId in
                self?.proposalToOpen = proposalId
                Task { await self?.feedback(itemId, .opened) }
            }
            // No notification prompt at launch: it is asked when the user keeps their first watcher
            // (see askForNotificationsIfNeeded), the moment a notification starts to mean something.
            Task { await checkSources() }
            Task { await loadSettings() }
        }
        // On launch and every return to the foreground: catch up on reminders set or cancelled meanwhile.
        Task { await syncReminders() }
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.refresh()
                try? await Task.sleep(for: PollPolicy.interval(connection: self.connection, activity: self.activity, chat: self.chat))
            }
        }
    }

    func stop() {
        pollTask?.cancel()
        pollTask = nil
    }

    /// First-run questions, bank onboarding, or the tabs depend on saved profile and source state.
    func checkSources() async {
        if case .failed = gate { gate.send(.retry) }
        sources.send(.start)
        do {
            async let sourceRequest = api.sources()
            async let profileRequest = api.onboardingProfile()
            let (list, profile) = try await (sourceRequest, profileRequest)
            sources.send(.succeeded(list))
            onboardingProfile = profile
            let hasProfile = profile?.name?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false
            gate.send(.launchDataLoaded(hasProfile: hasProfile, hasSources: !list.isEmpty || bankSkipped))
        } catch {
            sources.send(.failed(error.localizedDescription))
            gate.send(.loadFailed(error.localizedDescription))
        }
    }

    func submitQuestionnaire(_ profile: OnboardingProfileRequest) async {
        guard !questionnaireSaving else { return }
        questionnaireSaving = true
        questionnaireError = nil
        defer { questionnaireSaving = false }
        do {
            onboardingProfile = try await api.saveOnboardingProfile(profile)
            gate.send(.questionnaireSaved(hasSources: !(sources.value ?? []).isEmpty))
        } catch {
            questionnaireError = error.localizedDescription
        }
    }

    /// The demo fallback if the live bank connect fails (hidden demo panel): connect the sample bank the
    /// way a real one connects, so Otis does the same live first look on the same Connected screen. MOCK
    /// data, labelled in the backend; the presenter says so.
    func lookAround() async {
        guard !seedingSample else { return }
        seedingSample = true
        sampleError = nil
        defer { seedingSample = false }
        let source: Source
        do {
            source = try await api.connectSample()
        } catch {
            sampleError = "I couldn't load the sample data. \(error.localizedDescription)"
            return
        }
        // From Home with no bank, the reveal opens over the tabs, like adding a bank does.
        if gate == .ready && !isAddingSource { addSource() }
        guard onboarding.send(.sampleConnected(source, at: .now)) else { return }
        bankSkipped = false
        sources.send(.start)
        sources.send(.succeeded([source]))
        activity.send(.requested(label: "Getting to know your bank", at: .now))
        watchForFirstLook()
    }

    /// Present bank onboarding over the current tab so cancelling returns to the same place.
    func addSource() {
        firstLookTask?.cancel()
        onboarding = OnboardingMachine()
        onboarding.send(.begin)
        isAddingSource = true
    }

    func cancelAddingSource() {
        guard isAddingSource else { return }
        firstLookTask?.cancel()
        onboarding = OnboardingMachine()
        isAddingSource = false
    }

    func refresh() async {
        // The cheap read models first, so notifications can find their proposal's label.
        async let g: Void = loadGlance()
        async let i: Void = loadInsights()
        async let p: Void = loadProposals()
        _ = await (g, i, p)
        do {
            async let items = api.inbox()
            async let acts = api.activity(limit: 10)
            let (inboxItems, activities) = try await (items, acts)
            connection.send(.pollSucceeded)

            inbox = inboxItems.sorted { $0.id > $1.id }
            let showAmounts = settings.effective.lockScreenAmounts
            for item in tracker.ingest(inboxItems) {
                let proposal = item.proposalId.flatMap { pid in proposals.value?.first { $0.id == pid } }
                await notifier.show(item, proposal: proposal, showAmounts: showAmounts)
            }

            let now = Date.now
            recentActivity = activities
            activity.send(.polled(activities, at: now))
            activity.send(.tick(now))
            // Activity first, so the run that wrote a reply is recorded before the reply lands.
            chat.send(.activityPolled(activities, at: now))
            chat.send(.repliesArrived(Set(inboxItems.compactMap(\.inReplyTo))))
            chat.send(.tick(now))
            onboarding.send(.tick(now))
            if chat.needsHistory { await loadChat() }
            // A run that just ended may have set a reminder (the chat reply arrives with it).
            if remindersSyncedFor != lastFinishedRun { await syncReminders() }
        } catch {
            connection.send(.pollFailed(error.localizedDescription))
        }
    }

    func loadGlance() async {
        let before = glance.value
        glance.send(.start)
        do {
            let g = try await api.glance()
            glance.send(.succeeded(g))
            if g != before { WidgetCenter.shared.reloadAllTimelines() }
        } catch {
            glance.send(.failed(error.localizedDescription))
        }
    }

    func loadInsights() async {
        insights.send(.start)
        do {
            insights.send(.succeeded(try await api.insights(period: .cycle)))
        } catch {
            insights.send(.failed(error.localizedDescription))
        }
    }

    func loadProposals() async {
        proposals.send(.start)
        do {
            let list = try await api.proposals()
            proposals.send(.succeeded(list))
            decisions.send(.polled(open: Set(list.map(\.id))))
        } catch {
            proposals.send(.failed(error.localizedDescription))
        }
    }

    func loadSources() async {
        sources.send(.start)
        do { sources.send(.succeeded(try await api.sources())) } catch { sources.send(.failed(error.localizedDescription)) }
    }

    func reconnectSource(_ source: Source) async {
        guard reconnectingSources.insert(source.id).inserted else { return }
        sourceReconnectErrors.removeValue(forKey: source.id)
        defer { reconnectingSources.remove(source.id) }

        do {
            let start = try await api.connectSource(bank: source.bank)
            guard let url = URL(string: start.authUrl) else { throw SourceReconnectError.badConsentLink }
            let callback: URL
            if let redirect = start.redirectCatch {
                callback = try await BankWebView(redirect: redirect).start(url)
            } else {
                callback = try await webAuth.start(url)
            }

            let sessionId: String
            switch OnboardingMachine.callback(callback, expecting: start.sessionId) {
            case .approved(let id): sessionId = id
            case .cancelled: return
            case .invalid: throw SourceReconnectError.invalidCallback
            }

            let renewed = try await api.completeSource(sessionId: sessionId)
            guard renewed.id == source.id else { throw SourceReconnectError.unexpectedSource }
            var list = sources.value ?? []
            if let index = list.firstIndex(where: { $0.id == renewed.id }) {
                list[index] = renewed
            } else {
                list.append(renewed)
            }
            sources.send(.start)
            sources.send(.succeeded(list))
        } catch WebAuth.Failure.cancelled {
            return
        } catch {
            sourceReconnectErrors[source.id] = error.localizedDescription
        }
    }

    /// The weekly recap banner on Home: only while it is unseen.
    func loadRecap() async {
        recap = try? await api.latestStory(.recap)
    }

    private enum SourceReconnectError: LocalizedError {
        case badConsentLink
        case invalidCallback
        case unexpectedSource

        var errorDescription: String? {
            switch self {
            case .badConsentLink: "The bank returned an invalid consent link."
            case .invalidCallback: "The bank returned an unexpected response. Please try again."
            case .unexpectedSource: "The bank returned a different account connection. Please try again."
            }
        }
    }

    func markSeen(_ story: Story) async {
        if recap?.id == story.id { recap?.seen = true }
        try? await api.markStorySeen(story.id)
    }

    // MARK: Proposals

    func decide(_ proposal: Proposal, _ decision: Decision) async {
        guard decisions.send(.tapped(proposal, decision)) else { return }
        do {
            let updated = try await api.decide(proposal.id, decision)
            decisions.send(.succeeded(updated, decision))
            await askForNotificationsIfNeeded(after: decision, on: proposal.kind)
        } catch where APIClient.status(of: error) == 409 {
            decisions.send(.alreadyAnswered(proposal))
        } catch {
            decisions.send(.failed(proposal, decision, reason: error.localizedDescription))
            return
        }
        WidgetCenter.shared.reloadAllTimelines()
        async let g: Void = loadGlance()
        async let p: Void = loadProposals()
        _ = await (g, p)
    }

    func dismissToast() { decisions.send(.dismissToast) }

    /// The server can't be reached: Home shows one card for it instead of one per section.
    var isOffline: Bool { if case .offline = connection { true } else { false } }

    /// The proposal behind a story or a notification: open ones are at hand, others are looked up.
    func proposal(_ id: String) async -> Proposal? {
        if let p = proposals.value?.first(where: { $0.id == id }) { return p }
        return try? await api.proposals(openOnly: false).first { $0.id == id }
    }

    private func decideFromNotification(_ proposalId: String, itemId: String, _ decision: Decision) async {
        let p = await proposal(proposalId)
        if let p {
            await decide(p, decision)
        } else {
            _ = try? await api.decide(proposalId, decision)
            WidgetCenter.shared.reloadAllTimelines()
        }
        // The nudge itself is handled too, so it leaves the inbox's "new" list.
        let feedback: Feedback = decision == .approve ? .opened : decision == .notNow ? .dismissed : .muted
        await self.feedback(itemId, feedback)
    }

    // MARK: Settings

    func loadSettings() async {
        settings.send(.start)
        do {
            var loaded = try await api.settings()
            // Reminder times are the user's wall-clock times: tell the backend where the phone is.
            let zone = TimeZone.current.identifier
            if loaded.timezone != zone, let saved = try? await api.patchSettings(SettingsPatch(timezone: zone)) {
                loaded = saved
            }
            settings.send(.loaded(loaded))
        } catch {
            settings.send(.loadFailed(error.localizedDescription))
        }
    }

    // MARK: Reminders

    /// Mirrors the server's reminders into pending local notifications, so they fire even offline.
    /// Asks for notification permission the first time there is a reminder to deliver.
    func syncReminders() async {
        let marker = lastFinishedRun
        reminders.send(.start)
        do {
            let list = try await api.reminders()
            reminders.send(.succeeded(list))
            remindersSyncedFor = marker
            if ReminderSync.plan(server: list, pending: [], now: .now).add.isEmpty == false {
                await notifier.requestPermission()
            }
            await notifier.syncReminders(list, showAmounts: settings.effective.lockScreenAmounts)
        } catch {
            reminders.send(.failed(error.localizedDescription))
        }
    }

    func cancelReminder(_ r: Reminder) async throws {
        try await api.cancelReminder(r.id)
        notifier.removeReminder(r.id)
        let rest = (reminders.value ?? []).filter { $0.id != r.id }
        reminders.send(.start)
        reminders.send(.succeeded(rest))
    }

    func change(_ change: SettingsMachine.Change) async {
        guard settings.send(.edit(change)) else { return }
        let revision = settings.revision
        do {
            let saved = try await api.patchSettings(change.patch)
            settings.send(.saved(saved, revision: revision))
            if case .paused = change {
                WidgetCenter.shared.reloadAllTimelines()
                await loadGlance()
            }
        } catch {
            settings.send(.saveFailed(error.localizedDescription, revision: revision))
        }
    }

    func dismissSettingsError() { settings.send(.dismissError) }

    // MARK: Onboarding

    func beginOnboarding() async {
        onboarding.send(.begin)
        await loadBanksIfNeeded()
    }

    func onboardingBack() { onboarding.send(.back) }

    func loadBanksIfNeeded(force: Bool = false) async {
        guard force || onboarding.needsBanks else { return }
        guard onboarding.send(.banksRequested) else { return }
        do { onboarding.send(.banksLoaded(try await api.banks())) } catch { onboarding.send(.banksFailed(error.localizedDescription)) }
    }

    func connect(_ bank: Bank) async {
        guard onboarding.send(.picked(bank)) else { return }
        let redirect: BankRedirect?
        do {
            let start = try await api.connectSource(bank: bank.id)
            guard let url = URL(string: start.authUrl) else {
                onboarding.send(.connectFailed("bad consent link"))
                return
            }
            redirect = start.redirectCatch
            onboarding.send(.connectStarted(sessionId: start.sessionId, authURL: url))
        } catch {
            onboarding.send(.connectFailed(error.localizedDescription))
            return
        }
        guard let auth = onboarding.pendingAuth else { return }
        do {
            // A real bank (Enable Banking) ends on a redirect only an in-app web view can catch;
            // the local mock bank ends on otis:// and uses the system browser sheet.
            let callback = if let redirect {
                try await BankWebView(redirect: redirect).start(auth.url)
            } else {
                try await webAuth.start(auth.url)
            }
            onboarding.send(.authReturned(callback))
        } catch WebAuth.Failure.cancelled {
            onboarding.send(.authCancelled)
        } catch {
            onboarding.send(.authFailed(error.localizedDescription))
        }
        guard case .finishing(_, let sessionId) = onboarding.step else { return }
        do {
            let source = try await api.completeSource(sessionId: sessionId)
            onboarding.send(.callbackSucceeded(source, at: .now))
            sources.send(.start)
            sources.send(.succeeded([source]))
            // Otis wakes for the first look; show his steps at once.
            activity.send(.requested(label: "Getting to know your bank", at: .now))
            watchForFirstLook()
        } catch {
            onboarding.send(.callbackFailed(error.localizedDescription))
        }
    }

    /// Polls while the Connected screen waits: the platform's counts (until they are in) and the story.
    /// Failures are counted, so a lost connection shows instead of a silent spinner.
    private func watchForFirstLook() {
        firstLookTask?.cancel()
        firstLookFacts = nil
        firstLookPollFailures = 0
        firstLookTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, self.onboarding.waitingForFirstLook else { return }
                do {
                    if self.firstLookFacts?.ready != true {
                        self.firstLookFacts = try await self.api.firstLookFacts()
                    }
                    if let story = try await self.api.latestStory(.firstLook) {
                        self.firstLookPollFailures = 0
                        self.onboarding.send(.firstLookArrived(story))
                        if let pid = story.proposalId { self.onboarding.send(.proposalLoaded(await self.proposal(pid))) }
                        return
                    }
                    self.firstLookPollFailures = 0
                } catch {
                    self.firstLookPollFailures += 1
                }
                try? await Task.sleep(for: .seconds(1.5))
            }
        }
    }

    func showFirstLook() { onboarding.send(.showStory) }

    /// The story's one decision ("Yes, watch them" / "Not now"), then Home.
    /// Just-in-time permission: ask once the user keeps a watcher, never at launch. iOS shows the
    /// prompt only the first time; later calls are no-ops.
    func askForNotificationsIfNeeded(after decision: Decision, on kind: Proposal.Kind) async {
        guard NotificationAsk.shouldAsk(after: decision, on: kind) else { return }
        await notifier.requestPermission()
    }

    func decideFirstLook(_ decision: Decision) async {
        guard let proposal = onboarding.proposal else {
            finishOnboarding(skipped: false)
            return
        }
        guard onboarding.send(.decide(decision)) else { return }
        do {
            _ = try await api.decide(proposal.id, decision)
            onboarding.send(.decisionSucceeded)
            await askForNotificationsIfNeeded(after: decision, on: proposal.kind)
        } catch where APIClient.status(of: error) == 409 {
            onboarding.send(.decisionSucceeded)
        } catch {
            onboarding.send(.decisionFailed(error.localizedDescription))
            return
        }
        if let story = onboarding.firstLook { try? await api.markStorySeen(story.id) }
        finishOnboarding(skipped: false)
    }

    func finishOnboarding(skipped: Bool) {
        // "Not now, continue without a bank": remember it, so the next launch opens Home, not this screen.
        if skipped && !isAddingSource && (sources.value ?? []).isEmpty { bankSkipped = true }
        if !onboarding.isDone { onboarding.send(.skip) }
        firstLookTask?.cancel()
        if isAddingSource {
            isAddingSource = false
        } else {
            gate.send(.onboardingFinished)
        }
        Task {
            await refresh()
            await loadSources()
        }
    }

    // MARK: Actions

    func feedback(_ itemId: String, _ action: Feedback) async {
        var state = feedbackState(itemId)
        guard state.send(.tapped(action)) else { return }
        feedbackStates[itemId] = state
        do {
            let updated = try await api.feedback(itemId, action)
            if let i = inbox.firstIndex(where: { $0.id == itemId }) { inbox[i] = updated }
            feedbackStates[itemId]?.send(.succeeded)
        } catch {
            feedbackStates[itemId]?.send(.failed(error.localizedDescription))
        }
    }

    func loadChat() async {
        do {
            let turns = try await api.chats()
            chat.send(.historyLoaded(turns.compactMap { t in
                guard t.role == "user" || t.role == "assistant", !t.content.isEmpty else { return nil }
                return ChatLine(id: "db-\(t.id)", fromUser: t.role == "user", text: t.content)
            }))
        } catch {
            connection.send(.pollFailed(error.localizedDescription))
        }
    }

    func send(_ message: String) async {
        let id = "local-\(UUID().uuidString)"
        chat.send(.submitted(id: id, text: message))
        await deliver(id)
    }

    func retry(_ id: String) async {
        chat.send(.retry(id: id))
        await deliver(id)
    }

    func discard(_ id: String) { chat.send(.discard(id: id)) }

    private func deliver(_ id: String) async {
        guard let out = chat.outgoing.first(where: { $0.id == id }), out.phase == .sending else { return }
        do {
            let accepted = try await api.chat(out.text)
            chat.send(.accepted(id: id, messageId: accepted.messageId ?? accepted.wakeId, at: .now))
        } catch {
            chat.send(.sendFailed(id: id, reason: error.localizedDescription))
        }
    }

    /// Runs a dev trigger that wakes Otis, then refreshes.
    func run(_ label: String, wakes: Bool = true, _ call: @escaping @Sendable (APIClient) async throws -> Void) async {
        guard action.send(.start(label)) else { return }
        if wakes { activity.send(.requested(label: label, at: .now)) }
        do {
            try await call(api)
            action.send(.succeeded)
            await refresh()
        } catch {
            action.send(.failed(error.localizedDescription))
            if wakes { activity.send(.requestFailed) }
        }
    }

    func dismissActionError() { action.send(.dismiss) }

    /// Dev: forget everything about the user on the backend and here, then show onboarding.
    func startOver() async {
        guard action.send(.start("Start over")) else { return }
        do {
            try await api.devReset()
            action.send(.succeeded)
        } catch {
            action.send(.failed(error.localizedDescription))
            return
        }
        firstLookTask?.cancel()
        onboarding = OnboardingMachine()
        bankSkipped = false
        decisions = DecisionBook()
        tracker = InboxTracker()
        chat = ChatMachine()
        feedbackStates = [:]
        inbox = []
        recap = nil
        glance = .idle
        insights = .idle
        proposals = .idle
        sources = .idle
        onboardingProfile = nil
        gate.send(.reset)
        WidgetCenter.shared.reloadAllTimelines()
        // The reset forgot the timezone and the reminders: send the zone again, drop pending reminders.
        await loadSettings()
        await syncReminders()
        await refresh()
    }
}
