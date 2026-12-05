import Foundation

/// What Home shows under "Needs you": open proposals, most urgent first, then newest, never more
/// than three. The server already orders and caps them; the app applies the same rule so it holds
/// for any response.
enum ProposalList {
    static let cap = 3

    static func visible(_ all: [Proposal], hiding hidden: Set<String> = []) -> [Proposal] {
        let open = all.filter { $0.status == .open && !hidden.contains($0.id) }
        let sorted = open.enumerated().sorted { a, b in
            if a.element.urgency.rank != b.element.urgency.rank { return a.element.urgency.rank < b.element.urgency.rank }
            let da = ISO8601.parse(a.element.createdAt) ?? .distantPast
            let db = ISO8601.parse(b.element.createdAt) ?? .distantPast
            if da != db { return da > db }
            return a.offset < b.offset
        }
        return Array(sorted.map(\.element).prefix(cap))
    }

    /// The section over the cards, in the same words as Otis's "Two things need you". No count: "2 of 3"
    /// reads as a missing third card.
    static let header = "Needs you"

    static let calm = "All calm. Nothing needs you."

    /// The calm card under an empty "Your call" says the same thing as Otis's calm headline, so it only
    /// shows when the headline says something else (e.g. "Payday in 5 days"). `headline` is nil while
    /// Otis's line is still loading.
    static func showsCalmCard(headline: String?) -> Bool {
        guard let headline else { return true }
        return headline.trimmingCharacters(in: .whitespacesAndNewlines) != calm
    }
}

/// What a card says, by kind: a heads-up about something that happened, an offer of a new automation, or a
/// quick question. Pure, so the copy is testable.
enum CardCopy {
    struct Tag: Equatable, Sendable {
        let text: String
        let icon: String
    }

    static func tag(_ p: Proposal) -> Tag {
        switch p.kind {
        case .action: Tag(text: "Heads-up", icon: "bell.fill")
        case .watcher: Tag(text: "New automation", icon: "clock.arrow.circlepath")
        case .question: Tag(text: "Quick question", icon: "questionmark.bubble.fill")
        }
    }

    /// The one line that says what it means in money: the amount in its own currency for a heads-up,
    /// the first result for a new automation. Nil when there is nothing honest to show.
    static func moneyLine(_ p: Proposal, fallbackCurrency: String?) -> String? {
        if p.kind == .watcher {
            let preview = p.preview?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return preview.isEmpty ? nil : "Right now: \(preview)"
        }
        guard let amount = p.amount, let currency = p.currency ?? fallbackCurrency else { return nil }
        return Money.format(amount, currency: currency, cents: false)
    }
}

/// A short confirmation after a decision, in Otis's voice.
struct Toast: Equatable, Sendable, Identifiable {
    let id: Int
    let text: String
    let failed: Bool
}

/// Decisions on proposals, one at a time per proposal.
///
///     (open) ──tapped──▶ sending ──succeeded──▶ decided (hidden until the server drops it)
///                           └──failed──▶ (open again, with the reason)   ← rollback
///
/// The card disappears at once (optimistic) and comes back if the call fails. A second tap on the
/// same proposal while it is sending is ignored. 409 means it was already answered elsewhere.
struct DecisionBook: Equatable, Sendable {
    private(set) var sending: [String: Decision] = [:]
    private(set) var decided: Set<String> = []
    private(set) var failures: [String: String] = [:]
    private(set) var toast: Toast?
    private var toastCount = 0

    enum Event: Equatable, Sendable {
        case tapped(Proposal, Decision)
        case succeeded(Proposal, Decision)
        case alreadyAnswered(Proposal)
        case failed(Proposal, Decision, reason: String)
        /// A poll returned these open proposal ids: decided ones the server no longer lists are forgotten.
        case polled(open: Set<String>)
        case dismissToast
    }

    /// Cards Home should not show right now.
    var hidden: Set<String> { decided.union(sending.keys) }

    func isSending(_ id: String) -> Bool { sending[id] != nil }

    @discardableResult
    mutating func send(_ event: Event) -> Bool {
        switch event {
        case .tapped(let p, let d):
            guard sending[p.id] == nil, !decided.contains(p.id) else { return false }
            sending[p.id] = d
            failures[p.id] = nil
        case .succeeded(let p, let d):
            guard sending.removeValue(forKey: p.id) != nil else { return false }
            decided.insert(p.id)
            showToast(Self.confirmation(p, d), failed: false)
        case .alreadyAnswered(let p):
            guard sending.removeValue(forKey: p.id) != nil else { return false }
            decided.insert(p.id)
            showToast("You'd already answered that one.", failed: false)
        case .failed(let p, _, let reason):
            guard sending.removeValue(forKey: p.id) != nil else { return false }
            failures[p.id] = reason
            showToast("That didn't go through. It's back on your list.", failed: true)
        case .polled(let open):
            decided = decided.intersection(open)
        case .dismissToast:
            guard toast != nil else { return false }
            toast = nil
        }
        return true
    }

    private mutating func showToast(_ text: String, failed: Bool) {
        toastCount += 1
        toast = Toast(id: toastCount, text: text, failed: failed)
    }

    /// Each answer says what happens next, so a "no" has a visible consequence too.
    static func confirmation(_ p: Proposal, _ d: Decision) -> String {
        switch (d, p.kind) {
        case (.approve, .watcher): return "Done. \(p.title) is on. You'll find it in Automations."
        case (.approve, _): return "Done. I'll take it from here."
        case (.notNow, _): return "Okay, I'll leave it for now."
        case (.never, _): return "Got it. You'll see fewer like this."
        }
    }
}

/// Labels for the three answers, shared by cards, the detail sheet and notification actions.
/// When to ask for notification permission: the moment a kept watcher makes a notification mean
/// something, not at launch.
enum NotificationAsk {
    static func shouldAsk(after decision: Decision, on kind: Proposal.Kind) -> Bool {
        decision == .approve && kind == .watcher
    }
}

enum DecisionCopy {
    static func label(_ d: Decision, proposal: Proposal?) -> String {
        switch d {
        case .approve:
            let action = proposal?.action.trimmingCharacters(in: .whitespaces) ?? ""
            if proposal?.kind == .watcher { return "Turn on" }  // older cards still say "Keep it"
            return action.isEmpty ? "Yes" : action
        case .notNow: return "Not now"
        case .never: return "Fewer like this"
        }
    }
}

extension String {
    /// "Your salary…" → "your salary…", "A few…" → "a few…", but leaves "I found…", "ING…" and "Netflix…" alone.
    var lowercasedFirst: String {
        let words = split(separator: " ", maxSplits: 1)
        guard let first = words.first, first != "I", first.dropFirst().allSatisfy(\.isLowercase),
              !Self.properStarts.contains(String(first)) else { return self }
        return prefix(1).lowercased() + dropFirst()
    }

    private static let properStarts: Set<String> = ["Otis", "Netflix", "Spotify", "Adobe", "Monday", "Sunday"]
}
