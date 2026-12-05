import SwiftUI

/// First run, driven by `OnboardingMachine`: explainer → bank picker → the bank's page →
/// Connected → first story → Home.
struct OnboardingView: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        let m = store.onboarding
        Group {
            switch m.step {
            case .explainer:
                ExplainerScreen()
            case .picker, .connecting, .authorizing:
                NavigationStack { BankPickerScreen() }
            case .finishing(let bank, _):
                FinishingScreen(bank: bank)
            case .connected(let source, _):
                ConnectedScreen(source: source)
            case .story(let story):
                StoryPager(
                    story: story,
                    proposal: m.proposal,
                    sending: { if case .sending(let d) = m.decision { d } else { nil } }(),
                    error: { if case .failed(_, let r) = m.decision { r } else { nil } }(),
                    onDecide: { d in Task { await store.decideFirstLook(d) } },
                    onClose: { store.finishOnboarding(skipped: true) }
                )
            case .done:
                ProgressView()
            }
        }
        .animation(.snappy, value: m.step)
    }
}

/// "I can look, never touch." One screen, benefit first, read-only said as what Otis cannot do.
private struct ExplainerScreen: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                OtisView(mood: .calm, size: 96)
                    .padding(.top, 32)
                Text("I can look,\nnever touch.")
                    .font(Theme.otis(36))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                Text("Add your bank and in about a minute I'll show you your subscriptions, your fees and your payday.")
                    .font(Theme.otis(18, weight: .medium))
                    .foregroundStyle(Theme.ink)
                VStack(alignment: .leading, spacing: 16) {
                    promise("lock.shield.fill", "Read-only", "I can't move money or pay anyone. Nobody can through me.")
                    promise("checkmark.seal.fill", "Your password stays with your bank", "You sign in there. I never see it.")
                }
                .padding(16)
                .cardBackground()
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 12) {
                if let error = store.sampleError {
                    Text(error).font(.footnote).foregroundStyle(Theme.warn).multilineTextAlignment(.center)
                }
                Button("Add my bank") { Task { await store.beginOnboarding() } }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(store.seedingSample)
                Button { Task { await store.lookAround() } } label: {
                    HStack(spacing: 8) {
                        if store.seedingSample { ProgressView() }
                        Text(store.seedingSample ? "Setting up sample data…" : "Look around with sample data first")
                    }
                }
                .font(.subheadline.weight(.semibold))
                .frame(minHeight: 44)
                .disabled(store.seedingSample)
                Text("Read-only: I can never move money. Disconnect any time. Bank access runs through Enable Banking, a licensed provider.")
                    .font(.caption)
                    .foregroundStyle(Theme.mute)
                    .multilineTextAlignment(.center)
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 8)
            .background(Theme.ground)
        }
        .groundBackground()
    }

    private func promise(_ icon: String, _ title: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).font(.title3).foregroundStyle(Theme.primary).frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(text).font(.subheadline).foregroundStyle(Theme.mute)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// Native bank picker: popular banks as coloured tiles, then every bank, with search.
private struct BankPickerScreen: View {
    @Environment(AppStore.self) private var store
    @State private var query = ""
    @State private var selected: Bank?

    private var banks: [Bank] { store.onboarding.banks.value ?? [] }
    private var filtered: [Bank] {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { return banks }
        return banks.filter { $0.name.localizedCaseInsensitiveContains(q) || $0.short.localizedCaseInsensitiveContains(q) }
    }
    private var busyBank: Bank? {
        switch store.onboarding.step {
        case .connecting(let b), .authorizing(let b, _, _), .finishing(let b, _): b
        default: nil
        }
    }

