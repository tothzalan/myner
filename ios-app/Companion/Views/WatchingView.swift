import SwiftUI

/// Helpers: the small helpers Otis built for the user from their own payments. Each card leads with
/// what the helper found, says what it does, and that Otis built it. Ones waiting for a yes sit on top
/// with Turn on; reminders follow under "Coming up". (In code and the API these are still "watchers".)
struct WatchingView: View {
    @Environment(AppStore.self) private var store
    @State private var load = LoadState<[Watcher]>.idle
    @State private var cancelError: String?
    @State private var asking = false

    private var watchers: [Watcher] { load.value ?? [] }
    private var waiting: [Watcher] { watchers.filter { $0.state == .preview } }
    private var working: [Watcher] { WatcherCopy.sorted(watchers.filter { $0.state != .preview }) }
    /// Reminders still to come (the server also lists ones shown in the last two days).
    private var upcoming: [Reminder] { (store.reminders.value ?? []).filter { ($0.date ?? .distantPast) > .now } }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    OtisSays(mood: .calm, avatar: 48, text: intro)
                    if let status = statusLine {
                        Text(status).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.primary)
                            .padding(.horizontal, 4)
                    }
                    if let error = load.error, load.value == nil {
                        Card { RetryNote(text: "I couldn't fetch your helpers.", detail: error) { await reload() } }
                    }
                    if load.value != nil && watchers.isEmpty {
                        EmptyHelpers { asking = true }
                    }
                    if !waiting.isEmpty {
                        section("Ready to turn on") {
                            ForEach(waiting) { w in card(w) }
                        }
                    }
                    if !working.isEmpty {
                        section(waiting.isEmpty ? nil : "Working for you") {
                            ForEach(working) { w in card(w) }
                        }
                    }
                    if !upcoming.isEmpty {
                        section(ReminderCopy.sectionTitle) {
                            VStack(spacing: 0) {
                                ForEach(upcoming) { r in
                                    ReminderRow(reminder: r, helper: watchers.first { $0.id == r.watcherId }?.title)
                                        .contextMenu {
                                            Button("Cancel reminder", systemImage: "bell.slash", role: .destructive) {
                                                Task { await cancel(r) }
                                            }
                                        }
                                    if r.id != upcoming.last?.id { Divider().padding(.leading, 64) }
                                }
                            }
                            .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.card))
                            if let cancelError {
                                Text("I couldn't cancel that. \(cancelError)").font(.footnote).foregroundStyle(Theme.warn)
                            }
                            Text(ReminderCopy.footer).font(.footnote).foregroundStyle(Theme.mute).padding(.horizontal, 4)
                        }
                    }
                    ReadOnlyFooter()
                }
                .padding(16)
                .padding(.bottom, 24)
                .animation(.snappy, value: watchers)
            }
            .overlay { if load.isLoading && load.value == nil { ProgressView() } }
            .groundBackground()
            .navigationTitle("Helpers")
            .task(id: store.lastFinishedRun) { await reload() }
            .onChange(of: store.decisions.decided) { Task { await reload() } }
            .refreshable { await reload() }
            .sheet(isPresented: $asking) { AskView(prefill: "Could you build me a helper that ") }
        }
    }

    private var intro: String {
        if load.value == nil { return load.error == nil ? "Let me find my helpers…" : "These are the helpers I built for you." }
        if watchers.isEmpty { return "Little helpers I build from your payments. Each one does one job." }
        return "Little helpers I built from your payments. Each does one job, and you decide which are on."
    }

    /// "2 on · all quiet today", "1 on · 1 has something new"
    private var statusLine: String? {
        let on = watchers.filter { $0.state == .active }
        guard !on.isEmpty else { return nil }
        let new = on.filter { $0.lastResult == .finding }.count
        return "\(on.count) on · " + (new == 0 ? "all quiet" : new == 1 ? "1 has something new" : "\(new) have something new")
    }

    @ViewBuilder private func section<C: View>(_ title: String?, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let title { SectionLabel(text: title).padding(.horizontal, -12).accessibilityAddTraits(.isHeader) }
            content()
        }
    }

    private func card(_ w: Watcher) -> some View {
        HelperCard(watcher: w, offer: offer(for: w)) {
            WatcherDetail(watcher: w, offer: offer(for: w), onChange: { await reload() })
        }
    }

    /// The Home card behind a helper waiting for a yes: Turn on here answers that card.
    private func offer(for w: Watcher) -> Proposal? {
        guard w.state == .preview else { return nil }
        return (store.proposals.value ?? []).first {
            $0.kind == .watcher && $0.watcherId == w.id && ($0.status == .open || $0.status == .queued)
                && !store.decisions.decided.contains($0.id)
        }
    }

    private func reload() async {
        load.send(.start)
        async let r: Void = store.syncReminders()
        async let p: Void = store.loadProposals()
        do { load.send(.succeeded(try await store.api.watchers())) } catch { load.send(.failed(error.localizedDescription)) }
        _ = await (r, p)
    }

    private func cancel(_ r: Reminder) async {
        cancelError = nil
        do { try await store.cancelReminder(r) } catch { cancelError = error.localizedDescription }
    }
}

