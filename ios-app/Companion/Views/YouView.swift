import SwiftUI

/// The control room: sources, how often Otis reaches out, privacy, pause, what he remembers and
/// everything he did.
struct YouView: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        NavigationStack {
            List {
                SourcesSection()
                SettingsSections()
                Section("Your data") {
                    NavigationLink {
                        MemoryScreen()
                    } label: {
                        row("What I remember", detail: "Edit or delete any note", icon: "brain.head.profile")
                    }
                    NavigationLink {
                        RunsScreen()
                    } label: {
                        row("Everything I did", detail: "Every check I ran, even when I found nothing", icon: "list.bullet.rectangle")
                    }
                }
                Section("Privacy") {
                    Group {
                        Label("I can read balances and payments", systemImage: "eye")
                        Label("I can't move money or pay anyone", systemImage: "hand.raised")
                        Label("I can't see your bank password", systemImage: "key")
                        Label("I don't keep profiles of the people you pay", systemImage: "person.crop.circle.badge.xmark")
                        Label("I only ask for more data when an automation you turned on needs it", systemImage: "tray")
                    }
                    .foregroundStyle(Theme.ink)
                }
            }
            .scrollContentBackground(.hidden)
            .groundBackground()
            .navigationTitle("You")
            .refreshable {
                await store.loadSources()
                await store.loadSettings()
            }
            .task(id: store.lastFinishedRun) { await store.loadSources() }
        }
    }

    private func row(_ title: String, detail: String, icon: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 30, height: 30)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.tile * 0.7, style: .continuous).fill(Theme.primary))
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                Text(detail).font(.caption).foregroundStyle(Theme.mute)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// What Otis remembers, from the memory API: tap to edit, swipe to delete.
private struct MemoryScreen: View {
    @Environment(AppStore.self) private var store
    @State private var load = LoadState<[MemoryTopic]>.idle
    @State private var editing: MemoryTopic?
    @State private var action: ActionState = .idle

    private var memory: [MemoryTopic] { load.value ?? [] }

    var body: some View {
        List {
            Section {
                OtisSays(mood: .calm, avatar: 44, text: memory.isEmpty && load.value != nil
                    ? "I'm still getting to know you. What I learn shows up here, and only you can see it."
                    : "Here's what I remember. Only you can see this. Tap a note to change it.")
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets())
            }
            if let error = load.error {
                Section { RetryNote(text: "I couldn't open my notes.", detail: error) { await reload() } }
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
            if !memory.isEmpty {
                Section("What I remember") {
                    ForEach(memory) { m in
                        Button {
                            editing = m
                        } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(m.title).font(.caption.weight(.semibold)).foregroundStyle(Theme.mute)
                                    Spacer()
                                    RelativeTime(date: ISO8601.parse(m.updatedAt)).font(.caption2).foregroundStyle(Theme.mute)
                                }
                                Text(MessageFormat.plain(m.content ?? m.description)).foregroundStyle(Theme.ink).lineLimit(6)
                            }
                        }
                        .accessibilityHint("Edit this note")
                        .swipeActions {
                            Button("Delete", role: .destructive) { Task { await delete(m) } }
                        }
                    }
                }
            }
        }
        .overlay { if load.isLoading && load.value == nil { ProgressView() } }
        .scrollContentBackground(.hidden)
        .groundBackground()
        .navigationTitle("What I remember")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: store.lastFinishedRun) { await reload() }
        .refreshable { await reload() }
        .sheet(item: $editing) { topic in
            MemoryEditor(topic: topic) { await reload() }
        }
    }

    private func reload() async {
        load.send(.start)
        do { load.send(.succeeded(try await store.api.memoryTopics())) } catch { load.send(.failed(error.localizedDescription)) }
    }

    private func delete(_ topic: MemoryTopic) async {
        guard action.send(.start("Deleting \(topic.title)")) else { return }
        do {
            try await store.api.deleteTopic(topic.path)
            action.send(.succeeded)
            await reload()
        } catch {
            action.send(.failed(error.localizedDescription))
        }
    }
}

/// Edit one note: PUT /users/{id}/memory/topics/{path} with {description, content}.
private struct MemoryEditor: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let topic: MemoryTopic
    let saved: () async -> Void
    @State private var summary = ""
    @State private var content = ""
    @State private var action: ActionState = .idle

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("One line", text: $summary)
                } header: {
                    Text("What it's about")
                }
                Section("The note") {
                    TextEditor(text: $content).frame(minHeight: 180)
                }
                if case .failed(_, let reason) = action {
                    Section { Text("I couldn't save that. \(reason)").font(.footnote).foregroundStyle(Theme.warn) }
                }
                Section {
                    Text("Your edit is final: I'll treat it as settled.").font(.footnote).foregroundStyle(Theme.mute)
                }
            }
            .navigationTitle(topic.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if action.isRunning {
                        ProgressView()
                    } else {
                        Button("Save") { Task { await save() } }
                            .disabled(summary.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
            .onAppear {
                summary = topic.description
                content = topic.content ?? ""
            }
        }
    }

    private func save() async {
        guard action.send(.start("Save")) else { return }
        do {
            try await store.api.putTopic(topic.path, TopicEdit(description: summary, content: content))
            action.send(.succeeded)
            await saved()
            dismiss()
        } catch {
            action.send(.failed(error.localizedDescription))
        }
    }
}

/// Everything Otis did, newest first (the dev run log).
private struct RunsScreen: View {
    @Environment(AppStore.self) private var store
    @State private var load = LoadState<[Row]>.idle

    var body: some View {
        List {
            if let error = load.error {
                RetryNote(text: "I couldn't fetch my log.", detail: error) { await reload() }
            }
            if let runs = load.value, runs.isEmpty {
                Text("Nothing yet. My runs show up here, quiet ones too.").foregroundStyle(Theme.mute)
            }
            ForEach(Array((load.value ?? []).reversed().prefix(50).enumerated()), id: \.offset) { _, r in
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(RunCopy.title(kind: r.string("kind"), reason: r.string("reason")))
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        RelativeTime(date: ISO8601.parse(r.string("started_at")))
                            .font(.caption).foregroundStyle(Theme.mute)
                    }
                    if !r.string("summary").isEmpty {
                        Text(MessageFormat.plain(r.string("summary"))).font(.caption).foregroundStyle(Theme.mute).lineLimit(3)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
        .overlay { if load.isLoading && load.value == nil { ProgressView() } }
        .scrollContentBackground(.hidden)
        .groundBackground()
        .navigationTitle("Everything I did")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: store.lastFinishedRun) { await reload() }
        .refreshable { await reload() }
    }

    private func reload() async {
        load.send(.start)
        do { load.send(.succeeded(try await store.api.devRuns())) } catch { load.send(.failed(error.localizedDescription)) }
    }
}
