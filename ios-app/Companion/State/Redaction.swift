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

/// Words for the Helpers tab: the small helpers Otis built from the user's payments. Each card leads
/// with what the helper found, then what it does, then that Otis built it.
enum WatcherCopy {
    enum Pill: Equatable, Sendable { case notOn, on, new, paused, fixing }

    static func pill(_ w: Watcher) -> Pill {
        switch w.state {
        case .preview: .notOn
        case .paused: .paused
        case .broken: .fixing
        case .active: w.lastResult == .finding ? .new : .on
        }
    }

    static func label(_ p: Pill) -> String {
        switch p {
        case .notOn: "Not on yet"
        case .on: "On"
        case .new: "Something new"
        case .paused: "Paused"
        case .fixing: "Fixing"
        }
    }

    /// The big line on a card: the helper's latest result, in its own words.
    static func headline(_ w: Watcher) -> String {
        let summary = w.lastSummary?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !summary.isEmpty { return summary }
        return w.state == .preview ? "Ready when you are" : "Nothing new yet"
    }

    /// "I check once a week and when new payments come in."
    static func doesLine(_ w: Watcher) -> String {
        guard let when = checks(w) else { return "I check when you ask me to." }
        return "I check \(when.prefix(1).lowercased() + when.dropFirst())."
    }

    /// "Checked 4 min ago · next look Mon 7 Dec", "Turn it on and I'll keep checking", …
    static func statusLine(_ w: Watcher, now: Date) -> String {
        switch w.state {
        case .preview: return "Turn it on and I'll keep checking for you."
        case .broken: return "I'm fixing this one. It'll be back on its own."
        case .paused:
            guard let at = w.lastRunDate else { return "Paused. Turn it back on any time." }
            return "Paused · last checked \(RelativeTime.format(at, now: now))"
        case .active:
            var parts: [String] = []
            if let at = w.lastRunDate { parts.append("Checked \(RelativeTime.format(at, now: now))") }
            if let next = w.nextRunAt.flatMap(ISO8601.parse), next > now { parts.append("next look \(shortDay(next))") }
            return parts.isEmpty ? "On. The first check is coming." : parts.joined(separator: " · ")
        }
    }

    /// "Built by Otis · 5 Dec" (on cards) and "Built by Otis on 5 Dec, from your payments." (detail).
    static func builtBy(_ w: Watcher) -> String {
        guard let d = w.createdAt.flatMap(ISO8601.parse) else { return "Built by Otis" }
        return "Built by Otis · \(shortDate(d))"
    }

    static func builtFrom(_ w: Watcher) -> String {
        guard let d = w.createdAt.flatMap(ISO8601.parse) else { return "Built by Otis from your payments." }
        return "Built by Otis on \(shortDate(d)), from your payments."
    }

    /// "Checked 6 times · found 1 thing", from the recent checks the server keeps (the last 10).
    static func tally(_ w: Watcher) -> String? {
        let runs = w.recentRuns
        guard !runs.isEmpty else { return nil }
        let found = runs.filter { $0.result == .finding }.count
        let checked = runs.count == 1 ? "Checked once" : "Checked \(runs.count) times"
        let things = found == 0 ? "nothing new so far" : found == 1 ? "found 1 thing" : "found \(found) things"
        return "\(checked) · \(things)"
    }

    /// Helpers with something new first, then the ones that are on, then paused and fixing.
    static func sorted(_ list: [Watcher]) -> [Watcher] {
        func rank(_ w: Watcher) -> Int {
            switch pill(w) {
            case .new: 0
            case .on: 1
            case .fixing: 2
            case .paused: 3
            case .notOn: 4
            }
        }
        return list.enumerated().sorted { (rank($0.element), $0.offset) < (rank($1.element), $1.offset) }.map(\.element)
    }

    static let lessOftenCaption = "Less often checks half as often, and new-payment checks at most weekly."
    static let howItWorks = "I wrote a small check for this once. It runs by itself, and I only step in when it finds something new."
    static let readOnly = "Helpers only read your payments. They can't move money or share your data."

    /// SF Symbol for the helper's tile, from what it is about.
    static func icon(_ w: Watcher) -> String {
        let t = (w.title + " " + w.id).lowercased()
        if t.contains("safe") || t.contains("spend") || t.contains("forecast") || t.contains("tight") { return "calendar.badge.clock" }
        if t.contains("pay") || t.contains("salary") { return "banknote" }
        if t.contains("subscri") { return "arrow.triangle.2.circlepath" }
        if t.contains("fee") { return "percent" }
        if t.contains("energy") || t.contains("bill") { return "bolt.fill" }
        return "sparkles"
    }

    /// "Once a week and when new payments come in", from the spec; nil when it only runs on request.
    static func checks(_ w: Watcher) -> String? {
        var parts: [String] = []
        switch w.schedule {
        case "daily": parts.append(w.frequency == .less ? "Every other morning" : "Every morning")
        case "weekly": parts.append(w.frequency == .less ? "Every other week" : "Once a week")
        case "monthly": parts.append(w.frequency == .less ? "Every other month" : "Once a month")
        default: break
        }
        let events = (w.onEvents ?? []).compactMap(eventPhrase)
        if !events.isEmpty {
            let when = events.joined(separator: " and ")
            parts.append(parts.isEmpty ? when.prefix(1).uppercased() + when.dropFirst() : "and \(when)")
        }
        return parts.isEmpty ? nil : parts.joined(separator: " ")
    }

    private static func eventPhrase(_ event: String) -> String? {
        switch event {
        case "transactions.new": "when new payments come in"
        case "salary.detected": "when your salary lands"
        default: nil
        }
    }

    private static func shortDate(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.dateFormat = "d MMM"
        return f.string(from: d)
    }

    private static func shortDay(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.dateFormat = "EEE d MMM"
        return f.string(from: d)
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
        let reach = switch frequency {
        case .urgent: "Only if money is about to leave or fall short"
        case .weekly: "Only when something changes; the rest waits for your Sunday recap"
        case .few, .daily: "Only when something changes, never more than once a day"
        }
        return [
            Detail(label: "Checks", value: checks(w) ?? "When you ask"),
            Detail(label: "Reads", value: "Your bank payments, read-only"),
            Detail(label: "May message you", value: reach),
            Detail(label: "Never", value: "Moves money, pays anyone or shares your data"),
            Detail(label: "Turn it off", value: "Any time, here in Helpers"),
        ]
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