/// One helper: what it found (big), what it does, when it last looked, who built it. A helper waiting
/// for a yes carries Turn on and Not now right here.
private struct HelperCard<Detail: View>: View {
    let watcher: Watcher
    let offer: Proposal?
    @ViewBuilder let detail: () -> Detail

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            NavigationLink(destination: detail) {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 10) {
                        HelperTile(watcher: watcher, size: 32)
                        Text(watcher.title).font(.headline).foregroundStyle(Theme.ink).lineLimit(1)
                        Spacer(minLength: 4)
                        HelperChip(pill: WatcherCopy.pill(watcher))
                        Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
                    }
                    Text(WatcherCopy.headline(watcher))
                        .font(.system(.title3, design: .rounded, weight: .semibold))
                        .foregroundStyle(watcher.state == .paused ? Theme.mute : Theme.ink)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .privacySensitive()
                    Text(WatcherCopy.doesLine(watcher))
                        .font(.subheadline)
                        .foregroundStyle(Theme.ink)
                        .multilineTextAlignment(.leading)
                    TimelineView(.periodic(from: .now, by: 30)) { ctx in
                        Text(watcher.state == .preview
                            ? WatcherCopy.builtBy(watcher)
                            : WatcherCopy.statusLine(watcher, now: ctx.date) + " · " + WatcherCopy.builtBy(watcher))
                            .font(.caption)
                            .foregroundStyle(watcher.state == .broken ? Theme.amberText : Theme.mute)
                            .multilineTextAlignment(.leading)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)

            if let offer {
                HStack(spacing: 12) {
                    DecisionButton(proposal: offer, decision: .approve, filled: true)
                    NotNowLink(proposal: offer)
                }
            }
        }
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.card))
        .opacity(watcher.state == .paused ? 0.75 : 1)
    }
}

private struct HelperTile: View {
    let watcher: Watcher
    var size: CGFloat = 36

    var body: some View {
        Image(systemName: WatcherCopy.icon(watcher))
            .font(.system(size: size * 0.45, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.26, style: .continuous).fill(watcher.state == .paused ? Theme.mute : Theme.primary))
            .accessibilityHidden(true)
    }
}

/// "On" (green dot), "Something new" (amber), "Not on yet", "Paused", "Fixing".
private struct HelperChip: View {
    let pill: WatcherCopy.Pill

    var body: some View {
        HStack(spacing: 5) {
            if pill == .on || pill == .new {
                Circle().fill(pill == .on ? Color(hex: 0x16A34A) : Theme.amber).frame(width: 7, height: 7)
            }
            Text(WatcherCopy.label(pill))
        }
        .font(.caption.weight(.semibold))
        .foregroundStyle(pill == .new || pill == .fixing ? Theme.amberText : pill == .on ? Theme.primary : Theme.mute)
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Capsule().fill(pill == .on ? Theme.primarySoft : pill == .new || pill == .fixing ? Theme.peach : Theme.ground))
        .fixedSize()
    }
}

