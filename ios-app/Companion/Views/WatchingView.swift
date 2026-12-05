import SwiftUI

/// "What I'm watching for you": each watcher as a promise in Otis's voice, with its last run even
/// when it found nothing.
struct WatchingView: View {
    @Environment(AppStore.self) private var store
    @State private var load = LoadState<[Watcher]>.idle

    @State private var cancelError: String?

    private var watchers: [Watcher] { load.value ?? [] }
    /// Reminders still to come (the server also lists ones shown in the last two days).
    private var upcoming: [Reminder] { (store.reminders.value ?? []).filter { ($0.date ?? .distantPast) > .now } }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    OtisSays(mood: .calm, avatar: 48, text: intro)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets())
                }
                if let error = load.error {
                    Section {
                        RetryNote(text: "I couldn't fetch what I'm watching.", detail: error) { await reload() }
                    }
                }
                if !watchers.isEmpty {
                    Section {
                        ForEach(watchers) { w in
                            NavigationLink {
                                WatcherDetail(watcher: w, onChange: { await reload() })
                            } label: {
                                WatcherRow(watcher: w)
                            }
                        }
                    }
                }
                if !upcoming.isEmpty {
                    Section {
                        ForEach(upcoming) { r in
                            ReminderRow(reminder: r)
                                .swipeActions {
                                    Button("Cancel", role: .destructive) { Task { await cancel(r) } }
                                }
                        }
                        if let cancelError {
                            Text("I couldn't cancel that. \(cancelError)").font(.footnote).foregroundStyle(Theme.warn)
                        }
                    } header: {
                        Text(ReminderCopy.sectionTitle)
                    } footer: {
                        Text(ReminderCopy.footer)
                    }
                }
            }
            .overlay { if load.isLoading && load.value == nil { ProgressView() } }
            .scrollContentBackground(.hidden)
            .groundBackground()
            .navigationTitle("Watching")
            .task(id: store.lastFinishedRun) { await reload() }
            .refreshable { await reload() }
        }
    }

    private var intro: String {
        if load.value == nil { return load.error == nil ? "Let me check my list…" : "Here's what I'm watching for you." }
        if watchers.isEmpty {
            return "I'm not watching anything yet. When I spot something worth keeping an eye on, I'll ask you first."
        }
        return "What I'm watching for you. If nothing changes, you won't hear from me."
    }

    private func reload() async {
        load.send(.start)
        async let r: Void = store.syncReminders()
        do { load.send(.succeeded(try await store.api.watchers())) } catch { load.send(.failed(error.localizedDescription)) }
        await r
    }

    private func cancel(_ r: Reminder) async {
        cancelError = nil
        do { try await store.cancelReminder(r) } catch { cancelError = error.localizedDescription }
    }
}

private struct ReminderRow: View {
    let reminder: Reminder

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "bell.fill")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 36, height: 36)
                .background(RoundedRectangle(cornerRadius: 9).fill(Theme.amber))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(ReminderCopy.when(reminder)).font(.caption.weight(.semibold)).foregroundStyle(Theme.mute)
                Text(reminder.title).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(reminder.body).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

private struct WatcherRow: View {
    let watcher: Watcher

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            WatcherTile(watcher: watcher)
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(watcher.title).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                    if let pill = WatcherCopy.pill(watcher) { WatcherPill(pill: pill) }
                }
                Text(watcher.promise).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
                TimelineView(.periodic(from: .now, by: 30)) { ctx in
                    Text(WatcherCopy.lastLine(watcher, now: ctx.date))
                        .font(.caption)
                        .lineLimit(2)
                        .foregroundStyle(watcher.state == .broken ? Theme.amberText : Theme.mute)
                }
            }
        }
        .padding(.vertical, 4)
        .opacity(watcher.state == .paused ? 0.6 : 1)
        .accessibilityElement(children: .combine)
    }
}

private struct WatcherTile: View {
    let watcher: Watcher
    var body: some View {
        Image(systemName: WatcherCopy.icon(watcher))
            .font(.system(size: 16, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 36, height: 36)
            .background(RoundedRectangle(cornerRadius: 9).fill(watcher.state == .paused ? Theme.mute : Theme.primary))
            .accessibilityHidden(true)
    }
}

private struct WatcherPill: View {
    let pill: WatcherCopy.Pill
    var body: some View {
        Pill(text: WatcherCopy.label(pill), tone: pill == .fixing ? .attention : .quiet)
    }
}

/// One watcher: its promise, recent runs, its chart, and Pause / Less often / Remove.
private struct WatcherDetail: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State var watcher: Watcher
    let onChange: () async -> Void
    @State private var action: ActionState = .idle
    @State private var confirmRemove = false

