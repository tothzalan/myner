import SwiftUI

/// Home: Otis himself is the entry point. His face shows his state, his line says the newest finding,
/// and you reply right under where he spoke. Then the newest finding as the hero (or "Your money" when
/// nothing needs you), the rest as compact rows, and the weekly recap banner.
struct HomeView: View {
    @Environment(AppStore.self) private var store
    @State private var detail: Proposal?
    @State private var asking: AskRequest?
    @State private var recapOpen: Story?

    struct AskRequest: Identifiable {
        let id = UUID()
        let prefill: String
        var sendNow = false
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if store.hasNoBank {
                        NoBankCard()
                    } else {
                        OtisRow(ask: { text, now in asking = AskRequest(prefill: text, sendNow: now) })
                        ActivitySlot()
                        NeedsYouSection(
                            open: open,
                            ask: { asking = AskRequest(prefill: $0, sendNow: true) }
                        )
                        if let recap = store.recap, !recap.seen {
                            RecapBanner(story: recap) { recapOpen = recap }
                        }
                    }
                    if case .offline(let reason) = store.connection {
                        Card { RetryNote(text: "I can't reach the server right now.", detail: reason) { await store.refresh() } }
                    }
                }
                .padding(16)
                .padding(.bottom, 24)
            }
            .groundBackground()
            .toolbar(.hidden, for: .navigationBar)
            .refreshable {
                await store.refresh()
                await store.loadRecap()
            }
            .overlay(alignment: .bottom) { ToastOverlay().padding(.bottom, 16) }
            .animation(.snappy, value: store.activity)
            .animation(.spring(response: 0.45, dampingFraction: 0.72), value: store.needsYou)
            // A new card arriving is felt, not only seen.
            .sensoryFeedback(trigger: store.needsYou.map(\.id)) { old, new in
                Set(new).subtracting(old).isEmpty || old.isEmpty ? nil : .success
            }
            .task(id: store.lastFinishedRun) { await store.loadRecap() }
            .task(id: store.proposalToOpen) { await openFromNotification() }
            // The demo tools present from the root, which can't happen over one of Home's own sheets.
            .onChange(of: store.demoPanelOpen) { _, open in
                if open { asking = nil; detail = nil; recapOpen = nil }
            }
            .sheet(item: $detail) { p in
                ProposalDetailSheet(proposal: p) { prefill in
                    // Let the detail sheet close before the chat opens.
                    Task { @MainActor in
                        try? await Task.sleep(for: .milliseconds(450))
                        asking = AskRequest(prefill: prefill, sendNow: true)
                    }
                }
                .presentationDragIndicator(.visible)
            }
            // Asking is a detour from the glance: a half-height sheet, Home stays visible behind it.
            .sheet(item: $asking) { req in
                AskView(prefill: req.prefill, sendNow: req.sendNow)
                    .presentationDetents([.medium, .large])
                    .presentationDragIndicator(.visible)
            }
            .fullScreenCover(item: $recapOpen) { story in RecapStoryView(story: story) }
        }
    }

    private func open(_ p: Proposal) {
        store.markOpened(p.id)
        detail = p
    }

    /// A tapped notification lands on its card, not just the app.
    private func openFromNotification() async {
        guard let id = store.proposalToOpen else { return }
        store.proposalToOpen = nil
        if let p = await store.proposal(id) { open(p) }
    }
}

/// Otis's face (his state), his line (the newest finding, or what he's doing), a reply field right under
/// it, and two or three questions built from the user's own data.
private struct OtisRow: View {
    @Environment(AppStore.self) private var store
    let ask: (_ text: String, _ sendNow: Bool) -> Void