/// Before any helper exists: what helpers are, two examples, and a way to ask for one.
private struct EmptyHelpers: View {
    let ask: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("No helpers yet. When I spot a job worth doing every week, I'll build a helper and ask you first.")
                .font(.body)
                .foregroundStyle(Theme.ink)
            SectionLabel(text: "Examples").padding(.horizontal, -12)
            example("arrow.triangle.2.circlepath", "Subscription check", "Tells you when a regular payment goes up.")
            example("calendar.badge.clock", "Safe to spend", "What you can spend each day until payday.")
            Button("Ask Otis for one", systemImage: "bubble.left.fill", action: ask)
                .buttonStyle(PrimaryButtonStyle(filled: false))
                .padding(.top, 4)
        }
    }

    private func example(_ icon: String, _ title: String, _ text: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(Theme.primary)
                .frame(width: 32, height: 32)
                .background(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.primary.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [3, 3])))
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(text).font(.footnote).foregroundStyle(Theme.mute)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 16).strokeBorder(Theme.ink.opacity(0.08), style: StrokeStyle(lineWidth: 1, dash: [4, 4])))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Example: \(title). \(text)")
    }
}

private struct ReadOnlyFooter: View {
    var body: some View {
        Label(WatcherCopy.readOnly, systemImage: "lock.fill")
            .font(.footnote)
            .foregroundStyle(Theme.mute)
            .padding(.horizontal, 4)
            .padding(.top, 4)
    }
}

