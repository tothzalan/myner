import Foundation

struct ChatLine: Identifiable, Hashable, Sendable {
    let id: String
    let fromUser: Bool
    let text: String
}

/// The Ask conversation. `history` is what the backend has stored; `outgoing` are the user's
/// messages the backend has not answered yet, each with its own explicit lifecycle:
///
///     sending ──accepted──▶ awaitingReply ──replyArrived──▶ replied ──historyLoaded──▶ (removed)
///                                                                      (its run becomes the reply's trace)
///        │                      │
///        └─sendFailed──▶ failed ◀─run failed / never picked up / timed out
///                          │
///                          └─retry──▶ sending
struct ChatMachine: Equatable, Sendable {
    enum Phase: Equatable, Sendable {
        case sending
        case awaitingReply(messageId: String, since: Date)
        case replied(messageId: String)
        case failed(String)

        var isReplied: Bool { if case .replied = self { true } else { false } }
    }

    struct Outgoing: Identifiable, Equatable, Sendable {
        let id: String
        let text: String
        var phase: Phase
    }

    enum Event: Equatable, Sendable {
        case submitted(id: String, text: String)
        case accepted(id: String, messageId: String, at: Date)
        case sendFailed(id: String, reason: String)
        /// Inbox items whose `in_reply_to` are these message ids.
        case repliesArrived(Set<String>)
        /// The backend's activity feed, to catch runs that failed without a reply.
        case activityPolled([WakeActivity], at: Date)
        case historyLoaded([ChatLine])
        case tick(Date)
        case retry(id: String)
        case discard(id: String)
    }

    /// Longest wait for a reply before the app stops waiting and offers a retry.
    static let replyTimeout: TimeInterval = 120
    /// Longest wait for the backend to start working on a message (it then shows in the activity feed).
    static let pickupTimeout: TimeInterval = 45

    private(set) var history: [ChatLine] = []
    private(set) var outgoing: [Outgoing] = []
    /// The latest run seen for each awaited message id.
    private(set) var runs: [String: WakeActivity] = [:]
    /// What Otis did to write each reply, by the reply's line id (this session only).
    private(set) var traces: [String: WakeActivity] = [:]

    /// Everything to draw, oldest first.
    var lines: [ChatLine] {
        history + outgoing.map { ChatLine(id: $0.id, fromUser: true, text: $0.text) }
    }

    /// The message Otis is working on now, if any.
    var awaiting: Outgoing? {
        outgoing.first {
            switch $0.phase {
            case .sending, .awaitingReply: return true
            case .replied, .failed: return false
            }
        }
    }

    var awaitingMessageId: String? {
        if case .awaitingReply(let id, _)? = awaiting?.phase { return id }
        return nil
    }

    var isWaiting: Bool { awaiting != nil }

    /// A reply has arrived, so the stored history is stale.
    var needsHistory: Bool { outgoing.contains { $0.phase.isReplied } }

    mutating func send(_ event: Event) {
        switch event {
        case .submitted(let id, let text):
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return }
            outgoing.append(Outgoing(id: id, text: trimmed, phase: .sending))

        case .accepted(let id, let messageId, let at):
            update(id, from: { $0 == .sending }) { _ in .awaitingReply(messageId: messageId, since: at) }

        case .sendFailed(let id, let reason):
            update(id, from: { $0 == .sending }) { _ in .failed(Self.friendly(reason)) }

        case .repliesArrived(let ids):
            for i in outgoing.indices {
                if case .awaitingReply(let mid, _) = outgoing[i].phase, ids.contains(mid) {
                    outgoing[i].phase = .replied(messageId: mid)
                }
            }

        case .activityPolled(let items, let now):
            // While Otis is busy with another wake, a message waits in line: give it longer before failing.
            let busy = items.contains { $0.phase.isActive }
            let patience = busy ? Self.pickupTimeout * 4 : Self.pickupTimeout
            for i in outgoing.indices {
                guard case .awaitingReply(let mid, let since) = outgoing[i].phase else { continue }
                if let run = items.first(where: { $0.messageId == mid }) {
                    runs[mid] = run
                    if run.phase == .failed {
                        outgoing[i].phase = .failed(run.detail.isEmpty ? "Otis couldn't finish that." : run.detail)
                    }
                } else if now.timeIntervalSince(since) > patience {
                    outgoing[i].phase = .failed("Otis didn't pick that up.")
                }
            }

        case .historyLoaded(let lines):
            history = lines
            // Stored history now holds the replied messages and their answers: attach each run to its answer.
            for out in outgoing {
                guard case .replied(let mid) = out.phase, let run = runs[mid],
                      let asked = lines.lastIndex(where: { $0.fromUser && $0.text == out.text }),
                      let answer = lines[(asked + 1)...].first(where: { !$0.fromUser })
                else { continue }
                traces[answer.id] = run
                runs[mid] = nil
            }
            outgoing.removeAll { $0.phase.isReplied }

        case .tick(let now):
            for i in outgoing.indices {
                if case .awaitingReply(_, let since) = outgoing[i].phase, now.timeIntervalSince(since) > Self.replyTimeout {
                    outgoing[i].phase = .failed("I couldn't answer that one. Try again?")
                }
            }

        case .retry(let id):
            update(id, from: { if case .failed = $0 { return true } else { return false } }) { _ in .sending }

        case .discard(let id):
            outgoing.removeAll { $0.id == id }
        }
    }

    private mutating func update(_ id: String, from allowed: (Phase) -> Bool, to next: (Phase) -> Phase) {
        guard let i = outgoing.firstIndex(where: { $0.id == id }), allowed(outgoing[i].phase) else { return }
        outgoing[i].phase = next(outgoing[i].phase)
    }

    private static func friendly(_ reason: String) -> String {
        "I couldn't get that. \(reason)"
    }
}
