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
            case .picker, .connecting, .authorizing, .finishing:
                NavigationStack { BankPickerScreen() }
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
                .background(RoundedRectangle(cornerRadius: 18).fill(Theme.card))
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 12) {
                Button("Add my bank") { Task { await store.beginOnboarding() } }
                    .buttonStyle(PrimaryButtonStyle())
                Button("Look around with sample data first") { store.finishOnboarding(skipped: true) }
                    .font(.subheadline.weight(.semibold))
                    .frame(minHeight: 44)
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
                Button("Back") { store.onboardingBack() }.disabled(busyBank != nil)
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
                LetterTile(text: bank.short.count <= 3 ? bank.short : String(bank.short.prefix(2)), color: color(bank), size: 48)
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
                LetterTile(text: String(bank.short.prefix(2)), color: color(bank), size: 32)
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

/// "Connected. I'm only looking." The source's accounts and Otis reading, live; the story button
/// appears once the first look is written.
private struct ConnectedScreen: View {
    @Environment(AppStore.self) private var store
    let source: Source

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                OtisView(mood: store.onboarding.firstLook == nil ? .thinking : .glad, size: 80)
                    .padding(.top, 24)
                Text("Connected.\nI'm only looking.")
                    .font(Theme.otis(32))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                VStack(spacing: 0) {
                    ForEach(source.accounts) { account in
                        HStack(spacing: 12) {
                            LetterTile(text: String(source.name.prefix(3)), size: 36)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(source.name) \(account.name)").font(.body.weight(.semibold))
                                if let last4 = account.ibanLast4 { Text("··\(last4)").font(.caption).foregroundStyle(Theme.mute) }
                            }
                            Spacer()
                            Pill(text: "Active", tone: .good)
                        }
                        .padding(14)
                        .accessibilityElement(children: .combine)
                        if account.id != source.accounts.last?.id { Divider().padding(.leading, 62) }
                    }
                }
                .background(RoundedRectangle(cornerRadius: 16).fill(Theme.card))

                reading
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                if store.onboarding.firstLook != nil {
                    Text("I've already spotted a few things.").font(Theme.otis(17)).foregroundStyle(Theme.ink)
                    Button("Show me what you found") { store.showFirstLook() }.buttonStyle(PrimaryButtonStyle())
                } else if store.onboarding.slow {
                    Text("This is taking longer than usual. I'll keep reading in the background.")
                        .font(.footnote).foregroundStyle(Theme.mute).multilineTextAlignment(.center)
                    Button("Go to Home") { store.finishOnboarding(skipped: true) }.buttonStyle(PrimaryButtonStyle(filled: false))
                }
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 8)
            .animation(.snappy, value: store.onboarding.firstLook)
        }
        .groundBackground()
    }

    /// Otis reading: the live steps from the activity feed.
    @ViewBuilder private var reading: some View {
        switch store.activity.state {
        case .working(let a), .finished(let a, _):
            OtisWorkingCard(activity: a)
        case .queued(let label, let since):
            OtisWorkingCard(queuedLabel: label, since: since)
        case .idle:
            if store.onboarding.firstLook == nil {
                Card(fill: Theme.peach) {
                    HStack(spacing: 10) {
                        ProgressView()
                        Text("Reading your payments…").font(Theme.otis(16, weight: .semibold))
                    }
                }
            }
        }
    }
}