    var body: some View {
        let loading: Bool = {
            switch store.glance { case .idle, .loading(previous: nil): true; default: false }
        }()
        VStack(alignment: .leading, spacing: 10) {
            OtisSays(mood: mood, avatar: 52, text: loading ? "Let me look…" : text)
                .redacted(reason: loading ? .placeholder : [])
                .contentTransition(.opacity)
                .animation(.snappy, value: text)
                // The presenter's touch way into the hidden demo tools (no button on screen).
                .onLongPressGesture(minimumDuration: 1.5) { store.demoPanelOpen = true }
            VStack(alignment: .leading, spacing: 8) {
                Button { ask("", false) } label: {
                    HStack {
                        Text("Reply to Otis…").foregroundStyle(Theme.mute)
                        Spacer()
                        Image(systemName: "arrow.up.circle.fill").font(.title3).foregroundStyle(Theme.primary.opacity(0.5))
                    }
                    .padding(.leading, 14)
                    .padding(.trailing, 6)
                    .frame(minHeight: 40)
                    .background(Capsule().fill(Theme.card))
                    .overlay(Capsule().strokeBorder(Theme.ink.opacity(0.08), lineWidth: 1))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Reply to Otis")
                .accessibilityHint("Opens the chat")
                if !loading {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(HomeCopy.suggestions(cards: store.needsYou, glance: store.glance.value), id: \.self) { s in
                                Button { ask(s, true) } label: {
                                    Text(s)
                                        .font(.footnote.weight(.semibold))
                                        .foregroundStyle(Theme.primary)
                                        .padding(.horizontal, 12)
                                        .padding(.vertical, 8)
                                        .background(Capsule().fill(Theme.primarySoft))
                                }
                                .buttonStyle(.plain)
                                .accessibilityHint("Asks Otis")
                            }
                        }
                    }
                    .scrollClipDisabled()
                }
            }
            .padding(.leading, 62)
        }
    }

    private var mood: OtisView.Mood {
        HomeCopy.mood(
            glance: store.glance.value.map { OtisView.Mood($0.mood) },
            busy: store.activity.isBusy,
            waiting: store.needsYou.count,
            paused: store.isPaused
        )
    }

    private var text: String {
        let working: String? = switch store.activity.state {
        case .queued(let label, _): label
        case .working(let a): ActivityCopy.status(a)
        default: nil
        }
        let headline: String? = store.glance.value?.headline
            ?? (store.glance.error != nil && store.needsYou.isEmpty ? ProposalList.calm : nil)
        return HomeCopy.bubble(
            greeting: HomeCopy.greeting(hour: Calendar.current.component(.hour, from: .now), name: store.displayName),
            working: working,
            top: store.needsYou.first,
            paused: store.isPaused,
            headline: headline
        )
    }
}

/// Home for someone who chose "Not now, continue without a bank": one honest card instead of empty
/// sections, saying what Otis would find and offering the one step that unlocks it.
private struct NoBankCard: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        Card {
            HStack(alignment: .top, spacing: 14) {
                OtisView(mood: .calm, size: 56)
                VStack(alignment: .leading, spacing: 6) {
                    Text("I can't see anything yet.")
                        .font(Theme.otis(20))
                        .foregroundStyle(Theme.ink)
                    Text("Connect your bank and in about 30 seconds I'll find your payday, your regular payments and your subscriptions.")
                        .font(.subheadline)
                        .foregroundStyle(Theme.mute)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Button("Connect my bank") { store.addSource() }
                .buttonStyle(PrimaryButtonStyle())
                .padding(.top, 4)
            Label("Read-only. I can't move money.", systemImage: "lock.shield.fill")
                .font(.caption)
                .foregroundStyle(Theme.mute)
        }
    }
}

/// "Your money": one number (safe to spend, or today's balance until the forecast automation is on), one
/// sentence on where it is heading, and the runway sparkline with labelled ends. Opens `MoneyOverviewView`.
private struct GlanceCard: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        if let g = store.glance.value {
            let runway = store.insights.value.flatMap { $0.hasData && !$0.paused ? $0.runway : nil }
            if let head = MoneyCopy.headline(g, runway: runway) {
                NavigationLink {
                    MoneyOverviewView()
                } label: {
                    Card {
                        HStack {
                            Text(head.label).font(.subheadline).foregroundStyle(Theme.mute)
                            Spacer()
                            HStack(spacing: 3) {
                                Text("See what's coming")
                                Image(systemName: "chevron.right")
                            }
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Theme.primary)
                        }
                        HStack(alignment: .firstTextBaseline) {
                            Text(head.amount)
                                .font(.system(.largeTitle, design: .rounded, weight: .bold))
                                .foregroundStyle(Theme.ink)
                                .minimumScaleFactor(0.7)
                                .lineLimit(1)
                                .privacySensitive()
                            Spacer()
                            if let detail = head.detail {
                                Text(detail)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(Theme.primary)
                                    .multilineTextAlignment(.trailing)
                                    .privacySensitive()
                            }
                        }
                        if let runway {
                            if !runway.upcomingBills.isEmpty || (runway.projection.last?.balance ?? 0) < 0,
                               let line = MoneyCopy.takeaway(runway) {
                                Text(line)
                                    .font(.subheadline)
                                    .foregroundStyle(Theme.ink)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .privacySensitive()
                            }
                            RunwaySparkline(runway: runway)
                                .padding(.top, 2)
                            let ends = MoneyCopy.ends(runway)
                            HStack {
                                Text(ends.start)
                                Spacer()
                                if let end = ends.end { Text(end) }
                            }
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(Theme.mute)
                            .privacySensitive()
                        }
                    }
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityHint("Opens your money charts")
            }
        } else if let error = store.glance.error, !store.isOffline {
            Card {
                RetryNote(text: "I couldn't fetch today's number.", detail: error) { await store.loadGlance() }
            }
        }
    }
}