    var body: some View {
        List {
            if let note = store.onboarding.note {
                Section {
                    OtisSays(mood: .calm, avatar: 44, text: note)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets())
                }
            }
            content
        }
        .scrollContentBackground(.hidden)
        .groundBackground()
        .navigationTitle("Choose your bank")
        .searchable(text: $query, prompt: banks.isEmpty ? "Search banks" : "Search \(banks.count) banks")
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button(store.isAddingSource ? "Cancel" : "Back") {
                    if store.isAddingSource {
                        store.cancelAddingSource()
                    } else {
                        store.onboardingBack()
                    }
                }
                .disabled(busyBank != nil)
            }
        }
        .safeAreaInset(edge: .bottom) {
            if let bank = selected ?? busyBank {
                Button {
                    Task { await store.connect(bank) }
                } label: {
                    HStack(spacing: 8) {
                        if busyBank != nil { ProgressView().tint(.white) }
                        Text(busyBank != nil ? "Opening \(bank.name)…" : "Continue with \(bank.name)")
                    }
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(busyBank != nil)
                .padding(.horizontal, 20)
                .padding(.vertical, 8)
                .background(.bar)
            }
        }
        .task { await store.loadBanksIfNeeded() }
    }

    @ViewBuilder private var content: some View {
        switch store.onboarding.banks {
        case .idle, .loading(previous: nil):
            HStack { Spacer(); ProgressView("Finding banks"); Spacer() }.listRowBackground(Color.clear)
        case .failed(let error, previous: nil):
            RetryNote(text: "I couldn't load the bank list.", detail: error) {
                await store.loadBanksIfNeeded(force: true)
            }
            .listRowBackground(Color.clear)
        default:
            if filtered.isEmpty {
                Text(query.isEmpty ? "No banks here yet." : "No bank called \"\(query)\". Check the spelling?")
                    .foregroundStyle(Theme.mute)
            }
            let popular = filtered.filter(\.popular)
            if !popular.isEmpty && query.isEmpty {
                Section("Most used here") {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 3), spacing: 10) {
                        ForEach(popular) { bank in tile(bank) }
                    }
                    .padding(.vertical, 6)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets())
                }
            }
            let rest = query.isEmpty ? filtered.filter { !$0.popular } : filtered
            if !rest.isEmpty {
                Section(query.isEmpty ? "All banks" : "Results") {
                    ForEach(rest) { bank in row(bank) }
                }
            }
        }
    }

    private func tile(_ bank: Bank) -> some View {
        Button {
            selected = bank
        } label: {
            VStack(spacing: 8) {
                BankIcon(name: bank.name, short: bank.short, color: color(bank), size: 48)
                Text(bank.name).font(.caption.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1).minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, minHeight: 92)
            .background(
                RoundedRectangle(cornerRadius: 16)
                    .fill(Theme.card)
                    .strokeBorder(selected?.id == bank.id ? Theme.primary : .clear, lineWidth: 2)
            )
        }
        .buttonStyle(.plain)
        .disabled(busyBank != nil)
        .accessibilityLabel(bank.name)
        .accessibilityAddTraits(selected?.id == bank.id ? .isSelected : [])
    }

    private func row(_ bank: Bank) -> some View {
        Button {
            selected = bank
        } label: {
            HStack(spacing: 12) {
                BankIcon(name: bank.name, short: bank.short, color: color(bank), size: 32)
                Text(bank.name).foregroundStyle(Theme.ink)
                Spacer()
                if selected?.id == bank.id { Image(systemName: "checkmark").foregroundStyle(Theme.primary) }
            }
        }
        .disabled(busyBank != nil)
        .accessibilityAddTraits(selected?.id == bank.id ? .isSelected : [])
    }

    private func color(_ bank: Bank) -> Color { bank.hex.map { Color(hex: $0) } ?? Theme.primary }
}

/// Back from the bank's page: the bank said yes and the app is fetching the account list. Its own
/// screen, so the picker's "Opening …" button doesn't linger after the bank has closed.
private struct FinishingScreen: View {
    let bank: Bank

    var body: some View {
        VStack(spacing: 20) {
            Spacer()
            HStack(spacing: 14) {
                BankIcon(name: bank.name, short: bank.short, color: bank.hex.map { Color(hex: $0) } ?? Theme.primary, size: 56)
                Image(systemName: "checkmark.circle.fill").font(.title2).foregroundStyle(Theme.primary)
                OtisView(mood: .glad, size: 56)
            }
            Text("\(bank.name) said yes")
                .font(Theme.otis(28))
                .foregroundStyle(Theme.ink)
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: 8) {
                ProgressView()
                Text("Finding your accounts…").font(.body).foregroundStyle(Theme.mute)
            }
            Spacer()
            Spacer()
        }
        .frame(maxWidth: .infinity)
        .padding(24)
        .groundBackground()
    }
}

/// "Connected. I'm only looking." The bank, an overall progress bar with the stages Otis goes through,
/// and the button to the first look, greyed out until it is written.
private struct ConnectedScreen: View {
    @Environment(AppStore.self) private var store
    let source: Source

    private var ready: Bool { store.onboarding.firstLook != nil }

