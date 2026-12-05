import Foundation

/// The words on Home's "Your money" card: one number, one takeaway, and labelled chart ends, so the
/// card is worth reading before anyone taps it. Pure, so every branch is tested.
enum MoneyCopy {
    struct Headline: Equatable, Sendable {
        /// "Safe to spend until payday" or "In your accounts today"
        let label: String
        /// "about 412,000 HUF" or "718,321 HUF"
        let amount: String
        /// "8 days ≈ 51,500 HUF a day", "8 days to payday", or nil.
        let detail: String?
    }

    /// Safe to spend once the forecast automation is on; until then, today's balance (never an empty card).
    static func headline(_ g: Glance, runway: RunwaySeries?) -> Headline? {
        if let spend = GlanceCopy.spend(g) {
            return Headline(label: spend.title, amount: spend.amount, detail: spend.detail)
        }
        guard !g.paused, let r = runway else { return nil }
        return Headline(
            label: "In your accounts today",
            amount: Money.format(r.currentBalance.rounded(.down), currency: r.currency, cents: false),
            detail: GlanceCopy.daysToPayday(r.daysToPayday ?? g.daysToPayday)
        )
    }

    /// What the dashed line means, in one sentence: "About 540,000 HUF left by payday on 10 Dec, after
    /// 2 bills." Says plainly when the projection runs short.
    static func takeaway(_ r: RunwaySeries) -> String? {
        let bills = r.upcomingBills.count
        let after = bills == 0 ? "" : bills == 1 ? ", after 1 bill" : ", after \(bills) bills"
        guard let end = r.projection.last else {
            guard bills > 0 else { return nil }
            let total = r.upcomingBills.reduce(0) { $0 + abs($1.amount) }
            return "\(bills == 1 ? "1 bill" : "\(bills) bills") coming up: \(Money.format(total, currency: r.currency, cents: false))."
        }
        let when = r.payday.flatMap { shortDate($0) }.map { "by payday on \($0)" } ?? "in two weeks"
        if end.balance < 0 {
            let short = Money.format(abs(end.balance).rounded(.up), currency: r.currency, cents: false)
            return "At your usual pace you'd be about \(short) short \(when)\(after)."
        }
        let left = Money.format(end.balance.rounded(.down), currency: r.currency, cents: false)
        return "About \(left) left \(when)\(after)."
    }

    /// The chart's two ends: "Today" and the projection's last day ("10 Dec"), each with its balance.
    static func ends(_ r: RunwaySeries) -> (start: String, end: String?) {
        let start = "Today · " + Money.format(r.currentBalance.rounded(.down), currency: r.currency, cents: false)
        guard let last = r.projection.last, let day = shortDate(last.date) else { return (start, nil) }
        return (start, day + " · ≈ " + Money.format(last.balance.rounded(.down), currency: r.currency, cents: false))
    }

    /// "2026-12-10" → "10 Dec" (or "10 Dec 2026" with `year`). The app's one day format.
    static func shortDate(_ iso: String, year: Bool = false) -> String? {
        guard let d = dayParser.date(from: String(iso.prefix(10))) else { return nil }
        return (year ? dayYearOut : dayOut).string(from: d)
    }

    private static let dayParser: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    private static let dayOut: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "d MMM"
        return f
    }()

    private static let dayYearOut: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "d MMM yyyy"
        return f
    }()
}
