import SwiftUI

/// Home: Otis's line, the one number, what needs you (at most three), the weekly recap banner,
/// Otis's live work while he works, and an "Ask Otis anything" bar.
struct HomeView: View {
    @Environment(AppStore.self) private var store
    @State private var detail: Proposal?
    @State private var asking: AskRequest?
    @State private var recapOpen: Story?

    struct AskRequest: Identifiable {
        let id = UUID()
        let prefill: String
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    OtisHeadline()
                    GlanceCard()
                    if let recap = store.recap, !recap.seen {
                        RecapBanner(story: recap) { recapOpen = recap }
                    }
                    ActivitySlot()
                    NeedsYouSection(open: { detail = $0 })
                    if case .offline(let reason) = store.connection {
                        Card { RetryNote(text: "I can't reach the server right now.", detail: reason) { await store.refresh() } }
                    }
                }
                .padding(16)
                .padding(.bottom, 24)
            }
            .groundBackground()
            .navigationTitle(greeting)
            .toolbar {
                #if DEBUG
                // Demo triggers hide behind a long-press on the status pill, so the first screen has no
                // unlabeled tool in it.
                ToolbarItem(placement: .topBarTrailing) { DemoMenu() }
                #else
                ToolbarItem(placement: .topBarTrailing) { ConnectionPill() }
                #endif
            }
            .refreshable {
                await store.refresh()
                await store.loadRecap()
            }
            .safeAreaInset(edge: .bottom) {
                AskBar { asking = AskRequest(prefill: "") }
                    .background(alignment: .bottom) {
                        LinearGradient(
                            stops: [.init(color: Theme.ground.opacity(0), location: 0), .init(color: Theme.ground, location: 0.35)],
                            startPoint: .top, endPoint: .bottom
                        )
                        .padding(.top, -24)
                        .ignoresSafeArea(edges: .bottom)
                    }
            }
            .overlay(alignment: .bottom) { ToastOverlay().padding(.bottom, 72) }
            .animation(.snappy, value: store.activity)
            .animation(.snappy, value: store.needsYou)
            .task(id: store.lastFinishedRun) { await store.loadRecap() }
            .sheet(item: $detail) { p in
                ProposalDetailSheet(proposal: p) { prefill in
                    // Let the detail sheet close before the chat opens.
                    Task { @MainActor in
                        try? await Task.sleep(for: .milliseconds(450))
                        asking = AskRequest(prefill: prefill)
                    }
                }
                .presentationDragIndicator(.visible)
            }
            .sheet(item: $asking) { req in AskView(prefill: req.prefill) }
            .fullScreenCover(item: $recapOpen) { story in RecapStoryView(story: story) }
        }
    }

    private var greeting: String {
        let h = Calendar.current.component(.hour, from: .now)
        let part = h < 12 ? "Morning" : h < 18 ? "Afternoon" : "Evening"
        return "\(part), \(store.displayName)"
    }
}

/// Otis's own line (glance.headline) with his mood.
private struct OtisHeadline: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        switch store.glance {
        case .idle, .loading(previous: nil):
            OtisSays(mood: .thinking, avatar: 52, text: "Let me look…").redacted(reason: .placeholder)
        case .failed(_, previous: nil):
            OtisSays(mood: .calm, avatar: 52, text: store.needsYou.isEmpty ? ProposalList.calm : "A few things need you.")
        default:
            if let g = store.glance.value {
                OtisSays(mood: OtisView.Mood(g.mood), avatar: 52, text: g.headline)
            }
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

/// "Needs you": up to three cards, or a calm Otis (unless Otis's headline already says all is calm).
private struct NeedsYouSection: View {
    @Environment(AppStore.self) private var store
    let open: (Proposal) -> Void

    /// What `OtisHeadline` is showing, or nil while it loads.
    private var headline: String? {
        if let g = store.glance.value { return g.headline }
        if case .failed = store.glance { return store.needsYou.isEmpty ? ProposalList.calm : nil }
        return nil
    }

