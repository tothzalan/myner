import Foundation

/// Money as Otis writes it: "€212", "€2,840", "€12.99", "−€4.90", "412 000 Ft". Pure, shared by the app
/// and the widget. Forints have no minor unit and use space grouping, as Hungarians write them.
enum Money {
    static func symbol(_ currency: String) -> String? {
        switch currency.uppercased() {
        case "EUR": return "€"
        case "USD": return "$"
        case "GBP": return "£"
        default: return nil
        }
    }

    /// `cents: nil` shows cents only when the amount has them.
    /// Currencies written without a minor unit.
    static let wholeOnly: Set<String> = ["HUF", "JPY", "KRW", "ISK"]

    static func format(_ amount: Double, currency: String, cents: Bool? = nil) -> String {
        let code = currency.uppercased()
        let showCents = !wholeOnly.contains(code) && (cents ?? (abs(amount).rounded() != abs(amount)))
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.numberStyle = .decimal
        f.usesGroupingSeparator = true
        f.groupingSeparator = code == "HUF" ? "\u{00A0}" : ","
        f.decimalSeparator = "."
        f.minimumFractionDigits = showCents ? 2 : 0
        f.maximumFractionDigits = showCents ? 2 : 0
        f.roundingMode = .halfUp
        let digits = f.string(from: NSNumber(value: abs(amount))) ?? String(abs(amount))
        let sign = amount < 0 && digits.contains(where: { $0 != "0" && $0.isNumber }) ? "\u{2212}" : ""
        if code == "HUF" { return "\(sign)\(digits)\u{00A0}Ft" }
        if let s = symbol(code) { return "\(sign)\(s)\(digits)" }
        return "\(sign)\(digits) \(code)"
    }
}

/// The words for the glance (top of Home and the widget). Pure, so every branch is tested.
enum GlanceCopy {
    struct Spend: Equatable, Sendable {
        /// "Safe to spend until payday"
        let title: String
        /// "about €212"
        let amount: String
        /// "8 days ≈ €26 a day", nil when payday is unknown.
        let detail: String?
    }

    /// The forecast card, or nil when there is no fresh forecast (or Otis is paused).
    static func spend(_ g: Glance) -> Spend? {
        guard !g.paused, let safe = g.safeToSpend else { return nil }
        let amount = "about " + Money.format(safe.rounded(.down), currency: g.currency, cents: false)
        var detail: String?
        if let days = g.daysToPayday {
            detail = [daysCount(days), perDay(safe, days: days, currency: g.currency)].compactMap { $0 }.joined(separator: " ")
        }
        return Spend(title: "Safe to spend until payday", amount: amount, detail: detail)
    }

    /// "8 days", "1 day", "Payday today"
    static func daysCount(_ days: Int) -> String {
        switch days {
        case ..<1: return "Payday today"
        case 1: return "1 day"
        default: return "\(days) days"
        }
    }

    /// "8 days to payday", "1 day to payday", "Payday today"; nil when unknown.
    static func daysToPayday(_ days: Int?) -> String? {
        guard let days else { return nil }
        return days < 1 ? "Payday today" : "\(daysCount(days)) to payday"
    }

    /// "≈ €26 a day", rounded down: a forecast should never promise more than it has.
    static func perDay(_ safe: Double, days: Int, currency: String) -> String? {
        guard days > 0, safe > 0 else { return nil }
        return "≈ " + Money.format((safe / Double(days)).rounded(.down), currency: currency, cents: false) + " a day"
    }

    /// The widget's big number: "≈ €212", nil without a fresh forecast or while paused.
    static func widgetNumber(_ g: Glance) -> String? {
        guard !g.paused, let safe = g.safeToSpend else { return nil }
        return "≈ " + Money.format(safe.rounded(.down), currency: g.currency, cents: false)
    }

    /// The line under the widget's number.
    static func widgetCaption(_ g: Glance) -> String {
        if g.paused { return "Resting until you wake me" }
        let days = daysToPayday(g.daysToPayday)
        if g.safeToSpend != nil { return ["safe to spend", days].compactMap { $0 }.joined(separator: " · ") }
        return days ?? "Watching your money"
    }

    /// What Otis's face means, in words (widget and VoiceOver).
    static func moodLine(_ g: Glance) -> String {
        switch g.mood {
        case .calm: return "All calm"
        case .peeking: return g.openProposals == 1 ? "Peeking: one thing for you" : "Peeking: \(g.openProposals) things for you"
        case .glad: return "Glad: that went well"
        case .sleeping: return "Sleeping"
        }
    }
}
