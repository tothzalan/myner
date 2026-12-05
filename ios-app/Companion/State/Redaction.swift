import Foundation

/// The Lock Screen is discreet by default: unless the user turned on "Show amounts on the Lock
/// Screen", notification text carries no amounts or balances.
enum Redaction {
    static let placeholder = "…"

    /// "Storytel charges €12.99 on Friday" → "Storytel charges … on Friday"
    static func money(_ text: String) -> String {
        text.replacing(MessageFormat.money, with: placeholder)
    }

    /// The notification's title and body as they may appear on the Lock Screen.
    static func notification(title: String, body: String, showAmounts: Bool) -> (title: String, body: String) {
        guard !showAmounts else { return (title, MessageFormat.plain(body)) }
        return (money(title), money(MessageFormat.plain(body)))
    }
}

/// Words for the Watching list and detail.
enum WatcherCopy {
    enum Pill: Equatable, Sendable { case paused, preview, fixing }

    static func pill(_ w: Watcher) -> Pill? {
        switch w.state {
        case .paused: .paused
        case .preview: .preview
        case .broken: .fixing
        case .active: nil
        }
    }

    static func label(_ p: Pill) -> String {
        switch p {
        case .paused: "Paused"
        case .preview: "Preview"
        case .fixing: "Fixing"
        }
    }

    /// "Last: 2 hr. ago · Nothing new", "I'm fixing this one", "Not run yet"
    static func lastLine(_ w: Watcher, now: Date) -> String {
        if w.state == .broken { return "I'm fixing this one" }
        guard let at = w.lastRunDate else {
            return w.state == .preview ? "Waiting for your yes" : "Not run yet"
        }
        let when = RelativeTime.format(at, now: now)
        let summary = w.lastSummary?.trimmingCharacters(in: .whitespaces) ?? ""
        return summary.isEmpty ? "Last: \(when)" : "Last: \(when) · \(summary)"
    }

    static let lessOftenCaption = "Less often = half as often, and event checks at most weekly."

    /// SF Symbol for the watcher's tile, from what it is about.
    static func icon(_ w: Watcher) -> String {
        let t = (w.title + " " + w.id).lowercased()
        if t.contains("pay") || t.contains("salary") { return "eurosign" }
        if t.contains("subscri") { return "arrow.triangle.2.circlepath" }
        if t.contains("fee") { return "percent" }
        if t.contains("forecast") || t.contains("tight") { return "chart.line.downtrend.xyaxis" }
        if t.contains("energy") || t.contains("bill") { return "bolt.fill" }
        return "eye"
    }
}

extension WatcherCopy {
    struct Detail: Equatable, Sendable {
        let label: String
        let value: String
    }

    /// What a watcher does, said from its spec rather than prose, so the sheet can't promise more
    /// than the platform enforces: when it runs, what it reads, when it may message, what it never does.
    static func details(_ w: Watcher, frequency: Settings.Frequency) -> [Detail] {
        var checks: [String] = []
        switch w.schedule {
        case "daily": checks.append(w.frequency == .less ? "Every other morning" : "Every morning")
        case "weekly": checks.append(w.frequency == .less ? "Every other Monday" : "Every Monday")
        case "monthly": checks.append(w.frequency == .less ? "Every other month" : "Once a month")
        default: break
        }
        let events = (w.onEvents ?? []).compactMap(eventPhrase)
        if !events.isEmpty {
            let when = events.joined(separator: " and ")
            checks.append(checks.isEmpty ? when.prefix(1).uppercased() + when.dropFirst() : "and \(when)")
        }
        let reach = switch frequency {
        case .urgent: "Only if money is about to leave or fall short"
        case .weekly: "Only when something changes; the rest waits for your Sunday recap"
        case .few, .daily: "Only when something changes, never more than once a day"
        }
        return [
            Detail(label: "Checks", value: checks.isEmpty ? "When you ask" : checks.joined(separator: " ")),
            Detail(label: "Reads", value: "Your bank payments, read-only"),
            Detail(label: "May message you", value: reach),
            Detail(label: "Never", value: "Moves money, pays anyone or shares your data"),
            Detail(label: "Stop it", value: "Any time, in Watching"),
        ]
    }

    private static func eventPhrase(_ event: String) -> String? {
        switch event {
        case "transactions.new": "when new payments come in"
        case "salary.detected": "when your salary lands"
        default: nil
        }
    }
}

/// The first look's "Here's what I noticed" page.
enum NoticedCopy {
    static let title = "Here's what I noticed"
    static let caption = "I'll build on these. If one is wrong, tell me and I'll fix it."

    /// The message that starts a correction: "That's not right: Payday isn't around the 10th. It's "
    static func correction(_ line: StoryLine) -> String {
        "That's not right: \(line.label) isn't \(line.value). It's "
    }
}

enum StoryCopy {
    /// A card's big figure as people read it: a bare ISO date ("2026-12-10") becomes "Thu 10 Dec";
    /// anything else is shown as Otis wrote it.
    static func figure(_ raw: String) -> String {
        let text = raw.trimmingCharacters(in: .whitespaces)
        guard text.count == 10, text.wholeMatch(of: /\d{4}-\d{2}-\d{2}/) != nil else { return raw }
        let parse = DateFormatter()
        parse.locale = Locale(identifier: "en_US_POSIX")
        parse.timeZone = TimeZone(identifier: "UTC")
        parse.dateFormat = "yyyy-MM-dd"
        guard let date = parse.date(from: text) else { return raw }
        let show = DateFormatter()
        show.locale = Locale(identifier: "en_GB")
        show.timeZone = TimeZone(identifier: "UTC")
        show.dateFormat = "EEE d MMM"
        return show.string(from: date)
    }
}