    var body: some View {
        List {
            Section {
                HStack(alignment: .top, spacing: 12) {
                    WatcherTile(watcher: watcher)
                    VStack(alignment: .leading, spacing: 6) {
                        Text(watcher.promise).font(Theme.otisBody).foregroundStyle(Theme.ink)
                        if let pill = WatcherCopy.pill(watcher) { WatcherPill(pill: pill) }
                        if watcher.state == .broken {
                            Text("I'm fixing this one. It'll be back on its own.").font(.footnote).foregroundStyle(Theme.amberText)
                        }
                        if watcher.state == .preview {
                            Text("This one starts when you say yes to it on Home.").font(.footnote).foregroundStyle(Theme.mute)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
            }

            Section("Recent runs") {
                if watcher.recentRuns.isEmpty {
                    Text(watcher.state == .preview ? "Not run yet." : "No runs yet. The first one is coming.").foregroundStyle(Theme.mute)
                }
                ForEach(Array(watcher.recentRuns.enumerated()), id: \.offset) { _, run in
                    HStack(alignment: .firstTextBaseline) {
                        Image(systemName: icon(run.result)).foregroundStyle(run.result == .finding ? Theme.amber : Theme.primary)
                        Text(run.summary.isEmpty ? "Nothing new" : run.summary)
                        Spacer()
                        RelativeTime(date: run.date).font(.caption).foregroundStyle(Theme.mute)
                    }
                    .accessibilityElement(children: .combine)
                }
            }

            if let chart = watcher.dashboard {
                Section("Chart I made") {
                    DashboardChart(name: chart)
                        .frame(height: 280)
                        .listRowInsets(EdgeInsets())
                    NavigationLink("Open full screen") { DashboardView(name: chart, title: watcher.title) }
                }
            }

            Section {
                if watcher.state != .preview {
                    control(watcher.state == .paused ? "Resume" : "Pause", icon: watcher.state == .paused ? "play.fill" : "pause.fill") {
                        WatcherPatch(state: watcher.state == .paused ? .active : .paused)
                    }
                }
                control(watcher.frequency == .less ? "Normal" : "Less often", icon: "tortoise.fill") {
                    WatcherPatch(frequency: watcher.frequency == .less ? .normal : .less)
                }
                Button(role: .destructive) {
                    confirmRemove = true
                } label: {
                    Label("Remove", systemImage: "trash")
                }
                .disabled(action.isRunning)
            } footer: {
                Text(WatcherCopy.lessOftenCaption + (watcher.frequency == .less ? " This one is on less often." : ""))
            }

            if case .failed(let label, let reason) = action {
                Section {
                    HStack {
                        Text("\(label) didn't work. \(reason)").font(.footnote).foregroundStyle(Theme.warn)
                        Spacer()
                        Button("OK") { action.send(.dismiss) }.font(.footnote)
                    }
                }
            }
        }
        .scrollContentBackground(.hidden)
        .groundBackground()
        .navigationTitle(watcher.title)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await reload() }
        .task { await reload() }
        .confirmationDialog("Remove \(watcher.title)?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { Task { await remove() } }
        } message: {
            Text("I'll stop watching this. What I've learned stays in my notes.")
        }
    }

    private func icon(_ r: Watcher.Result) -> String {
        switch r {
        case .quiet: "checkmark.circle"
        case .finding: "exclamationmark.circle.fill"
        case .error: "arrow.uturn.left.circle"
        }
    }

    private func control(_ label: String, icon: String, _ patch: @escaping () -> WatcherPatch) -> some View {
        Button {
            Task { await apply(label, patch()) }
        } label: {
            HStack {
                Label(label, systemImage: icon)
                Spacer()
                if action.isRunning(label) { ProgressView() }
            }
        }
        .disabled(action.isRunning)
    }

    private func reload() async {
        if let fresh = try? await store.api.watcher(watcher.id) { watcher = fresh }
    }

    private func apply(_ label: String, _ patch: WatcherPatch) async {
        guard action.send(.start(label)) else { return }
        do {
            watcher = try await store.api.patchWatcher(watcher.id, patch)
            action.send(.succeeded)
            await onChange()
        } catch {
            action.send(.failed(error.localizedDescription))
        }
    }

    private func remove() async {
        guard action.send(.start("Remove")) else { return }
        do {
            try await store.api.deleteWatcher(watcher.id)
            action.send(.succeeded)
            await onChange()
            dismiss()
        } catch {
            action.send(.failed(error.localizedDescription))
        }
    }
}
