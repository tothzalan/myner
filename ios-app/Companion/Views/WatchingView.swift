import SwiftUI

/// Automations: small jobs Otis set up from the user's payments, shown the way Shortcuts shows
/// automations: each card has its latest result, When it runs, Then what it does, and an on/off switch.
/// Ones waiting for a yes sit on top with Turn on; ideas to ask for and upcoming reminders follow.
/// (In code and the API these are still "watchers".)
struct WatchingView: View {
    @Environment(AppStore.self) private var store
    @State private var load = LoadState<[Watcher]>.idle
    @State private var cancelError: String?
    @State private var asking: AskRequest?
    @State private var toggling: Set<String> = []
    @State private var toggleError: String?
    @State private var summary: WatchingSummary?
    @State private var facts: FirstLookFacts?

    struct AskRequest: Identifiable {
        let id = UUID()
        let prefill: String
    }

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
                    if let header {
                        Text(header)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(Theme.ink)
                            .padding(.horizontal, 4)
                            .privacySensitive()
                    }
                    if let status = statusLine {
                        Text(status).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.primary)
                            .padding(.horizontal, 4)
                    }
                    if let error = load.error, load.value == nil {
                        Card { RetryNote(text: "I couldn't fetch your automations.", detail: error) { await reload() } }
                    }
                    if let toggleError {
                        Text("I couldn't switch that. \(toggleError)").font(.footnote).foregroundStyle(Theme.warn)
                    }
                    if !waiting.isEmpty {
                        section("Ready to turn on") {
                            ForEach(waiting) { w in card(w) }
                        }
                    }
                    if !working.isEmpty {
                        section(waiting.isEmpty ? nil : "Running") {
                            ForEach(working) { w in card(w) }
                        }
                    }
                    if load.value != nil {
                        let ideas = WatcherCopy.ideas(excluding: watchers)
                        if !ideas.isEmpty {
                            section(watchers.isEmpty ? "Start with one of these" : "More ideas") {
                                IdeaGallery(ideas: ideas) { asking = AskRequest(prefill: $0.prompt) }
                            }
                        }
                    }
                    if !upcoming.isEmpty {
                        section(ReminderCopy.sectionTitle) {
                            VStack(spacing: 0) {
                                ForEach(upcoming) { r in
                                    ReminderRow(reminder: r, from: watchers.first { $0.id == r.watcherId }?.title)
                                        .contextMenu {
                                            Button("Cancel reminder", systemImage: "bell.slash", role: .destructive) {
                                                Task { await cancel(r) }
                                            }
                                        }
                                    if r.id != upcoming.last?.id { Divider().padding(.leading, 64) }
                                }
                            }
                            .cardBackground()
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
            .navigationTitle("Automations")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("New automation", systemImage: "plus") { asking = AskRequest(prefill: WatcherCopy.askPrefill) }
                }
            }
            .task(id: store.lastFinishedRun) { await reload() }
            .onChange(of: store.decisions.decided) { Task { await reload() } }
            .refreshable { await reload() }
            .sheet(item: $asking) { req in AskView(prefill: req.prefill) }
        }
    }

    /// "I'm watching 14 payees and 2 accounts. Found so far: 46,800 Ft a year." From the server's summary
    /// when it has one, else counted from what the app already has (no money figure then).
    private var header: String? {
        let accounts = (store.sources.value ?? []).reduce(0) { $0 + $1.accounts.count }
        let payees = (store.firstLookFacts ?? facts)?.recurring?.count
        return WatcherCopy.watchingHeader(
            payees: summary?.payees ?? payees,
            accounts: summary?.accounts ?? (accounts > 0 ? accounts : nil),
            foundYearly: summary?.foundYearly,
            currency: summary?.currency ?? store.glance.value?.currency
        )
    }

    private var intro: String {
        if load.value == nil { return load.error == nil ? "Let me find your automations…" : "These are the automations I set up for you." }
        if watchers.isEmpty { return "No automations yet. Pick an idea below, or tell me what you want checked, and I'll set it up." }
        return "Automations I set up from your payments. Each runs on its own, and you decide which are on."
    }

    /// "2 on · all quiet", "1 on · 1 has something new"
    private var statusLine: String? {
        let on = watchers.filter { $0.state == .active }
        guard !on.isEmpty else { return nil }
        let new = on.filter { $0.lastResult == .finding }.count
        return "\(on.count) on · " + (new == 0 ? "all quiet" : new == 1 ? "1 has something new" : "\(new) have something new")
    }

    @ViewBuilder private func section<C: View>(_ title: String?, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let title { SectionLabel(text: title) }
            content()
        }
    }

    private func card(_ w: Watcher) -> some View {
        AutomationCard(
            watcher: w,
            offer: offer(for: w),
            busy: toggling.contains(w.id),
            onToggle: { on in Task { await toggle(w, on: on) } }
        ) {
            WatcherDetail(watcher: w, offer: offer(for: w), onChange: { await reload() })
        }
    }

    /// The Home card behind an automation waiting for a yes: Turn on here answers that card.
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
        // Both are optional extras for the header: an older server without them just shows less.
        summary = try? await store.api.watchingSummary()
        if summary?.payees == nil, store.firstLookFacts == nil { facts = try? await store.api.firstLookFacts() }
    }

    /// The card's switch: on (active) or paused. The list updates from the server's answer.
    private func toggle(_ w: Watcher, on: Bool) async {
        guard !toggling.contains(w.id) else { return }
        toggling.insert(w.id)
        toggleError = nil
        defer { toggling.remove(w.id) }
        do {
            let fresh = try await store.api.patchWatcher(w.id, WatcherPatch(state: on ? .active : .paused))
            if var list = load.value, let i = list.firstIndex(where: { $0.id == w.id }) {
                list[i] = fresh
                load.send(.succeeded(list))
            }
        } catch {
            toggleError = error.localizedDescription
        }
    }

    private func cancel(_ r: Reminder) async {
        cancelError = nil
        do { try await store.cancelReminder(r) } catch { cancelError = error.localizedDescription }
    }
}