/// "Needs you": the newest finding as the hero, the rest as compact rows, the notification budget in one
/// line, and "Your money" shrunk to a strip. With nothing waiting, "Your money" is the full card again.
private struct NeedsYouSection: View {
    @Environment(AppStore.self) private var store
    let open: (Proposal) -> Void
    let ask: (String) -> Void

    var body: some View {
        let list = store.needsYou
        switch store.proposals {
        case .idle, .loading(previous: nil):
            GlanceCard()
            HStack { Spacer(); ProgressView(); Spacer() }.padding(.vertical, 24)
        case .failed(let error, previous: nil):
            GlanceCard()
            if !store.isOffline {
                Card { RetryNote(text: "I couldn't fetch what needs you.", detail: error) { await store.loadProposals() } }
            }
        default:
            if let hero = list.first {
                VStack(alignment: .leading, spacing: 10) {
                    SectionLabel(text: ProposalList.header)
                    ProposalCard(proposal: hero, open: { open(hero) }, ask: ask)
                        .transition(arrival)
                    ForEach(list.dropFirst()) { p in
                        ProposalRow(proposal: p) { open(p) }
                            .transition(arrival)
                    }
                    Text(HomeCopy.guardrail(queued: store.queuedCount))
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                        .padding(.horizontal, 4)
                }
                GlanceStrip()
            } else {
                GlanceCard()
            }
        }
    }

    /// A new card springs in from the top; an answered one slides away.
    private var arrival: AnyTransition {
        .asymmetric(insertion: .move(edge: .top).combined(with: .opacity), removal: .move(edge: .leading).combined(with: .opacity))
    }
}

/// "Your money" as one line while a finding is the hero: "about 340 000 Ft until payday · ≈ 85 000 Ft a day ›".
private struct GlanceStrip: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        if let g = store.glance.value, let line = HomeCopy.strip(g) {
            NavigationLink {
                MoneyOverviewView()
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: "wallet.bifold").foregroundStyle(Theme.primary)
                    Text(line)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Theme.ink)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .privacySensitive()
                    Spacer(minLength: 4)
                    Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
                }
                .padding(14)
                .cardBackground()
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Safe to spend: \(line)")
            .accessibilityHint("Opens your money charts")
        } else {
            GlanceCard()
        }
    }
}

private struct RecapBanner: View {
    let story: Story
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: 12) {
                Image(systemName: "sparkles")
                    .font(.title3)
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(RoundedRectangle(cornerRadius: Theme.Radius.tile, style: .continuous).fill(Theme.amber))
                VStack(alignment: .leading, spacing: 2) {
                    Text("Your week").font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                    Text(story.title).font(.subheadline).foregroundStyle(Theme.mute).lineLimit(1)
                }
                Spacer()
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
            }
            .padding(14)
            .cardBackground(Theme.sand)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Your week, \(story.title)")
        .accessibilityHint("Opens the weekly recap")
    }
}

private struct ToastOverlay: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        ZStack {
            if let toast = store.decisions.toast {
                ToastView(toast: toast)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
                    .onTapGesture { store.dismissToast() }
                    .task(id: toast.id) {
                        UIAccessibility.post(notification: .announcement, argument: toast.text)
                        try? await Task.sleep(for: .seconds(3))
                        if store.decisions.toast?.id == toast.id { store.dismissToast() }
                    }
            }
        }
        .animation(.snappy, value: store.decisions.toast)
    }
}
