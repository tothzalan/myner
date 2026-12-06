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

/// Words for the Automations tab: small automations Otis set up from the user's payments. Each card reads
/// like a Shortcuts automation: its latest result, then When (schedule and bank events) and Then (what it
/// does). In code and the API they are still "watchers".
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

    /// The big line on a card: the latest result, in its own words.
    static func headline(_ w: Watcher) -> String {
        let summary = w.lastSummary?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !summary.isEmpty { return summary }
        return w.state == .preview ? "Ready when you are" : "Nothing new yet"
    }

    /// "Once a week and when new payments come in"
    static func whenLine(_ w: Watcher) -> String { checks(w) ?? "Only when you run it" }

    /// One small symbol per trigger: a clock for the schedule, a card for new payments, a note for salary.
    static func whenIcons(_ w: Watcher) -> [String] {
        var icons: [String] = []
        if w.schedule != nil { icons.append("clock") }
        for e in w.onEvents ?? [] {
            switch e {
            case "transactions.new": icons.append("creditcard")
            case "salary.detected": icons.append("banknote")
            default: break
            }
        }
        return icons.isEmpty ? ["hand.tap"] : icons
    }

    /// "Compare your subscriptions with last month and tell you if a price changes". From `does`, or, for
    /// automations made before it existed, from the promise with its timing taken off.
    static func thenLine(_ w: Watcher) -> String {
        let does = w.does?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !does.isEmpty { return trimmedSentence(does) }
        var text = w.promise.trimmingCharacters(in: .whitespacesAndNewlines)
        if let r = text.range(of: #"^(Every|Once|Each|On|When|Whenever)\b[^,]*?\bI(?:'ll| will)?\s+"#, options: .regularExpression) {
            text.removeSubrange(r)
        }
        return trimmedSentence(text.prefix(1).uppercased() + text.dropFirst())
    }

    /// The card's last line: "Checked 4 min ago · Next Sat 12 Dec", or what state it is in.
    static func statusLine(_ w: Watcher, now: Date) -> String {
        switch w.state {
        case .preview: return "Turn it on and it runs by itself."
        case .broken: return "I'm fixing this one. It'll be back on its own."
        case .paused:
            guard let at = w.lastRunDate else { return "Paused. Turn it back on any time." }
            return "Paused · last checked \(RelativeTime.format(at, now: now))"
        case .active:
            var parts: [String] = []
            if let at = w.lastRunDate { parts.append("Checked \(RelativeTime.format(at, now: now))") }
            if let next = nextRun(w, now: now) { parts.append("Next \(next)") }
            return parts.isEmpty ? "On. The first run is coming." : parts.joined(separator: " · ")
        }
    }

    /// "Sat 12 Dec", or nil when nothing is booked (paused, events only, or the time has passed).
    static func nextRun(_ w: Watcher, now: Date) -> String? {
        guard w.state == .active, let next = w.nextRunAt.flatMap(ISO8601.parse), next > now else { return nil }
        return shortDay(next)
    }

    /// "Built by Otis · 5 Dec" (on cards) and "Built by Otis on 5 Dec, from your payments." (detail).
    static func builtBy(_ w: Watcher) -> String {
        guard let d = w.createdAt.flatMap(ISO8601.parse) else { return "Built by Otis" }
        return "Built by Otis · \(shortDate(d))"
    }

    /// "Built by Otis on 5 Dec because your subscriptions renew on different days." on every card, so it's
    /// clear he made it himself and why. Nil when there is no reason to give (the card keeps `builtBy`).
    static func provenance(_ w: Watcher) -> String? {
        guard let reason = w.because?.trimmingCharacters(in: .whitespacesAndNewlines), !reason.isEmpty else { return nil }
        let on = w.createdAt.flatMap(ISO8601.parse).map { " on \(shortDate($0))" } ?? ""
        let because = reason.prefix(1).lowercased() + reason.dropFirst()
        let line = "Built by Otis\(on) because \(because)"
        return line.hasSuffix(".") ? line : line + "."
    }

    /// The Automations header in Otis's words: "I'm watching 14 payees and 2 accounts. Found so far:
    /// 46,800 Ft a year." Each part is left out when unknown; nil when nothing is known yet.
    static func watchingHeader(payees: Int?, accounts: Int?, foundYearly: Double?, currency: String?) -> String? {
        func count(_ n: Int, _ one: String) -> String { n == 1 ? "1 \(one)" : "\(n) \(one)s" }
        var watched: [String] = []
        if let payees, payees > 0 { watched.append(count(payees, "payee")) }
        if let accounts, accounts > 0 { watched.append(count(accounts, "account")) }
        var out: [String] = []
        if !watched.isEmpty { out.append("I'm watching \(watched.joined(separator: " and ")).") }
        if let foundYearly, foundYearly > 0 {
            out.append("Found so far: \(Money.format(foundYearly.rounded(), currency: currency ?? "", cents: false)) a year.")
        }
        return out.isEmpty ? nil : out.joined(separator: " ")
    }

    static func builtFrom(_ w: Watcher) -> String {
        guard let d = w.createdAt.flatMap(ISO8601.parse) else { return "Built by Otis from your payments." }
        return "Built by Otis on \(shortDate(d)), from your payments."
    }

    /// "Ran 6 times · found 1 thing", from the recent runs the server keeps (the last 10).
    static func tally(_ w: Watcher) -> String? {
        let runs = w.recentRuns
        guard !runs.isEmpty else { return nil }
        let found = runs.filter { $0.result == .finding }.count
        let ran = runs.count == 1 ? "Ran once" : "Ran \(runs.count) times"
        let things = found == 0 ? "nothing new so far" : found == 1 ? "found 1 thing" : "found \(found) things"
        return "\(ran) · \(things)"
    }

    /// One line of the run log.
    struct LogEntry: Equatable, Sendable {
        let date: Date?
        let result: Watcher.Result
        let text: String
        let trigger: String
    }

    static func log(_ w: Watcher) -> [LogEntry] {
        w.recentRuns.map { run in
            let summary = run.summary.trimmingCharacters(in: .whitespacesAndNewlines)
            let text = switch run.result {
            case .error: "Couldn't run"
            case .finding: summary.isEmpty ? "Found something new" : summary
            case .quiet: summary.isEmpty ? "Nothing new" : summary
            }
            return LogEntry(date: run.date, result: run.result, text: text, trigger: triggerLabel(run.trigger))
        }
    }

    static func triggerLabel(_ trigger: String?) -> String {
        switch trigger {
        case "manual": "You ran it"
        case "event": "New payments"
        case "setup": "First run"
        default: "On schedule"
        }
    }

    /// Something new first, then the ones that are on, then fixing and paused.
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

    static let lessOftenCaption = "Less often runs half as often, and new-payment runs at most weekly."
    static let howItWorks = "I wrote this automation once. It runs by itself, and I only step in when it finds something new."
    static let readOnly = "Automations only read your payments. They can't move money or share your data."
    static let runNowLimited = "It just ran. Try again in a minute."

    /// A ready-made automation to ask Otis for, Shortcuts-gallery style.
    struct Idea: Equatable, Sendable, Identifiable {
        let icon: String
        let title: String
        let when: String
        let then: String
        let prompt: String
        var id: String { title }
    }

    static let ideas: [Idea] = [
        Idea(icon: "arrow.triangle.2.circlepath", title: "Subscription check", when: "When new payments come in",
             then: "Tell you if a regular payment goes up",
             prompt: "Set up an automation that tells me when a subscription or regular payment goes up."),
        Idea(icon: "calendar.badge.clock", title: "Safe to spend", when: "Every morning",
             then: "Work out what you can spend until payday",
             prompt: "Set up an automation that works out each morning how much I can safely spend until payday."),
        Idea(icon: "banknote", title: "Payday plan", when: "When your salary lands",
             then: "Suggest how much to set aside",
             prompt: "Set up an automation that suggests how much to set aside when my salary lands."),
        Idea(icon: "percent", title: "Fee finder", when: "Once a month",
             then: "Look for bank fees you could avoid",
             prompt: "Set up an automation that looks once a month for bank fees I could avoid."),
    ]

    /// Ideas the user doesn't already have an automation for (matched by the tile's symbol).
    static func ideas(excluding list: [Watcher]) -> [Idea] {
        let have = Set(list.map(icon))
        return ideas.filter { !have.contains($0.icon) }
    }

    static let askPrefill = "Set up an automation that "

    /// SF Symbol for the automation's tile, from what it is about.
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

    private static func trimmedSentence(_ s: String) -> String {
        s.hasSuffix(".") ? String(s.dropLast()) : s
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
            Detail(label: "Runs", value: checks(w) ?? "When you run it"),
            Detail(label: "Reads", value: "Your bank payments, read-only"),
            Detail(label: "May message you", value: reach),
            Detail(label: "Never", value: "Moves money, pays anyone or shares your data"),
            Detail(label: "Turn it off", value: "Any time, here in Automations"),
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
