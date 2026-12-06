import SwiftUI

/// A full-screen story (first look, weekly recap): one card at a time with progress bars on top,
/// tap to advance (tap the left edge to go back). It ends on the story's one decision, if it has one.
struct StoryPager: View {
    let story: Story
    let proposal: Proposal?
    /// The decision being sent, so its button shows progress and both are disabled.
    var sending: Decision?
    var error: String?
    let onDecide: (Decision) -> Void
    let onClose: () -> Void

    @State private var index = 0
    @State private var correcting: Correction?

    private struct Correction: Identifiable {
        let id = UUID()
        let line: StoryLine
    }

    private var noticed: [StoryLine] { story.kind == .firstLook ? (story.noticed ?? []) : [] }
    private var noticedIndex: Int? { noticed.isEmpty ? nil : story.cards.count }
    private var pageCount: Int { story.cards.count + (noticed.isEmpty ? 0 : 1) + 1 }
    private var isEnd: Bool { index >= pageCount - 1 }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            header
            Group {
                if isEnd {
                    StoryEnding(story: story, proposal: proposal, sending: sending, error: error, onDecide: onDecide, onClose: onClose)
                } else if index == noticedIndex {
                    NoticedPage(lines: noticed) { correcting = Correction(line: $0) }
                        .transition(.asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity), removal: .opacity))
                } else {
                    StoryCardView(card: story.cards[index])
                        .id(index)
                        .transition(.asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity), removal: .opacity))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            if !isEnd {
                Text(index == noticedIndex ? "Looks right? Tap to continue" : "Tap to continue")
                    .font(.footnote)
                    .foregroundStyle(Theme.mute)
                    .frame(maxWidth: .infinity)
                    .accessibilityHidden(true)
            }
        }
        .padding(20)
        .background(Theme.peach.ignoresSafeArea())
        .contentShape(Rectangle())
        .onTapGesture(coordinateSpace: .local) { point in
            guard !isEnd || point.x < 80 else { return }
            withAnimation(.snappy) {
                if point.x < 80 { index = max(0, index - 1) } else { index = min(pageCount - 1, index + 1) }
            }
        }
        .accessibilityAction(named: "Next card") { withAnimation { index = min(pageCount - 1, index + 1) } }
        .accessibilityAction(named: "Previous card") { withAnimation { index = max(0, index - 1) } }
        .sheet(item: $correcting) { c in AskView(prefill: NoticedCopy.correction(c.line)) }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 4) {
                ForEach(0..<pageCount, id: \.self) { i in
                    Capsule()
                        .fill(i <= index ? Theme.primary : Theme.ink.opacity(0.12))
                        .frame(height: 4)
                }
            }
            .accessibilityHidden(true)
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(story.title) · \(min(index + 1, pageCount)) of \(pageCount)")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.mute)
                    // The fallback first look (Otis's run didn't finish): say it is plain counting.
                    if story.plain == true {
                        Text("Counted straight from your transactions.")
                            .font(.caption2)
                            .foregroundStyle(Theme.mute)
                    }
                }
                Spacer()
                Button {
                    onClose()
                } label: {
                    Image(systemName: "xmark")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(Theme.mute)
                        .frame(width: 44, height: 44)
                }
                .accessibilityLabel("Close")
            }
        }
    }
}

/// "Here's what I noticed": the facts Otis will build on, each with a way to say it's wrong.
private struct NoticedPage: View {
    let lines: [StoryLine]
    let onCorrect: (StoryLine) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            OtisView(mood: .thinking, size: 64)
            Text(NoticedCopy.title).font(Theme.otis(30)).foregroundStyle(Theme.ink)
            Text(NoticedCopy.caption).font(.subheadline).foregroundStyle(Theme.mute)
            VStack(spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { i, line in
                    if i > 0 { Divider() }
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(line.label).font(.subheadline).foregroundStyle(Theme.mute)
                            Text(line.value).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                        }
                        Spacer()
                        Button("Not right") { onCorrect(line) }
                            .font(.footnote.weight(.semibold))
                            .buttonStyle(.borderless)
                            .foregroundStyle(Theme.primary)
                            .accessibilityLabel("\(line.label) is not right")
                    }
                    .padding(.vertical, 10)
                }
            }
            .padding(.horizontal, 16)
            .cardBackground()
        }
    }
}

