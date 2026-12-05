import Foundation

/// The user's settings (You): loaded once, then each change shows at once and is saved in the
/// background. A failed save rolls back to what the server last confirmed.
///
///     idle ──start──▶ loading ──loaded──▶ ready ──edit──▶ ready (optimistic, saving)
///                        └─failed──▶ failed        ├─saved──▶ ready (server's copy)
///                                                  └─saveFailed──▶ ready (rolled back) + error
///
/// Saves are numbered: only the newest edit decides what is shown, so an old reply can't undo a newer tap.
struct SettingsMachine: Equatable, Sendable {
    enum Change: Equatable, Sendable {
        case frequency(Settings.Frequency)
        case paused(Bool)
        case lockScreenAmounts(Bool)
        case tone(Settings.Tone)

        func apply(to s: Settings) -> Settings {
            var s = s
            switch self {
            case .frequency(let v): s.frequency = v
            case .paused(let v): s.paused = v
            case .lockScreenAmounts(let v): s.lockScreenAmounts = v
            case .tone(let v): s.tone = v
            }
            return s
        }

        var patch: SettingsPatch {
            switch self {
            case .frequency(let v): SettingsPatch(frequency: v)
            case .paused(let v): SettingsPatch(paused: v)
            case .lockScreenAmounts(let v): SettingsPatch(lockScreenAmounts: v)
            case .tone(let v): SettingsPatch(tone: v)
            }
        }
    }

    enum Event: Equatable, Sendable {
        case start
        case loaded(Settings)
        case loadFailed(String)
        /// Returns the revision to report back with saved / saveFailed.
        case edit(Change)
        case saved(Settings, revision: Int)
        case saveFailed(String, revision: Int)
        case dismissError
    }

    private(set) var load: LoadState<Settings> = .idle
    /// What the screen shows: the confirmed settings with any unconfirmed edits on top.
    private(set) var shown: Settings?
    /// What the server last confirmed.
    private(set) var confirmed: Settings?
    private(set) var revision = 0
    private(set) var inFlight: Set<Int> = []
    private(set) var saveError: String?

    var isSaving: Bool { !inFlight.isEmpty }

    /// Settings to use for behaviour (e.g. notification redaction): the confirmed copy, or the safe default.
    var effective: Settings { confirmed ?? .defaults }

    @discardableResult
    mutating func send(_ event: Event) -> Bool {
        switch event {
        case .start:
            load.send(.start)
        case .loaded(let s):
            load.send(.succeeded(s))
            confirmed = s
            if inFlight.isEmpty { shown = s }
        case .loadFailed(let reason):
            load.send(.failed(reason))
        case .edit(let change):
            guard let base = shown else { return false }
            let next = change.apply(to: base)
            guard next != base else { return false }
            revision += 1
            inFlight.insert(revision)
            shown = next
            saveError = nil
        case .saved(let s, let rev):
            guard inFlight.remove(rev) != nil else { return false }
            confirmed = s
            if rev == revision { shown = s }
        case .saveFailed(let reason, let rev):
            guard inFlight.remove(rev) != nil else { return false }
            saveError = reason
            if rev == revision { shown = confirmed }
        case .dismissError:
            saveError = nil
        }
        return true
    }
}

/// Words for the settings screen.
enum SettingsCopy {
    static func title(_ f: Settings.Frequency) -> String {
        switch f {
        case .urgent: "Only when it's urgent"
        case .weekly: "A weekly recap"
        case .few: "A few times a week"
        case .daily: "Every day"
        }
    }

    static func detail(_ f: Settings.Frequency) -> String {
        switch f {
        case .urgent: "Money about to leave or fall short"
        case .weekly: "Sundays at 18:00, plus anything urgent"
        case .few: "Up to 3 messages"
        case .daily: "A short morning note"
        }
    }

    static let cap = "Whatever you pick, never more than one notification a day. If you stop answering, I get quieter by myself."

    static func tone(_ t: Settings.Tone) -> String { t == .warm ? "Warm" : "Direct" }
}
