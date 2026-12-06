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
        .demoTools(active: store.isAddingSource)  // in the add-a-bank cover; the root hosts them otherwise
    }
}

/// "I can look, never touch." One screen, benefit first, then three trust rows that each answer a
/// different worry (can he move money, does he see my password, who is behind this). Connecting is the
/// one big button; going on without a bank is a quiet link, there but not competing with it.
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
                Text("Connect your bank and in about 30 seconds I'll show you your payday, your regular payments and your subscriptions.")
                    .font(Theme.otis(18, weight: .medium))
                    .foregroundStyle(Theme.ink)
                VStack(alignment: .leading, spacing: 16) {
                    promise("lock.shield.fill", "Read-only", "I can't move money or pay anyone. Nobody can through me.")
                    promise("checkmark.seal.fill", "You approve it in your bank's own app", "I never see your password.")
                    promise("building.columns.fill", "Regulated open banking (PSD2)",
                            "Through Enable Banking, a licensed provider. Access expires, and you can disconnect any time.")
                }
                .padding(16)
                .cardBackground()
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 6) {
                if let error = store.sampleError {
                    Text(error).font(.footnote).foregroundStyle(Theme.warn).multilineTextAlignment(.center)
                }
                Button { Task { await store.beginOnboarding() } } label: {
                    HStack(spacing: 8) {
                        if store.seedingSample { ProgressView().tint(.white) }
                        Text("Connect my bank")
                    }
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(store.seedingSample)
                // Deliberately quiet: small, grey, no button shape. Present so nobody is trapped here,
                // but the eye goes to "Connect my bank".
                Button("Not now, continue without a bank") { store.finishOnboarding(skipped: true) }
                    .font(.footnote)
                    .foregroundStyle(Theme.mute)
                    .frame(minHeight: 44)
                    .disabled(store.seedingSample)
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

/// "Connected. I'm only looking." While Otis works, the findings fill in one by one with real values:
/// first what the platform counted (transactions, payday, regular payments), then Otis's own judgement
/// (which of them are subscriptions, his one suggestion). When his story lands the screen moves on by
/// itself after a beat: no extra tap between the wait and the payoff.
private struct ConnectedScreen: View {
    @Environment(AppStore.self) private var store
    let source: Source

    private var ready: Bool { store.onboarding.firstLook != nil }
    private var offline: Bool { !ready && store.firstLookPollFailures >= 2 }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                OtisView(mood: ready ? .glad : .thinking, size: 72)
                    .padding(.top, 24)
                Text(ready ? "Here's what\nI found." : "Connected.\nI'm only looking.")
                    .font(Theme.otis(32))
                    .foregroundStyle(Theme.ink)
                    .contentTransition(.opacity)
                    .accessibilityAddTraits(.isHeader)
                HStack(spacing: 12) {
                    BankIcon(name: source.name, size: 40)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(source.name).font(.body.weight(.semibold))
                        Text(source.accountsSummary).font(.caption).foregroundStyle(Theme.mute)
                    }
                    Spacer()
                    Pill(text: "Read-only", tone: .good)
                }
                .padding(14)
                .accessibilityElement(children: .combine)
                .cardBackground()

                TimelineView(.periodic(from: .now, by: 1)) { context in
                    let progress = progress(at: context.date)
                    FindingsCard(
                        progress: progress,
                        rows: FirstLookFindings.rows(facts: store.firstLookFacts, story: store.onboarding.firstLook, stage: progress.stage),
                        status: liveStatus,
                        offline: offline
                    )
                }
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            if store.onboarding.slow && !ready {
                VStack(spacing: 10) {
                    Text("This is taking longer than usual. I'll keep going in the background.")
                        .font(.footnote).foregroundStyle(Theme.mute).multilineTextAlignment(.center)
                    Button("Go to Home") { store.finishOnboarding(skipped: true) }
                        .buttonStyle(PrimaryButtonStyle(filled: false))
                }
                .padding(.horizontal, 24)
                .padding(.vertical, 8)
                .background(Theme.ground)
            }
        }
        .groundBackground()
        .animation(.snappy, value: ready)
        .sensoryFeedback(.success, trigger: ready) { _, now in now }
        .task(id: ready) {
            // A beat to see the last row tick, then straight into the story.
            guard ready else { return }
            try? await Task.sleep(for: .seconds(1.6))
            store.showFirstLook()
        }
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

/// One bar with a time estimate, then the findings in two groups: counted by the platform, and judged
/// by Otis. Saying which is which is the point: the counting is plain arithmetic, the judgement is his.
private struct FindingsCard: View {
    let progress: FirstLookProgress
    let rows: [FirstLookFinding]
    let status: String?
    let offline: Bool

    var body: some View {
        Card {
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

                group("Counted from your transactions", rows.filter { $0.origin == .platform })
                group("What I make of it", rows.filter { $0.origin == .otis })

                if offline {
                    Label("Lost the connection. Retrying…", systemImage: "wifi.exclamationmark")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.warn)
                } else if let status {
                    Text(status).font(.footnote).foregroundStyle(Theme.mute).lineLimit(1)
                        .contentTransition(.opacity)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .animation(.snappy, value: rows)
    }

    private func group(_ title: String, _ items: [FirstLookFinding]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(Theme.mute)
            ForEach(items) { row($0) }
        }
    }

    private func row(_ f: FirstLookFinding) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            ZStack {
                switch f.state {
                case .done: Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.primary)
                case .working: ProgressView().controlSize(.small)
                case .waiting: Image(systemName: "circle").foregroundStyle(Theme.mute.opacity(0.5))
                }
            }
            .frame(width: 20, height: 20)
            .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
            VStack(alignment: .leading, spacing: 2) {
                Text(f.text)
                    .font(.subheadline.weight(f.state == .done ? .semibold : .regular))
                    .foregroundStyle(f.state == .waiting ? Theme.mute : Theme.ink)
                    .contentTransition(.opacity)
                if let detail = f.detail {
                    Text(detail).font(.caption.weight(.semibold)).foregroundStyle(Theme.warn)
                        .transition(.opacity)
                }
            }
        }
        .id(f.id)
    }
}
