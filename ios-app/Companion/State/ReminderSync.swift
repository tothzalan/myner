import Foundation

/// Keeps the phone's pending local notifications in step with the server's reminder list.
/// The server list is the truth: new future reminders are scheduled, pending ones that are no longer
/// listed (cancelled, or removed by a reset) are taken off. Reminders already shown are left alone.
enum ReminderSync {
    static let prefix = "reminder-"

    static func identifier(_ id: String) -> String { prefix + id }

    struct Plan: Equatable {
        var add: [Reminder] = []
        /// Notification identifiers to remove.
        var remove: [String] = []
        var isEmpty: Bool { add.isEmpty && remove.isEmpty }
    }

    /// - Parameter pending: identifiers of every pending notification request (others are ignored).
    static func plan(server: [Reminder], pending: Set<String>, now: Date) -> Plan {
        let future = server.filter { ($0.date ?? .distantPast) > now }
        let wanted = Set(future.map { identifier($0.id) })
        return Plan(
            add: future.filter { !pending.contains(identifier($0.id)) },
            remove: pending.filter { $0.hasPrefix(prefix) && !wanted.contains($0) }.sorted()
        )
    }

    /// The wall-clock fields of the reminder in the zone it was set in. With `timeZone` set, the
    /// trigger fires at that instant wherever the phone is.
    static func components(_ r: Reminder) -> DateComponents? {
        guard let date = r.date else { return nil }
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: r.timezone) ?? .current
        var comps = cal.dateComponents([.year, .month, .day, .hour, .minute], from: date)
        comps.timeZone = cal.timeZone
        return comps
    }
}

enum ReminderCopy {
    /// "Thu 17 Dec · 09:00", in the phone's own zone (where the user will see it).
    static func when(_ r: Reminder, zone: TimeZone = .current) -> String {
        guard let date = r.date else { return r.fireAt }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = zone
        f.dateFormat = "EEE d MMM · HH:mm"
        return f.string(from: date)
    }

    static let sectionTitle = "Reminders on your phone"
    static let footer = "Your phone shows these at the time, even offline. Swipe one to cancel it."
}