struct StoryCardView: View {
    let card: StoryCard

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(card.headline)
                .font(Theme.otis(30))
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            if let number = card.number, !number.isEmpty {
                Text(StoryCopy.figure(number))
                    .font(.system(size: 56, weight: .bold, design: .rounded))
                    .foregroundStyle(Theme.primary)
                    .minimumScaleFactor(0.5)
                    .lineLimit(1)
            }
            if let caption = card.caption, !caption.isEmpty {
                Text(caption).font(Theme.otis(17, weight: .medium)).foregroundStyle(Theme.mute)
            }
            if let lines = card.lines, !lines.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(lines.prefix(8).enumerated()), id: \.offset) { i, line in
                        HStack {
                            Text(line.label).foregroundStyle(Theme.ink)
                            Spacer()
                            Text(line.value).font(.body.monospacedDigit().weight(.semibold)).foregroundStyle(Theme.ink)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                        .accessibilityElement(children: .combine)
                        if i < min(lines.count, 6) - 1 { Divider().padding(.leading, 14) }
                    }
                }
                .cardBackground(radius: Theme.Radius.inner)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

/// The last page: the story's one decision, or a clear end.
private struct StoryEnding: View {
    let story: Story
    let proposal: Proposal?
    let sending: Decision?
    let error: String?
    let onDecide: (Decision) -> Void
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let p = proposal, p.status == .open || p.status == .queued {
                OtisView(mood: .thinking, size: 72)
                Text(p.title).font(Theme.otis(28)).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                Text(p.effect.isEmpty ? p.because : p.effect).font(Theme.otisBody).foregroundStyle(Theme.ink)
                if !p.because.isEmpty && !p.effect.isEmpty {
                    Text("Because \(p.because.lowercasedFirst)").font(.subheadline).foregroundStyle(Theme.mute)
                }
                Spacer(minLength: 0)
                if let error {
                    Text("That didn't go through. \(error)").font(.footnote).foregroundStyle(Theme.warn)
                }
                button(.approve, label: DecisionCopy.label(.approve, proposal: p), filled: true)
                button(.notNow, label: "Not now", filled: false)
            } else {
                OtisView(mood: .glad, size: 72)
                Text(story.kind == .recap ? "That's everything. See you next Sunday." : "That's what I found so far.")
                    .font(Theme.otis(26))
                    .foregroundStyle(Theme.ink)
                Spacer(minLength: 0)
                Button("Done", action: onClose).buttonStyle(PrimaryButtonStyle())
            }
        }
    }

    private func button(_ d: Decision, label: String, filled: Bool) -> some View {
        Button {
            onDecide(d)
        } label: {
            HStack(spacing: 8) {
                if sending == d { ProgressView().tint(filled ? .white : Theme.ink) }
                Text(label)
            }
        }
        .buttonStyle(PrimaryButtonStyle(filled: filled))
        .disabled(sending != nil)
    }
}

/// The weekly recap opened from Home's banner: the same pager, ending on its decision.
struct RecapStoryView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let story: Story
    @State private var proposal: Proposal?

    var body: some View {
        let sending = proposal.flatMap { p in store.decisions.sending[p.id] }
        StoryPager(
            story: story,
            proposal: proposal.flatMap { store.decisions.decided.contains($0.id) ? nil : $0 },
            sending: sending,
            error: proposal.flatMap { store.decisions.failures[$0.id] },
            onDecide: { d in
                guard let p = proposal else { return }
                Task {
                    await store.decide(p, d)
                    if store.decisions.decided.contains(p.id) { dismiss() }
                }
            },
            onClose: { dismiss() }
        )
        .task {
            await store.markSeen(story)
            if let pid = story.proposalId { proposal = await store.proposal(pid) }
        }
    }
}