    /// The first-look wake ended in an error before writing the story.
    private var snag: Bool {
        if !ready, case .finished(let a, _) = store.activity.state { return a.phase == .failed }
        return false
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                OtisView(mood: ready ? .glad : .thinking, size: 80)
                    .padding(.top, 24)
                Text(ready ? "Done.\nHere's your first look." : "Connected.\nI'm only looking.")
                    .font(Theme.otis(32))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                HStack(spacing: 12) {
                    BankIcon(name: source.name, size: 40)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(source.name).font(.body.weight(.semibold))
                        Text(source.accountsSummary).font(.caption).foregroundStyle(Theme.mute)
                    }
                    Spacer()
                    Pill(text: "Active", tone: .good)
                }
                .padding(14)
                .accessibilityElement(children: .combine)
                .cardBackground(radius: Theme.Radius.inner)

                TimelineView(.periodic(from: .now, by: 1)) { context in
                    FirstLookProgressCard(progress: progress(at: context.date), status: liveStatus)
                }
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                if snag {
                    Text("I hit a snag reading your bank. I'll try again in the background.")
                        .font(.footnote).foregroundStyle(Theme.warn).multilineTextAlignment(.center)
                } else if store.onboarding.slow && !ready {
                    Text("This is taking longer than usual. I'll keep going in the background.")
                        .font(.footnote).foregroundStyle(Theme.mute).multilineTextAlignment(.center)
                }
                Button(ready ? "Show me what you found" : "Your first look is on its way") { store.showFirstLook() }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(!ready)
                    .opacity(ready ? 1 : 0.45)
                    .accessibilityHint(ready ? "" : "Available once Otis has finished reading")
                if (store.onboarding.slow || snag) && !ready {
                    Button("Go to Home") { store.finishOnboarding(skipped: true) }.buttonStyle(PrimaryButtonStyle(filled: false))
                }
            }
            .padding(.horizontal, 24)
            .padding(.top, 8)
            .padding(.bottom, 8)
            .background(Theme.ground)
            .animation(.snappy, value: ready)
        }
        .groundBackground()
        .sensoryFeedback(.success, trigger: ready) { _, now in now }
    }

    private func progress(at now: Date) -> FirstLookProgress {
        let steps: [WakeActivity.Step] = switch store.activity.state {
        case .working(let a), .finished(let a, _): a.steps
        case .queued, .idle: []
        }
        let since: Date = if case .connected(_, let since) = store.onboarding.step { since } else { now }
        return FirstLookProgress(steps: steps, since: since, now: now, ready: ready)
    }

    /// What Otis is doing this second, from the activity feed ("Crunching the numbers…").
    private var liveStatus: String? {
        if ready { return nil }
        if case .working(let a) = store.activity.state { return ActivityCopy.status(a) }
        return nil
    }
}

/// The overall progress: one bar, the stage list with ticks, and a time estimate.
private struct FirstLookProgressCard: View {
    let progress: FirstLookProgress
    let status: String?

    var body: some View {
        Card(fill: Theme.card) {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline) {
                    Text(progress.ready ? "All done" : progress.stage.label)
                        .font(Theme.otis(17))
                        .foregroundStyle(Theme.ink)
                        .contentTransition(.opacity)
                    Spacer(minLength: 8)
                    if let remaining = progress.remaining {
                        Text(remaining).font(.caption).foregroundStyle(Theme.mute).monospacedDigit()
                    }
                }
                ProgressView(value: progress.fraction)
                    .tint(Theme.primary)
                    .animation(.easeInOut(duration: 0.8), value: progress.fraction)
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(FirstLookProgress.Stage.allCases, id: \.self) { stage in
                        row(stage)
                    }
                }
                if let status {
                    Text(status).font(.footnote).foregroundStyle(Theme.mute).lineLimit(1)
                        .contentTransition(.opacity)
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(progress.ready ? "All done" : "\(progress.stage.label). \(progress.remaining ?? "")")
        .accessibilityValue(Text(progress.fraction, format: .percent.precision(.fractionLength(0))))
        .animation(.snappy, value: progress.stage)
    }

    @ViewBuilder private func row(_ stage: FirstLookProgress.Stage) -> some View {
        let current = progress.stage
        let done = progress.ready || stage.rawValue < current.rawValue
        let active = !progress.ready && stage == current
        HStack(spacing: 10) {
            ZStack {
                if done {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.primary)
                } else if active {
                    ProgressView().controlSize(.small)
                } else {
                    Image(systemName: "circle").foregroundStyle(Theme.mute.opacity(0.5))
                }
            }
            .frame(width: 20, height: 20)
            Text(stage.label)
                .font(.subheadline.weight(active ? .semibold : .regular))
                .foregroundStyle(done || active ? Theme.ink : Theme.mute)
        }
    }
}
