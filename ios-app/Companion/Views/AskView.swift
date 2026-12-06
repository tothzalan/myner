import SwiftUI

/// Chat with Otis. Messages go to POST /chat; the reply arrives asynchronously in the inbox, and
/// the history is read from the agent's own chat table. Each unanswered message follows
/// `ChatMachine.Phase`; while Otis works on one, his live steps show under it.
struct AskView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    /// Text to start the message with, e.g. "About: Storytel renews Friday".
    var prefill = ""
    /// Send `prefill` as soon as the chat opens (a card's "Can I pay less for Spotify?"), instead of
    /// leaving it in the field to edit.
    var sendNow = false
    @State private var draft = ""
    @State private var sentPrefill = false
    @State private var facts: FirstLookFacts?
    @FocusState private var focused: Bool

    private var recurring: [FirstLookFacts.Recurring] { (store.firstLookFacts ?? facts)?.recurring ?? [] }
    private var bills: [UpcomingBill] { store.insights.value?.runway.upcomingBills ?? [] }

    /// Starter questions from the user's own regular payments.
    private var starters: [String] { ChatCopy.starters(recurring: recurring, bills: bills) }

    /// Names of regular payments, to tell which answers are about a subscription.
    private var known: [String] { (recurring.map(\.counterparty) + bills.map(\.counterparty)) }

    /// The subscription an answer is about, from the question just before it.
    private func subject(of line: ChatLine) -> String? {
        let lines = store.chat.history
        guard let i = lines.firstIndex(of: line) else { return nil }
        let question = lines[..<i].last(where: \.fromUser)?.text
        return ChatCopy.subject(question: question, answer: line.text, known: known)
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        OtisMessage(text: "Ask me anything about your money. I'll answer from your own payments.")
                        ForEach(store.chat.history) { line in
                            Group {
                                if line.fromUser {
                                    UserBubble(text: line.text)
                                } else {
                                    OtisMessage(
                                        text: line.text, trace: store.chat.traces[line.id],
                                        subject: subject(of: line), onAsk: { send($0) }
                                    )
                                }
                            }
                            .id(line.id)
                        }
                        ForEach(store.chat.outgoing) { out in
                            VStack(alignment: .leading, spacing: 8) {
                                UserBubble(text: out.text)
                                OutgoingStatus(out: out)
                            }
                            .id(out.id)
                        }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(16)
                    .animation(.snappy, value: store.chat)
                }
                .defaultScrollAnchor(.bottom)
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: store.chat) {
                    withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                }
                .onChange(of: store.recentActivity) {
                    guard store.chat.isWaiting else { return }
                    withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                }
            }
            .groundBackground()
            .safeAreaInset(edge: .bottom) { composer }
            .navigationTitle("Ask Otis")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } } }
            .onAppear {
                guard !prefill.isEmpty, !sentPrefill else { return }
                sentPrefill = true
                if sendNow {
                    send(prefill)
                } else if draft.isEmpty {
                    draft = prefill
                    focused = true
                }
            }
            .task {
                await store.loadChat()
                if store.firstLookFacts == nil { facts = try? await store.api.firstLookFacts() }
            }
        }
    }

    private var composer: some View {
        VStack(spacing: 8) {
            // Whenever nothing is in flight and the field is empty, not only in an empty chat.
            if !store.chat.isWaiting && draft.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        ForEach(starters, id: \.self) { s in
                            Button(s) { send(s) }
                                .font(.subheadline)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 8)
                                .background(Capsule().fill(Color.white))
                        }
                    }
                    .padding(.horizontal, 16)
                }
            }
            HStack(spacing: 8) {
                TextField("Message Otis", text: $draft, axis: .vertical)
                    .lineLimit(1...4)
                    .focused($focused)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(Capsule().fill(Color.white))
                    .onSubmit { send(draft) }
                Button {
                    send(draft)
                } label: {
                    Image(systemName: "arrow.up.circle.fill").font(.system(size: 34))
                }
                .disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty)
                .accessibilityLabel("Send")
            }
            .padding(.horizontal, 16)
        }
        .padding(.vertical, 8)
        .background(.bar)
    }

    private func send(_ text: String) {
        // A multi-line field commits Return after onSubmit runs, so clear it on the next turn.
        Task { @MainActor in draft = "" }
        Task { await store.send(text) }
    }
}

/// What happens to one message the user sent, by phase.
private struct OutgoingStatus: View {
    @Environment(AppStore.self) private var store
    let out: ChatMachine.Outgoing

    var body: some View {
        switch out.phase {
        case .sending:
            HStack {
                Spacer()
                Label("Sending", systemImage: "arrow.up.circle").font(.caption).foregroundStyle(Theme.mute)
            }
        case .awaitingReply(_, let since):
            VStack(alignment: .leading, spacing: 4) {
                OtisWorkingRow(run: store.awaitingRun(for: out))
                TimelineView(.periodic(from: since, by: 1)) { ctx in
                    let wait = ChatCopy.wait(elapsed: ctx.date.timeIntervalSince(since))
                    VStack(alignment: .leading, spacing: 2) {
                        Text(wait.time).monospacedDigit()
                        if let note = wait.note { Text(note) }
                    }
                    .font(.caption)
                    .foregroundStyle(Theme.mute)
                    .padding(.leading, 40)
                    .accessibilityElement(children: .combine)
                }
            }
        case .replied:
            EmptyView()
        case .failed(let reason):
            HStack(spacing: 10) {
                Spacer()
                Text(reason).font(.caption).foregroundStyle(Theme.warn).multilineTextAlignment(.trailing)
                Button("Try again") { Task { await store.retry(out.id) } }.font(.caption.weight(.semibold))
                Button {
                    store.discard(out.id)
                } label: {
                    Image(systemName: "xmark.circle.fill")
                }
                .font(.caption)
                .foregroundStyle(Theme.mute)
                .accessibilityLabel("Remove message")
            }
        }
    }
}
