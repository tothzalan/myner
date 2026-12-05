import Foundation

/// Link to the backend.  connecting ──ok──▶ online ⇄ offline
enum Connection: Equatable, Sendable {
    case connecting
    case online
    case offline(String)

    enum Event: Equatable, Sendable {
        case pollSucceeded
        case pollFailed(String)
    }

    mutating func send(_ event: Event) {
        switch event {
        case .pollSucceeded: self = .online
        case .pollFailed(let reason): self = .offline(reason)
        }
    }

    var label: String {
        switch self {
        case .connecting: return "Connecting"
        case .online: return "Otis is here"
        case .offline: return "Offline"
        }
    }
}

/// A one-shot action the user starts (dev triggers): one at a time.
///     idle ──start──▶ running ──succeeded──▶ idle
///                        └──failed──▶ failed ──start/dismiss──▶ …
enum ActionState: Equatable, Sendable {
    case idle
    case running(String)
    case failed(String, reason: String)

    enum Event: Equatable, Sendable {
        case start(String)
        case succeeded
        case failed(String)
        case dismiss
    }

    var isRunning: Bool { if case .running = self { true } else { false } }

    func isRunning(_ label: String) -> Bool { self == .running(label) }

    /// Returns false when the event is not allowed in this state (e.g. a second start while running).
    @discardableResult
    mutating func send(_ event: Event) -> Bool {
        switch (self, event) {
        case (.running, .start): return false
        case (_, .start(let label)): self = .running(label)
        case (.running, .succeeded): self = .idle
        case (.running(let label), .failed(let reason)): self = .failed(label, reason: reason)
        case (.failed, .dismiss): self = .idle
        default: return false
        }
        return true
    }
}

/// Feedback on one nudge.  idle ──tap──▶ sending ──ok──▶ (item status changes) / failed ──tap──▶ sending
enum FeedbackState: Equatable, Sendable {
    case idle
    case sending(Feedback)
    case failed(Feedback, reason: String)

    enum Event: Equatable, Sendable {
        case tapped(Feedback)
        case succeeded
        case failed(String)
    }

    var sending: Feedback? { if case .sending(let f) = self { f } else { nil } }

    @discardableResult
    mutating func send(_ event: Event) -> Bool {
        switch (self, event) {
        case (.sending, .tapped): return false
        case (_, .tapped(let f)): self = .sending(f)
        case (.sending, .succeeded): self = .idle
        case (.sending(let f), .failed(let reason)): self = .failed(f, reason: reason)
        default: return false
        }
        return true
    }
}

/// A screen's data load. Keeps the last good value while reloading or after a failed reload.
///     idle ──start──▶ loading ──succeeded──▶ loaded ──start──▶ loading …
///                        └──failed──▶ failed
enum LoadState<Value: Equatable & Sendable>: Equatable, Sendable {
    case idle
    case loading(previous: Value?)
    case loaded(Value)
    case failed(String, previous: Value?)

    enum Event: Equatable, Sendable {
        case start
        case succeeded(Value)
        case failed(String)
    }

    var value: Value? {
        switch self {
        case .idle: return nil
        case .loading(let v), .failed(_, let v): return v
        case .loaded(let v): return v
        }
    }

    var isLoading: Bool { if case .loading = self { true } else { false } }
    var error: String? { if case .failed(let e, _) = self { e } else { nil } }

    mutating func send(_ event: Event) {
        switch (self, event) {
        case (.loading, .start): break
        case (_, .start): self = .loading(previous: value)
        case (.loading, .succeeded(let v)): self = .loaded(v)
        case (.loading(let prev), .failed(let e)): self = .failed(e, previous: prev)
        default: break
        }
    }
}

/// Decides which inbox notifications become a local iOS notification: new ones seen after the
/// first load (the first load is history, not news).
struct InboxTracker: Equatable, Sendable {
    private(set) var primed = false
    private(set) var seen: Set<String> = []

    /// Returns the items to announce.
    mutating func ingest(_ items: [InboxItem]) -> [InboxItem] {
        let fresh = items.filter { $0.kind == .notification && !seen.contains($0.id) }
        seen.formUnion(fresh.map(\.id))
        defer { primed = true }
        return primed ? fresh.filter { $0.status == .new } : []
    }
}

/// How often to poll, from the explicit states above.
enum PollPolicy {
    static func interval(connection: Connection, activity: ActivityMachine, chat: ChatMachine) -> Duration {
        if case .offline = connection { return .seconds(5) }
        if activity.isBusy || chat.isWaiting { return .milliseconds(800) }
        if case .finished = activity.state { return .seconds(1) }
        return .seconds(4)
    }
}
