import SwiftUI

/// One decision for the user, on Home. Every card reads the same way: what kind it is (a heads-up
/// about something that happened, a new automation on offer, a quick question), what happened in plain
/// words, what it means in money, why, and one clear button, with "Not now" as a quiet link.
struct ProposalCard: View {
    @Environment(AppStore.self) private var store
    let proposal: Proposal
    let open: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Button(action: open) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        KindTag(proposal: proposal)
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
                    }
                    .padding(.bottom, 2)
                    Text(proposal.title)
                        .font(.headline)
                        .foregroundStyle(Theme.ink)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if let money = moneyLine {
                        Text(money)
                            .font(proposal.kind == .watcher
                                ? .subheadline.weight(.semibold)
                                : .system(.title2, design: .rounded, weight: .bold))
                            .foregroundStyle(proposal.kind == .watcher ? Theme.primary : Theme.ink)
                            .multilineTextAlignment(.leading)
                            .privacySensitive()
                    }
                    Text(proposal.because)
                        .font(.subheadline)
                        .foregroundStyle(Theme.mute)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityHint("Shows why, what changes and the payments behind it")

            HStack(spacing: 12) {
                DecisionButton(proposal: proposal, decision: .approve, filled: true)
                NotNowLink(proposal: proposal)
            }
            if let failure = store.decisions.failures[proposal.id] {
                Text("That didn't go through. \(failure)").font(.footnote).foregroundStyle(Theme.warn).lineLimit(2)
            }
        }
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.card))
    }

    private var moneyLine: String? {
        CardCopy.moneyLine(proposal, fallbackCurrency: store.glance.value?.currency)
    }
}

/// "Heads-up", "New automation" or "Quick question", with its icon and colour.
struct KindTag: View {
    let proposal: Proposal