    var body: some View {
        let list = store.needsYou
        switch store.proposals {
        case .idle, .loading(previous: nil):
            HStack { Spacer(); ProgressView(); Spacer() }.padding(.vertical, 24)
        case .failed(let error, previous: nil):
            if !store.isOffline {
                Card { RetryNote(text: "I couldn't fetch what needs you.", detail: error) { await store.loadProposals() } }
            }
        default:
            if list.isEmpty {
                if !store.activity.isBusy && !store.isPaused && ProposalList.showsCalmCard(headline: headline) {
                    Card(fill: Theme.peach) {
                        HStack(spacing: 12) {
                            OtisView(mood: .calm, size: 64)
                            Text(ProposalList.calm)
                                .font(Theme.otis(18))
                                .foregroundStyle(Theme.ink)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
            } else {
                VStack(alignment: .leading, spacing: 10) {
                    SectionLabel(text: ProposalList.header)
                    ForEach(list) { p in
                        ProposalCard(proposal: p) { open(p) }
                            .transition(.asymmetric(insertion: .opacity, removal: .move(edge: .leading).combined(with: .opacity)))
                    }
                }
            }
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

/// The bar at the bottom of Home that opens the chat.
private struct AskBar: View {
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack {
                Text("Ask Otis anything").foregroundStyle(Theme.mute)
                Spacer()
                Image(systemName: "arrow.up.circle.fill").font(.title2).foregroundStyle(Theme.primary)
            }
            .padding(.leading, 16)
            .padding(.trailing, 8)
            .frame(minHeight: 48)
            .background(Capsule().fill(Theme.card).shadow(color: Theme.ink.opacity(0.08), radius: 8, y: 2))
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .accessibilityLabel("Ask Otis anything")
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

/// Dev triggers that drive the real backend pipeline. Debug builds only.
private struct DemoMenu: View {
    @Environment(AppStore.self) private var store
    @State private var confirmReset = false

    var body: some View {
        Menu {
            Section("Wake Otis") {
                trigger("Payday lands", icon: "eurosign.circle") { _ = try await $0.devSalary(amount: 3240) }
                trigger("Price rise", icon: "arrow.up.right.circle") { try await $0.devPriceRise() }
                trigger("Sync bank", icon: "arrow.triangle.2.circlepath") { _ = try await $0.syncBank() }
                trigger("Run scheduled check-ins", icon: "clock") { _ = try await $0.devFireSchedules() }
                trigger("Run recap", icon: "sparkles") { try await $0.devRecap() }
            }
            Section {
                Button("Start over", systemImage: "arrow.counterclockwise", role: .destructive) { confirmReset = true }
            }
        } label: {
            if store.action.isRunning {
                ProgressView()
            } else {
                ConnectionPill()
            }
        } primaryAction: {}
        .disabled(store.action.isRunning)
        .confirmationDialog("Start over?", isPresented: $confirmReset, titleVisibility: .visible) {
            Button("Forget everything and start over", role: .destructive) { Task { await store.startOver() } }
        } message: {
            Text("Otis forgets this user on the local backend: memory, automations, cards and the bank connection.")
        }
        .alert(
            failedTitle,
            isPresented: Binding(get: { failedTitle != "" }, set: { if !$0 { store.dismissActionError() } })
        ) {
            Button("OK") { store.dismissActionError() }
        } message: {
            if case .failed(_, let reason) = store.action { Text(reason) }
        }
    }

    private var failedTitle: String {
        if case .failed(let label, _) = store.action { return "\(label) didn't work" }
        return ""
    }

    private func trigger(_ title: String, icon: String, _ call: @escaping @Sendable (APIClient) async throws -> Void) -> some View {
        Button(title, systemImage: icon) {
            Task {
                await store.run(title, call)
                await store.loadRecap()
            }
        }
        .disabled(store.activity.isBusy)
    }
}
