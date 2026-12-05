import Foundation

/// What Otis is doing, as the app shows it. A pure state machine: events in, state out, no I/O.
///
///     idle ──requested──▶ queued ──polled(active)──▶ working ──polled(none active)──▶ finished
///       ▲                   │                          ▲                                  │
///       │                   └─polled(done since)───────┼──────────────────────────────────┤
///       └──────tick(queue timeout)  ◀──────────────────┴─────────────tick(linger over)────┘
///
/// `queued` covers the gap between the app asking (202) and the worker picking the wake up, so the
/// user sees a response at once. Any active wake found by a poll (also ones Otis started on his own,
/// such as a scheduled check-in) moves the machine to `working`.
struct ActivityMachine: Equatable, Sendable {
    enum State: Equatable, Sendable {
        case idle
        case queued(label: String, since: Date)
        case working(WakeActivity)
        case finished(WakeActivity, at: Date)
    }

    enum Event: Equatable, Sendable {
        /// The user started something that will wake Otis.
        case requested(label: String, at: Date)
        /// The request itself failed, so nothing will wake.
        case requestFailed
        /// A poll of GET /activity, newest first.
        case polled([WakeActivity], at: Date)
        case tick(Date)
    }

    static let queueTimeout: TimeInterval = 30
    static let linger: TimeInterval = 4

    private(set) var state: State = .idle

    var isBusy: Bool {
        switch state {
        case .queued, .working: return true
        case .idle, .finished: return false
        }
    }

    mutating func send(_ event: Event) {
        switch (state, event) {
        case (_, .requested(let label, let at)):
            if case .working = state { return }  // already showing live progress
            state = .queued(label: label, since: at)

        case (.queued, .requestFailed):
            state = .idle
        case (_, .requestFailed):
            break

        case (_, .polled(let items, let now)):
            if let live = items.first(where: { $0.phase.isActive }) {
                state = .working(live)
                return
            }
            switch state {
            case .working(let current):
                let final = items.first { $0.wakeId == current.wakeId } ?? current
                state = .finished(final, at: now)
            case .queued(_, let since):
                if let done = items.first(where: { ($0.startDate ?? .distantPast) >= since.addingTimeInterval(-2) }) {
                    state = .finished(done, at: now)
                }
            case .idle, .finished:
                break
            }

        case (.queued(_, let since), .tick(let now)):
            if now.timeIntervalSince(since) > Self.queueTimeout { state = .idle }
        case (.finished(_, let at), .tick(let now)):
            if now.timeIntervalSince(at) > Self.linger { state = .idle }
        case (_, .tick):
            break
        }
    }
}

/// Past runs, for You › "What I've been doing": what kind of work it was, in Otis's words.
enum RunCopy {
    static func title(kind: String, reason: String) -> String {
        switch kind {
        case "chat": return "Answered your question"
        case "bank_sync": return "Checked your bank"
        case "schedule": return "Did a check-in I'd planned"
        case "onboarding": return "Remembered your answers"
        default:
            if reason.contains("salary") { return "Noticed your salary" }
            if reason.contains("connected") { return "Got to know your bank" }
            return "Looked into something new"
        }
    }
}

/// Words for the progress card. Pure, so the copy is testable too.
enum ActivityCopy {
    static func headline(_ a: WakeActivity) -> String {
        switch a.kind {
        case "chat": return "Answering your question"
        case "bank_sync": return "Checking your bank"
        case "schedule": return "Doing a check-in I planned"
        case "onboarding": return "Remembering your answers"
        default:
            if a.reason.contains("salary") { return "Payday! Taking a look" }
            if a.reason.contains("connected") { return "Getting to know your bank" }
            return "Something changed, taking a look"
        }
    }

    /// The quiet summary above a finished reply, e.g. "Worked 9s · 4 steps" or "Thought for 3s".
    static func worked(_ a: WakeActivity) -> String {
        let seconds = max(1, Int((ISO8601.parse(a.updatedAt) ?? .now).timeIntervalSince(a.startDate ?? .now)))
        let time = seconds < 60 ? "\(seconds)s" : "\(seconds / 60)m \(seconds % 60)s"
        switch a.steps.count {
        case 0: return "Thought for \(time)"
        case 1: return "Worked \(time) · 1 step"
        default: return "Worked \(time) · \(a.steps.count) steps"
        }
    }

    /// The live line under the steps: what is happening right now.
    static func status(_ a: WakeActivity) -> String {
        switch a.phase {
        case .starting: return "Waking up…"
        case .thinking: return "Thinking…"
        case .working: return (a.steps.last { $0.status == .running }?.label).map { "\($0)…" } ?? "Working…"
        case .waiting: return a.detail.isEmpty ? "Waiting a moment…" : a.detail
        case .done: return a.detail.isEmpty ? "All done" : a.detail
        case .failed: return a.detail.isEmpty ? "That didn't work" : a.detail
        }
    }
}
