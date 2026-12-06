import SwiftUI

/// You › Sources: each connected bank with its status and accounts.
struct SourcesSection: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        Section {
            switch store.sources {
            case .idle, .loading(previous: nil):
                HStack { Spacer(); ProgressView(); Spacer() }
            case .failed(let error, previous: nil):
                RetryNote(text: "I couldn't fetch your banks.", detail: error) { await store.loadSources() }
            default:
                let list = store.sources.value ?? []
                if list.isEmpty {
                    Text("No bank connected yet. Add one and I'll start looking.").foregroundStyle(Theme.mute)
                }
                ForEach(list) { SourceRow(source: $0) }
            }
            Button {
                store.addSource()
            } label: {
                Label("Add a bank", systemImage: "plus.circle.fill")
            }
            .foregroundStyle(Theme.primary)
        } header: {
            Text("Banks")
        } footer: {
            Text("I can only read your banks, never change anything.")
        }
    }
}

private struct SourceRow: View {
    let source: Source

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                BankIcon(name: source.name, size: 36)
                VStack(alignment: .leading, spacing: 2) {
                    Text(source.name).font(.body.weight(.semibold))
                    Text(subtitle).font(.caption).foregroundStyle(Theme.mute)
                }
                Spacer()
                Pill(text: statusTitle, tone: source.status == .active ? .good : .attention)
            }
            ForEach(source.accountLines) { line in
                HStack {
                    Text(line.count > 1 ? "\(line.title) ×\(line.count)" : line.title).font(.subheadline)
                    Spacer()
                    if let last4 = line.ibanLast4 { Text("··\(last4)").font(.subheadline.monospacedDigit()).foregroundStyle(Theme.mute) }
                }
                .padding(.leading, 48)
            }
            if source.status != .active {
                VStack(alignment: .leading, spacing: 8) {
                    Text(source.status == .expired
                         ? "Bank access expired. Reconnect to resume updates."
                         : "Reconnect by \(source.validUntil ?? "the expiry date") to keep updates running.")
                        .font(.subheadline)
                        .foregroundStyle(Theme.warn)
                    Button {
                        Task { await store.reconnectSource(source) }
                    } label: {
                        HStack(spacing: 8) {
                            if store.reconnectingSources.contains(source.id) { ProgressView() }
                            Text(store.reconnectingSources.contains(source.id) ? "Connecting…" : "Reconnect bank")
                        }
                    }
                    .disabled(store.reconnectingSources.contains(source.id))
                    if let error = store.sourceReconnectErrors[source.id] {
                        Text("I couldn't reconnect. \(error)")
                            .font(.caption)
                            .foregroundStyle(Theme.warn)
                    }
                }
                .padding(.leading, 48)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .contain)
    }

    @Environment(AppStore.self) private var store

    private var statusTitle: String {
        switch source.status {
        case .active: "Active"
        case .reconfirm: "Reconnect soon"
        case .expired: "Expired"
        }
    }

    private var subtitle: String {
        var parts = ["\(source.accounts.count) account\(source.accounts.count == 1 ? "" : "s")"]
        if let synced = source.lastSyncedAt.flatMap(ISO8601.parse) { parts.append("Read \(RelativeTime.format(synced, now: .now))") }
        if let until = source.validUntil { parts.append("access until \(MoneyCopy.shortDate(until, year: true) ?? until)") }
        return parts.joined(separator: " · ")
    }
}

/// How often, Lock Screen amounts, tone and Pause, driven by `SettingsMachine` (optimistic, rolled
/// back when a save fails).
struct SettingsSections: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        let m = store.settings
        if let s = m.shown {
            Section {
                ForEach(Settings.Frequency.allCases, id: \.self) { f in
                    Button {
                        Task { await store.change(.frequency(f)) }
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: s.frequency == f ? "largecircle.fill.circle" : "circle")
                                .foregroundStyle(s.frequency == f ? Theme.primary : Theme.mute)
                                .font(.title3)
                            VStack(alignment: .leading, spacing: 2) {
                                HStack {
                                    Text(SettingsCopy.title(f)).foregroundStyle(Theme.ink)
                                    if f == .weekly { Pill(text: "Default") }
                                }
                                Text(SettingsCopy.detail(f)).font(.caption).foregroundStyle(Theme.mute)
                            }
                        }
                    }
                    .accessibilityAddTraits(s.frequency == f ? .isSelected : [])
                }
            } header: {
                Text("How often should I reach out?")
            } footer: {
                Text(SettingsCopy.cap)
            }

            Section {
                Toggle("Show amounts on the Lock Screen", isOn: binding(s.lockScreenAmounts) { .lockScreenAmounts($0) })
                VStack(alignment: .leading, spacing: 8) {
                    Text("My tone")
                    Picker("My tone", selection: binding(s.tone) { .tone($0) }) {
                        ForEach(Settings.Tone.allCases, id: \.self) { Text(SettingsCopy.tone($0)).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                }
                Toggle(isOn: binding(s.paused) { .paused($0) }) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Pause Otis")
                        Text("I stop reading and stay silent until you say so.").font(.caption).foregroundStyle(Theme.mute)
                    }
                }
            } footer: {
                if let error = m.saveError {
                    HStack {
                        Text("I couldn't save that, so I put it back. \(error)").foregroundStyle(Theme.warn)
                        Button("OK") { store.dismissSettingsError() }
                    }
                }
            }
        } else if let error = m.load.error {
            Section("How often should I reach out?") {
                RetryNote(text: "I couldn't load your settings.", detail: error) { await store.loadSettings() }
            }
        } else {
            Section("How often should I reach out?") { HStack { Spacer(); ProgressView(); Spacer() } }
        }
    }

    private func binding<V>(_ value: V, _ change: @escaping (V) -> SettingsMachine.Change) -> Binding<V> {
        Binding(get: { value }, set: { new in Task { await store.change(change(new)) } })
    }
}