private struct ReminderRow: View {
    let reminder: Reminder
    let helper: String?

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
                if let helper {
                    Text("From \(helper)").font(.caption).foregroundStyle(Theme.primary)
                } else if !reminder.because.isEmpty {
                    Text(reminder.because).font(.caption).foregroundStyle(Theme.mute).lineLimit(2)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// One helper in full: what it found, what it does, why Otis built it, what it can and can't do,
/// its chart, what it has found so far, and its controls.
private struct WatcherDetail: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State var watcher: Watcher
    let offer: Proposal?
    let onChange: () async -> Void
    @State private var action: ActionState = .idle
    @State private var confirmRemove = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                hero
                box("What I do") {
                    Text(watcher.promise).font(Theme.otisBody).foregroundStyle(Theme.ink)
                }
                box("Why I built this") {
                    VStack(alignment: .leading, spacing: 8) {
                        if let because = watcher.because?.trimmingCharacters(in: .whitespacesAndNewlines), !because.isEmpty {
                            Text(because).font(.body).foregroundStyle(Theme.ink)
                        }
                        Label(WatcherCopy.builtFrom(watcher), systemImage: "sparkles")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(Theme.primary)
                        Text(WatcherCopy.howItWorks).font(.footnote).foregroundStyle(Theme.mute)
                    }
                }
                box("What I can and can't do") {
                    VStack(alignment: .leading, spacing: 10) {
                        let rows = WatcherCopy.details(watcher, frequency: store.settings.effective.frequency)
                        ForEach(Array(rows.enumerated()), id: \.offset) { i, d in
                            if i > 0 { Divider() }
                            VStack(alignment: .leading, spacing: 3) {
                                Text(d.label).font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
                                Text(d.value).font(.body).foregroundStyle(Theme.ink)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                if let chart = watcher.dashboard {
                    box("The picture") {
                        VStack(alignment: .leading, spacing: 8) {
                            DashboardChart(name: chart, compact: true)
                            NavigationLink("Open full screen") { DashboardView(name: chart, title: watcher.title) }
                                .font(.subheadline.weight(.semibold))
                        }
                    }
                }
                box("What I've found") { found }
                if watcher.state != .preview { controls }
                if case .failed(let label, let reason) = action {
                    HStack {
                        Text("\(label) didn't work. \(reason)").font(.footnote).foregroundStyle(Theme.warn)
                        Spacer()
                        Button("OK") { action.send(.dismiss) }.font(.footnote)
                    }
                }
            }
            .padding(16)
            .padding(.bottom, 24)
        }
        .groundBackground()
        .navigationTitle(watcher.title)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { _ = await reload() }
        .task { _ = await reload() }
        .onChange(of: store.decisions.decided) {
            Task {
                let stillThere = await reload()
                await onChange()
                if !stillThere { dismiss() }  // "Not now" on a helper that wasn't on removes it
            }
        }
        .confirmationDialog("Remove \(watcher.title)?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove helper", role: .destructive) { Task { await remove() } }
        } message: {
            Text("I'll stop doing this. What I've learned stays in my notes.")
        }
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                HelperTile(watcher: watcher, size: 40)
                Spacer()
                HelperChip(pill: WatcherCopy.pill(watcher))
            }
            Text(WatcherCopy.headline(watcher))
                .font(.system(.title2, design: .rounded, weight: .bold))
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive()
            TimelineView(.periodic(from: .now, by: 30)) { ctx in
                Text(WatcherCopy.statusLine(watcher, now: ctx.date))
                    .font(.subheadline)
                    .foregroundStyle(watcher.state == .broken ? Theme.amberText : Theme.mute)
            }
            if let offer, watcher.state == .preview {
                HStack(spacing: 12) {
                    DecisionButton(proposal: offer, decision: .approve, filled: true)
                    NotNowLink(proposal: offer)
                }
                .padding(.top, 4)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.card))
        .accessibilityElement(children: .contain)
    }

    /// Findings first, quiet checks collapsed into one line, "checks" rather than "runs".
    @ViewBuilder private var found: some View {
        let runs = watcher.recentRuns
        let findings = runs.filter { $0.result == .finding }
        let quiet = runs.count - findings.count
        VStack(alignment: .leading, spacing: 10) {
            if let tally = WatcherCopy.tally(watcher) {
                Text(tally).font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
            }
            if runs.isEmpty {
                Text(watcher.state == .preview ? "Turn it on and I'll start checking." : "The first check is coming.")
                    .foregroundStyle(Theme.mute)
            }
            ForEach(Array(findings.enumerated()), id: \.offset) { _, run in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: "sparkle").foregroundStyle(Theme.amber)
                    Text(run.summary.isEmpty ? "Found something new" : run.summary).foregroundStyle(Theme.ink)
                    Spacer()
                    RelativeTime(date: run.date).font(.caption).foregroundStyle(Theme.mute)
                }
                .accessibilityElement(children: .combine)
            }
            if quiet > 0 {
                Label(quiet == 1 ? "Checked once more, nothing new" : "Checked \(quiet) more times, nothing new", systemImage: "checkmark.circle")
                    .font(.subheadline)
                    .foregroundStyle(Theme.mute)
            }
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionLabel(text: "Settings").padding(.horizontal, -12)
            VStack(spacing: 0) {
                Toggle(isOn: Binding(
                    get: { watcher.state == .active || watcher.state == .broken },
                    set: { on in Task { await apply(on ? "Turning on" : "Pausing", WatcherPatch(state: on ? .active : .paused)) } }
                )) {
                    Label("Helper is on", systemImage: "power")
                }
                .tint(Theme.primary)
                .disabled(action.isRunning || watcher.state == .broken)
                .padding(14)
                Divider().padding(.leading, 14)
                VStack(alignment: .leading, spacing: 8) {
                    Text("How often").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    Picker("How often", selection: Binding(
                        get: { watcher.frequency },
                        set: { f in Task { await apply("Changing how often", WatcherPatch(frequency: f)) } }
                    )) {
                        Text("As planned").tag(Watcher.Frequency.normal)
                        Text("Less often").tag(Watcher.Frequency.less)
                    }
                    .pickerStyle(.segmented)
                    .disabled(action.isRunning)
                    Text(WatcherCopy.lessOftenCaption).font(.footnote).foregroundStyle(Theme.mute)
                }
                .padding(14)
                Divider().padding(.leading, 14)
                Button(role: .destructive) {
                    confirmRemove = true
                } label: {
                    HStack {
                        Label("Remove helper", systemImage: "trash")
                        Spacer()
                        if action.isRunning("Remove") { ProgressView() }
                    }
                }
                .disabled(action.isRunning)
                .padding(14)
            }
            .background(RoundedRectangle(cornerRadius: 16).fill(Theme.card))
        }
    }

    private func box<C: View>(_ title: String, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionLabel(text: title).padding(.horizontal, -12)
            content()
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 16).fill(Theme.card))
        }
    }

    /// False once the helper is gone.
    private func reload() async -> Bool {
        guard let fresh = try? await store.api.watcher(watcher.id) else { return false }
        watcher = fresh
        return true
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