    var body: some View {
        let tag = CardCopy.tag(proposal)
        Label(tag.text, systemImage: tag.icon)
            .font(.caption.weight(.semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(Capsule().fill(tint.opacity(0.12)))
    }

    private var tint: Color {
        switch proposal.kind {
        case .watcher: Theme.primary
        case .question: Theme.ink
        case .action: proposal.urgency == .now ? Theme.warn : Theme.amberText
        }
    }
}

/// The quiet "Not now" next to a card's one button.
struct NotNowLink: View {
    @Environment(AppStore.self) private var store
    let proposal: Proposal

    var body: some View {
        Button {
            Task { await store.decide(proposal, .notNow) }
        } label: {
            if store.decisions.sending[proposal.id] == .notNow {
                ProgressView()
            } else {
                Text(DecisionCopy.label(.notNow, proposal: proposal))
            }
        }
        .font(.subheadline.weight(.semibold))
        .foregroundStyle(Theme.mute)
        .fixedSize()
        .padding(.horizontal, 8)
        .frame(minHeight: 44)
        .disabled(store.decisions.isSending(proposal.id))
        .accessibilityHint("Hides it for now. Nothing else happens.")
    }
}

/// An answer button that posts the decision and shows progress while it is sending.
struct DecisionButton: View {
    @Environment(AppStore.self) private var store
    let proposal: Proposal
    let decision: Decision
    var filled = true
    var label: String?
    var onDone: (() -> Void)?

    var body: some View {
        Button {
            Task {
                await store.decide(proposal, decision)
                if store.decisions.decided.contains(proposal.id) { onDone?() }
            }
        } label: {
            HStack(spacing: 6) {
                if store.decisions.sending[proposal.id] == decision { ProgressView().tint(filled ? .white : Theme.ink) }
                Text(label ?? DecisionCopy.label(decision, proposal: proposal)).lineLimit(1).minimumScaleFactor(0.75)
            }
        }
        .buttonStyle(PrimaryButtonStyle(filled: filled))
        .disabled(store.decisions.isSending(proposal.id))
        .accessibilityHint(hint)
    }

    private var hint: String {
        switch decision {
        case .approve: proposal.effect
        case .notNow: "Hides it for now. Nothing else happens."
        case .never: "Otis will bring up fewer things like this."
        }
    }
}

/// The approval card in full: fact, Because, exactly what yes does, what changes, the receipts.
struct ProposalDetailSheet: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let proposal: Proposal
    let ask: (String) -> Void
    @State private var receipts = LoadState<[Transaction]>.idle
    @State private var watcher: Watcher?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    VStack(alignment: .leading, spacing: 8) {
                        KindTag(proposal: proposal)
                        Text(proposal.title).font(Theme.otis(22)).foregroundStyle(Theme.ink)
                        if let money = CardCopy.moneyLine(proposal, fallbackCurrency: store.glance.value?.currency) {
                            Text(money)
                                .font(proposal.kind == .watcher ? .body.weight(.semibold) : .system(.title, design: .rounded, weight: .bold))
                                .foregroundStyle(proposal.kind == .watcher ? Theme.primary : Theme.ink)
                                .privacySensitive()
                        }
                    }
                    .accessibilityElement(children: .combine)

                    box(fill: Theme.peach) {
                        Text("**Because** \(proposal.because.lowercasedFirst)")
                            .font(Theme.otisBody)
                            .foregroundStyle(Theme.ink)
                    }
                    box(fill: Theme.card) {
                        VStack(alignment: .leading, spacing: 10) {
                            labeled("If you say yes", proposal.effect)
                            Divider()
                            labeled("What changes", whatChanges)
                        }
                    }
                    chartSection
                    watcherSection
                    receiptsSection
                    Button {
                        dismiss()
                        ask("About: \(proposal.title)\n")
                    } label: {
                        HStack {
                            Image(systemName: "bubble.left.fill")
                            Text("Ask about this")
                            Spacer()
                            Image(systemName: "chevron.right").font(.footnote)
                        }
                        .padding(16)
                        .background(RoundedRectangle(cornerRadius: 16).fill(Theme.card))
                    }
                    .foregroundStyle(Theme.ink)
                }
                .padding(16)
            }
            .groundBackground()
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 8) {
                    if let failure = store.decisions.failures[proposal.id] {
                        Text("That didn't go through. \(failure)").font(.footnote).foregroundStyle(Theme.warn)
                    }
                    DecisionButton(proposal: proposal, decision: .approve, filled: true, onDone: { dismiss() })
                    HStack(spacing: 8) {
                        DecisionButton(proposal: proposal, decision: .notNow, filled: false, onDone: { dismiss() })
                        DecisionButton(proposal: proposal, decision: .never, filled: false, onDone: { dismiss() })
                    }
                }
                .padding(16)
                .background(.bar)
            }
            .navigationTitle("Your call")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .topBarLeading) { Button("Close") { dismiss() } } }
            .task { await loadReceipts() }
            .task(id: proposal.watcherId) {
                guard let id = proposal.watcherId, proposal.kind == .watcher else { return }
                watcher = try? await store.api.watcher(id)
            }
        }
    }

    /// For a new watcher: exactly what it will do, from its spec (when it runs, what it reads,
    /// when it may message you, what it never does).
    @ViewBuilder private var chartSection: some View {
        if let dashName = proposal.dashboard ?? watcher?.dashboard {
            VStack(alignment: .leading, spacing: 8) {
                SectionLabel(text: "Chart")
                box(fill: Theme.card) {
                    DashboardChart(name: dashName, compact: true)
                }
            }
        } else if let historySpec = ChartDecoder.receiptHistory(receipts.value ?? []) {
            VStack(alignment: .leading, spacing: 8) {
                SectionLabel(text: "Charge history")
                box(fill: Theme.card) {
                    OtisChartView(spec: historySpec, compact: true)
                }
            }
        }
    }

    @ViewBuilder private var watcherSection: some View {
        if let w = watcher {
            VStack(alignment: .leading, spacing: 8) {
                SectionLabel(text: "What this automation does")
                box(fill: Theme.card) {
                    VStack(alignment: .leading, spacing: 10) {
                        let rows = WatcherCopy.details(w, frequency: store.settings.effective.frequency)
                        ForEach(Array(rows.enumerated()), id: \.offset) { i, d in
                            if i > 0 { Divider() }
                            labeled(d.label, d.value)
                        }
                    }
                }
            }
        }
    }

    private var whatChanges: String {
        switch proposal.kind {
        case .watcher: "I start doing this for you. Nothing changes at your bank, and you can turn it off any time."
        case .question: "I'll remember your answer. Nothing changes at your bank."
        case .action: "Nothing changes at your bank. Only you can move money."
        }
    }

    @ViewBuilder private var receiptsSection: some View {
        if !proposal.receipts.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                SectionLabel(text: proposal.receipts.count == 1 ? "The payment behind this" : "The \(proposal.receipts.count) payments behind this")
                switch receipts {
                case .idle, .loading(previous: nil):
                    HStack { Spacer(); ProgressView(); Spacer() }.padding()
                case .failed(let error, previous: nil):
                    box(fill: Theme.card) { RetryNote(text: "I couldn't fetch the payments.", detail: error) { await loadReceipts() } }
                default:
                    let list = receipts.value ?? []
                    if list.isEmpty {
                        box(fill: Theme.card) { Text("Those payments aren't available any more.").foregroundStyle(Theme.mute) }
                    } else {
                        VStack(spacing: 0) {
                            ForEach(list) { t in
                                ReceiptRow(transaction: t)
                                if t.id != list.last?.id { Divider().padding(.leading, 16) }
                            }
                        }
                        .background(RoundedRectangle(cornerRadius: 16).fill(Theme.card))
                    }
                }
            }
        }
    }

    private func loadReceipts() async {
        guard !proposal.receipts.isEmpty else { return }
        receipts.send(.start)
        do {
            receipts.send(.succeeded(try await store.api.transactions(ids: proposal.receipts)))
        } catch {
            receipts.send(.failed(error.localizedDescription))
        }
    }

    private func labeled(_ title: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
            Text(text).font(.body).foregroundStyle(Theme.ink)
        }
        .accessibilityElement(children: .combine)
    }

    private func box<C: View>(fill: Color, @ViewBuilder _ content: () -> C) -> some View {
        content()
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 16).fill(fill))
    }
}

struct ReceiptRow: View {
    let transaction: Transaction

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(transaction.counterparty ?? transaction.description ?? "Payment").foregroundStyle(Theme.ink)
                Text(dateText).font(.caption).foregroundStyle(Theme.mute)
            }
            Spacer()
            Text(Money.format(transaction.amount, currency: transaction.currency, cents: true))
                .font(.body.monospacedDigit().weight(.semibold))
                .foregroundStyle(Theme.ink)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 11)
        .accessibilityElement(children: .combine)
    }

    private var dateText: String {
        let parts = [transaction.bookingDate, transaction.category].compactMap { $0 }.filter { !$0.isEmpty }
        return parts.joined(separator: " · ")
    }
}