/// One automation: title and switch, what it found (big), When and Then, when it last and next runs.
/// One waiting for a yes carries Turn on and Not now instead of the switch.
private struct AutomationCard<Detail: View>: View {
    let watcher: Watcher
    let offer: Proposal?
    let busy: Bool
    let onToggle: (Bool) -> Void
    @ViewBuilder let detail: () -> Detail

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                NavigationLink(destination: detail) {
                    HStack(spacing: 10) {
                        AutomationTile(watcher: watcher, size: 32)
                        Text(watcher.title).font(.headline).foregroundStyle(Theme.ink).lineLimit(1)
                        Spacer(minLength: 4)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                StateChip(pill: WatcherCopy.pill(watcher))
                if watcher.state != .preview {
                    OnSwitch(watcher: watcher, busy: busy, onToggle: onToggle)
                }
            }

            NavigationLink(destination: detail) {
                VStack(alignment: .leading, spacing: 10) {
                    Text(WatcherCopy.headline(watcher))
                        .font(.system(.title3, design: .rounded, weight: .semibold))
                        .foregroundStyle(watcher.state == .paused ? Theme.mute : Theme.ink)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .privacySensitive()
                    WhenThen(watcher: watcher)
                    if let made = WatcherCopy.provenance(watcher) {
                        Text(made)
                            .font(.caption)
                            .foregroundStyle(Theme.mute)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    TimelineView(.periodic(from: .now, by: 30)) { ctx in
                        Text(watcher.state == .preview
                            ? (WatcherCopy.provenance(watcher) == nil ? WatcherCopy.builtBy(watcher) : WatcherCopy.statusLine(watcher, now: ctx.date))
                            : WatcherCopy.statusLine(watcher, now: ctx.date))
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
        .cardBackground()
        .opacity(watcher.state == .paused ? 0.8 : 1)
    }
}

/// The on/off switch: on means active; off means paused. Disabled while Otis fixes a broken one.
private struct OnSwitch: View {
    let watcher: Watcher
    let busy: Bool
    let onToggle: (Bool) -> Void

    var body: some View {
        Toggle(
            "\(watcher.title) is on",
            isOn: Binding(get: { watcher.state == .active || watcher.state == .broken }, set: { onToggle($0) })
        )
        .labelsHidden()
        .tint(Theme.primary)
        .disabled(busy || watcher.state == .broken)
        .overlay { if busy { ProgressView().controlSize(.small) } }
    }
}

/// "When ⏰ 💳 Once a week and when new payments come in / Then Compare your subscriptions…"
private struct WhenThen: View {
    let watcher: Watcher

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            row("When") {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    HStack(spacing: 3) {
                        ForEach(WatcherCopy.whenIcons(watcher), id: \.self) { Image(systemName: $0) }
                    }
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.primary)
                    .accessibilityHidden(true)
                    Text(WatcherCopy.whenLine(watcher))
                }
            }
            row("Then") { Text(WatcherCopy.thenLine(watcher)) }
        }
        .font(.subheadline)
        .foregroundStyle(Theme.ink)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground(Theme.ground, radius: Theme.Radius.inner)
    }

