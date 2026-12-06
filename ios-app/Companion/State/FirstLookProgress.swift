import Foundation

/// The overall progress on the Connected screen while Otis writes the first look. The run's length
/// varies, so this is an honest estimate rather than a real percentage: the run's own steps
/// set a floor for each stage, elapsed time eases the bar forward between steps, and it never shows
/// full until the story has arrived. Pure, so it is testable.
struct FirstLookProgress: Equatable, Sendable {
    enum Stage: Int, CaseIterable, Sendable {
        case reading, payments, payday, watching, writing

        var label: String {
            switch self {
            case .reading: "Reading your accounts"
            case .payments: "Finding your regular payments"
            case .payday: "Working out your payday"
            case .watching: "Drafting a suggestion for you"
            case .writing: "Writing up what I found"
            }
        }

        /// Where the bar is at least, once this stage has started.
        var floor: Double { [0.05, 0.2, 0.45, 0.65, 0.85][rawValue] }
    }

    /// What the store knows: the current run's steps (if one is on screen), when the bank connected,
    /// and whether the story is in.
    let steps: [WakeActivity.Step]
    let since: Date
    let now: Date
    let ready: Bool

    /// A first look usually takes about 30 seconds (measured on DeepSeek against the sample profile).
    static let typical: TimeInterval = 30

    var stage: Stage {
        if ready { return .writing }
        let tools = steps.map(\.tool)
        if tools.contains("tell_story") { return .writing }
        if tools.contains("watch") || tools.contains("save_dashboard") { return .watching }
        let helpers = steps.filter { $0.tool == "edit_file" && $0.label == "Building a helper" }.count
        if helpers >= 2 { return .payday }
        if helpers == 1 || tools.contains("shell") { return .payments }
        return .reading
    }

    var fraction: Double {
        if ready { return 1 }
        let elapsed = max(0, now.timeIntervalSince(since))
        let eased = 0.9 * (1 - exp(-elapsed / Self.typical))
        return min(0.95, max(stage.floor, eased))
    }

    /// "About 20 seconds left", "Almost there", or nothing once it's ready.
    var remaining: String? {
        if ready { return nil }
        let elapsed = now.timeIntervalSince(since)
        if stage == .writing || elapsed > Self.typical * 0.85 { return "Almost there" }
        let left = Int(((Self.typical - elapsed) / 10).rounded(.up)).clamped(1, 3) * 10
        return "About \(left) seconds left"
    }
}

private extension Int {
    func clamped(_ lo: Int, _ hi: Int) -> Int { Swift.min(hi, Swift.max(lo, self)) }
}

/// The rows on the Connected screen: what the platform counted (filled in seconds after the sync) and what
/// Otis judged (filled when his story lands). Each fills with a real value the moment it is known, so the
/// wait shows the work instead of a spinner. Pure, so it is testable.
struct FirstLookFinding: Equatable, Identifiable, Sendable {
    enum Origin: Sendable { case platform, otis }
    enum State: Sendable { case waiting, working, done }

    let id: String
    let origin: Origin
    let state: State
    let text: String
    var detail: String? = nil
}

enum FirstLookFindings {
    static func rows(facts: FirstLookFacts?, story: Story?, stage: FirstLookProgress.Stage) -> [FirstLookFinding] {
        let counted = facts?.ready == true ? facts : nil
        let cur = counted?.currency ?? "EUR"
        var out: [FirstLookFinding] = []

        if let f = counted {
            let across = f.accounts > 1 ? " across \(f.accounts) accounts" : ""
            out.append(.init(id: "read", origin: .platform, state: .done, text: "Read \(f.transactions) transactions\(across)"))
            out.append(.init(id: "payday", origin: .platform, state: .done,
                             text: f.payday.map { "Payday: around the \(ordinal($0.day))" } ?? "No regular payday yet"))
            let recurring = f.recurring ?? []
            if recurring.isEmpty {
                out.append(.init(id: "regular", origin: .platform, state: .done, text: "No regular payments yet"))
            } else {
                let total = Money.format(f.recurringTotal ?? recurring.reduce(0) { $0 + $1.amount }, currency: cur, cents: false)
                let rise = recurring.first { ($0.previous ?? .infinity) < $0.amount }
                out.append(.init(
                    id: "regular", origin: .platform, state: .done,
                    text: "\(recurring.count) regular payments · \(total) a month",
                    detail: rise.map { r in
                        "\(r.counterparty) went up: \(Money.format(r.previous ?? 0, currency: cur)) → \(Money.format(r.amount, currency: cur))"
                    }
                ))
            }
        } else {
            out.append(.init(id: "read", origin: .platform, state: .working, text: "Reading your transactions"))
            out.append(.init(id: "payday", origin: .platform, state: .waiting, text: "Finding your payday"))
            out.append(.init(id: "regular", origin: .platform, state: .waiting, text: "Counting regular payments"))
        }

        let thinking: FirstLookFinding.State = counted == nil ? .waiting : .working
        if let story {
            out.append(.init(id: "subs", origin: .otis, state: .done, text: subscriptions(in: story)))
            out.append(.init(id: "suggest", origin: .otis, state: .done,
                             text: story.proposalId == nil ? "Nothing to suggest yet" : "One suggestion for you"))
        } else {
            let drafting = stage.rawValue >= FirstLookProgress.Stage.watching.rawValue
            out.append(.init(id: "subs", origin: .otis, state: drafting ? .done : thinking,
                             text: drafting ? "Picked out your subscriptions" : "Picking out your subscriptions"))
            out.append(.init(id: "suggest", origin: .otis, state: drafting ? .working : .waiting,
                             text: "Drafting a suggestion for you"))
        }
        return out
    }

    /// "Subscriptions: Netflix, HBO Max, Apple iCloud+ and 1 more", from the story's subscriptions card.
    static func subscriptions(in story: Story) -> String {
        guard let card = story.cards.first(where: { $0.headline.localizedCaseInsensitiveContains("subscri") }),
              let names = card.lines?.map(\.label), !names.isEmpty else { return "Picked out your subscriptions" }
        let shown = names.prefix(3).joined(separator: ", ")
        return names.count > 3 ? "Subscriptions: \(shown) and \(names.count - 3) more" : "Subscriptions: \(shown)"
    }

    static func ordinal(_ day: Int) -> String {
        let suffix = (11...13).contains(day % 100) ? "th" : [1: "st", 2: "nd", 3: "rd"][day % 10] ?? "th"
        return "\(day)\(suffix)"
    }
}
