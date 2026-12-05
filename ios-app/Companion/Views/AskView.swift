import SwiftUI

/// Chat with Otis. Messages go to POST /chat; the reply arrives asynchronously in the inbox, and
/// the history is read from the agent's own chat table. Each unanswered message follows
/// `ChatMachine.Phase`; while Otis works on one, his live steps show under it.
struct AskView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    /// Text to start the message with, e.g. "About: Storytel renews Friday".
    var prefill = ""
    @State private var draft = ""
    @FocusState private var focused: Bool

    private let starters = [
        "How much do I spend on takeaway?",
        "Which subscriptions could I drop?",
        "Am I on track this month?",
    ]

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
                                    OtisMessage(text: line.text, trace: store.chat.traces[line.id])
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
                if draft.isEmpty && !prefill.isEmpty {
                    draft = prefill
                    focused = true
                }
            }
            .task { await store.loadChat() }
        }
    }

    private var composer: some View {
        VStack(spacing: 8) {
            if store.chat.lines.isEmpty {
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
        case .awaitingReply:
            OtisWorkingRow(run: store.awaitingRun(for: out))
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