    private func row<C: View>(_ label: String, @ViewBuilder _ content: () -> C) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(label)
                .font(.caption.weight(.bold))
                .foregroundStyle(Theme.mute)
                .frame(width: 38, alignment: .leading)
            content()
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}

private struct AutomationTile: View {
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

/// "On" (green dot), "Something new" (amber), "Not on yet", "Paused", "Fixing". On the list the switch
/// already says on or off, so "On" and "Paused" are only shown on the detail page.
private struct StateChip: View {
    let pill: WatcherCopy.Pill
    var always = false

    var body: some View {
        if always || !(pill == .on || pill == .paused) {
            Pill(
                text: WatcherCopy.label(pill),
                tone: pill == .on ? .good : pill == .new || pill == .fixing ? .attention : .quiet,
                dot: pill == .on || pill == .new
            )
        }
    }
}

/// Ready-made automations to ask Otis for, each as When / Then. Tapping one opens the chat with it written.
private struct IdeaGallery: View {
    let ideas: [WatcherCopy.Idea]
    let pick: (WatcherCopy.Idea) -> Void

    var body: some View {
        VStack(spacing: 10) {
            ForEach(ideas) { idea in
                Button { pick(idea) } label: {
                    HStack(alignment: .top, spacing: 12) {
                        Image(systemName: idea.icon)
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(Theme.primary)
                            .frame(width: 32, height: 32)
                            .background(RoundedRectangle(cornerRadius: Theme.Radius.tile, style: .continuous).fill(Theme.primarySoft))
                        VStack(alignment: .leading, spacing: 3) {
                            Text(idea.title).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                            Text("\(idea.when), \(idea.then.lowercasedFirst)").font(.footnote).foregroundStyle(Theme.mute)
                        }
                        .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        Image(systemName: "plus.circle.fill").font(.title3).foregroundStyle(Theme.primary)
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .cardBackground(Theme.card.opacity(0.6), radius: Theme.Radius.inner)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Set up \(idea.title). When \(idea.when), then \(idea.then).")
            }
        }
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
    let from: String?

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "bell.fill")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 36, height: 36)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.tile, style: .continuous).fill(Theme.amber))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(ReminderCopy.when(reminder)).font(.caption.weight(.semibold)).foregroundStyle(Theme.mute)
                Text(reminder.title).font(.body.weight(.semibold)).foregroundStyle(Theme.ink)
                Text(reminder.body).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
                if let from {
                    Text("From \(from)").font(.caption).foregroundStyle(Theme.primary)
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

/// One automation in full: its result and Run now, When / Then, why Otis built it, what it can and
/// can't do, its chart, the run log, and its settings.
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
                box("How it works") {
                    VStack(alignment: .leading, spacing: 10) {
                        WhenThen(watcher: watcher)
                        Text(WatcherCopy.howItWorks).font(.footnote).foregroundStyle(Theme.mute)
                    }
                }
                box("Why I built this") {
                    VStack(alignment: .leading, spacing: 8) {
                        if let because = watcher.because?.trimmingCharacters(in: .whitespacesAndNewlines), !because.isEmpty {
                            Text(because).font(.body).foregroundStyle(Theme.ink)
                        }
                        Label(WatcherCopy.builtFrom(watcher), systemImage: "sparkles")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(Theme.primary)
                    }
                }
                box("What it can and can't do") {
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
                box("Run log") { runLog }
                if watcher.state != .preview { controls }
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
                if !stillThere { dismiss() }  // "Not now" on one that wasn't on removes it
            }
        }
        .confirmationDialog("Remove \(watcher.title)?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove automation", role: .destructive) { Task { await remove() } }
        } message: {
            Text("I'll stop running it. What I've learned stays in my notes.")
        }
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                AutomationTile(watcher: watcher, size: 40)
                Spacer()
                StateChip(pill: WatcherCopy.pill(watcher), always: true)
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
            } else if watcher.state == .active {
                Button {
                    Task { await runNow() }
                } label: {
                    HStack(spacing: 8) {
                        if action.isRunning("Run now") {
                            ProgressView().tint(Theme.primary)
                            Text("Running…")
                        } else {
                            Image(systemName: "play.fill")
                            Text("Run now")
                        }
                    }
                }
                .buttonStyle(PrimaryButtonStyle(filled: false))
                .disabled(action.isRunning)
                .padding(.top, 4)
            }
            if case .failed(let label, let reason) = action {
                HStack(alignment: .firstTextBaseline) {
                    Text(label == "Run now" ? reason : "\(label) didn't work. \(reason)")
                        .font(.footnote)
                        .foregroundStyle(Theme.warn)
                    Spacer()
                    Button("OK") { action.send(.dismiss) }.font(.footnote)
                }
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
        .accessibilityElement(children: .contain)
    }

    /// Every recent run, newest first: what it found and what started it.
    @ViewBuilder private var runLog: some View {
        let entries = WatcherCopy.log(watcher)
        VStack(alignment: .leading, spacing: 12) {
            if let tally = WatcherCopy.tally(watcher) {
                Text(tally).font(.footnote.weight(.semibold)).foregroundStyle(Theme.mute)
            }
            if entries.isEmpty {
                Text(watcher.state == .preview ? "Turn it on and its runs show up here." : "The first run is coming.")
                    .foregroundStyle(Theme.mute)
            }
            ForEach(Array(entries.enumerated()), id: \.offset) { _, e in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Image(systemName: icon(e.result))
                        .foregroundStyle(e.result == .finding ? Theme.amber : e.result == .error ? Theme.warn : Theme.mute)
                        .frame(width: 18)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(e.text)
                            .font(.subheadline.weight(e.result == .finding ? .semibold : .regular))
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                        HStack(spacing: 4) {
                            Text(e.trigger)
                            if let date = e.date {
                                Text("·")
                                RelativeTime(date: date)
                            }
                        }
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private func icon(_ r: Watcher.Result) -> String {
        switch r {
        case .finding: "sparkle"
        case .quiet: "checkmark.circle"
        case .error: "exclamationmark.triangle"
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionLabel(text: "Settings")
            VStack(spacing: 0) {
                Toggle(isOn: Binding(
                    get: { watcher.state == .active || watcher.state == .broken },
                    set: { on in Task { await apply(on ? "Turning on" : "Pausing", WatcherPatch(state: on ? .active : .paused)) } }
                )) {
                    Label("Automation is on", systemImage: "power")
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
                        Label("Remove automation", systemImage: "trash")
                        Spacer()
                        if action.isRunning("Remove") { ProgressView() }
                    }
                }
                .disabled(action.isRunning)
                .padding(14)
            }
            .cardBackground(radius: Theme.Radius.inner)
        }
    }

    private func box<C: View>(_ title: String, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionLabel(text: title)
            content()
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
                .cardBackground(radius: Theme.Radius.inner)
        }
    }

    /// False once the automation is gone.
    private func reload() async -> Bool {
        guard let fresh = try? await store.api.watcher(watcher.id) else { return false }
        watcher = fresh
        return true
    }

    /// Asks the server for one extra run, then watches for it to land (about every 2 s, for up to 40 s).
    private func runNow() async {
        guard action.send(.start("Run now")) else { return }
        let before = watcher.lastRunAt
        do {
            try await store.api.runWatcher(watcher.id)
        } catch {
            action.send(.failed(APIClient.status(of: error) == 429 ? WatcherCopy.runNowLimited : error.localizedDescription))
            return
        }
        for _ in 0..<20 {
            try? await Task.sleep(for: .seconds(2))
            if await reload(), watcher.lastRunAt != before { break }
        }
        action.send(.succeeded)
        await onChange()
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
