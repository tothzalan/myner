import Foundation

// Types for the platform API (backend/src/myner/api/platform.py): watchers, proposals, glance, stories, sources,
// settings. Decoded with `convertFromSnakeCase`. Unknown enum values fall back to a safe case so a
// newer backend never breaks decoding.

/// Decodes a string enum, falling back to `fallback` for values this build does not know.
protocol LenientEnum: RawRepresentable, Codable, Sendable where RawValue == String {
    static var fallback: Self { get }
}

extension LenientEnum {
    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = Self(rawValue: raw) ?? Self.fallback
    }
}

// MARK: Watchers

struct WatcherRun: Codable, Hashable, Sendable {
    let at: String
    let result: Watcher.Result
    let summary: String
    /// What started it: "schedule", "event", "manual" (Run now) or "setup" (the first run). Nil on older runs.
    var trigger: String? = nil

    var date: Date? { ISO8601.parse(at) }
}

struct Watcher: Codable, Hashable, Sendable, Identifiable {
    enum State: String, LenientEnum { case preview, active, paused, broken; static let fallback = State.active }
    enum Frequency: String, LenientEnum { case normal, less; static let fallback = Frequency.normal }
    enum Result: String, LenientEnum { case quiet, finding, error; static let fallback = Result.quiet }

    let id: String
    let title: String
    let promise: String
    let script: String?
    let schedule: String?
    let onEvents: [String]?
    var state: State
    var frequency: Frequency
    let createdAt: String?
    let lastRunAt: String?
    let lastResult: Result?
    let lastSummary: String?
    let nextRunAt: String?
    let runs: [WatcherRun]?
    let dashboard: String?
    /// Why Otis built it, from the user's data, in his words.
    var because: String? = nil
    /// What it does each time, without the timing: the card's "Then" line.
    var does: String? = nil

    var lastRunDate: Date? { lastRunAt.flatMap(ISO8601.parse) }
    var recentRuns: [WatcherRun] { runs ?? [] }
}

/// PATCH /users/{id}/watchers/{wid}: either field, or both.
struct WatcherPatch: Codable, Equatable, Sendable {
    var state: Watcher.State?
    var frequency: Watcher.Frequency?
}

// MARK: Proposals

enum Decision: String, Codable, Sendable, CaseIterable {
    case approve
    case notNow = "not_now"
    case never
}

struct Proposal: Codable, Hashable, Sendable, Identifiable {
    enum Kind: String, LenientEnum { case action, watcher, question; static let fallback = Kind.action }
    enum Confidence: String, LenientEnum { case high, medium, low; static let fallback = Confidence.medium }
    enum Urgency: String, LenientEnum {
        case now, soon, whenever
        static let fallback = Urgency.whenever
        /// Lower sorts first.
        var rank: Int { switch self { case .now: 0; case .soon: 1; case .whenever: 2 } }
    }
    enum Status: String, LenientEnum {
        case open, queued, approved, dismissed, muted, expired
        static let fallback = Status.queued
    }

    let id: String
    let kind: Kind
    let title: String
    let because: String
    let action: String
    let effect: String
    let evidence: [String]?
    let amount: Double?
    let confidence: Confidence
    let urgency: Urgency
    var status: Status
    let watcherId: String?
    var dashboard: String? = nil
    /// The amount's currency, from the payments behind it (older cards have none).
    var currency: String? = nil
    /// A new automation's first result, e.g. "Safe to spend: 412,000 HUF until 10 Dec".
    var preview: String? = nil
    /// A change Otis found: the charge before and after, per `period` ("month", "year", "once").
    var was: Double? = nil
    var now: Double? = nil
    var period: String? = nil
    /// What it means over a year, signed: +6,000 means it costs that much more a year.
    var yearlyImpact: Double? = nil
    /// "Charged yesterday": why this card is here today.
    var whyNow: String? = nil
    /// The last few charges, oldest first, for the card's mini chart.
    var history: [Double]? = nil
    /// What the same costs elsewhere per period (the cheapest bank package, say).
    var alternative: Double? = nil
    /// Who charged it, from the payments behind the card.
    var payee: String? = nil
    let createdAt: String
    let expiresAt: String?
    var decidedAt: String?
    var decision: Decision?

    var receipts: [String] { evidence ?? [] }
}

/// A bank transaction behind a proposal (`GET /users/{id}/transactions?ids=`).
struct Transaction: Codable, Hashable, Sendable, Identifiable {
    let id: String
    let bookingDate: String
    let amount: Double
    let currency: String
    let counterparty: String?
    let description: String?
    let category: String?
}

// MARK: Glance

struct Glance: Codable, Hashable, Sendable {
    enum Mood: String, LenientEnum { case calm, peeking, glad, sleeping; static let fallback = Mood.calm }

    let safeToSpend: Double?
    let low: Double?
    let high: Double?
    let currency: String
    let payday: String?
    let daysToPayday: Int?
    let computedAt: String?
    let mood: Mood
    let headline: String
    let openProposals: Int
    let topProposal: Proposal?
    let paused: Bool
}

// MARK: Stories

struct StoryLine: Codable, Hashable, Sendable {
    let label: String
    let value: String
}

struct StoryCard: Codable, Hashable, Sendable {
    let headline: String
    let number: String?
    let caption: String?
    let lines: [StoryLine]?
    let evidence: [String]?
}

struct Story: Codable, Hashable, Sendable, Identifiable {
    enum Kind: String, LenientEnum {
        case firstLook = "first_look", recap
        static let fallback = Kind.recap
    }

    let id: String
    let kind: Kind
    let title: String
    let createdAt: String
    let cards: [StoryCard]
    let proposalId: String?
    /// First look only: facts Otis will build on, shown so the user can correct one.
    var noticed: [StoryLine]? = nil
    var seen: Bool
    /// The fallback first look, counted without Otis (his run hit a limit or the model was down).
    var plain: Bool? = nil
}

/// `GET /users/{id}/watching/summary` (newer servers): what Otis keeps an eye on and what he has found,
/// for the Automations header. Every field is optional; older servers 404 and the app counts locally.
struct WatchingSummary: Decodable, Equatable, Sendable {
    var payees: Int? = nil
    var accounts: Int? = nil
    var foundYearly: Double? = nil
    var currency: String? = nil
}

/// What the platform has counted from the bank data so far, shown on the Connected screen while Otis
/// works. Plain counting; which payments are subscriptions is Otis's call and comes with his story.
struct FirstLookFacts: Decodable, Equatable, Sendable {
    struct Payday: Decodable, Equatable, Sendable {
        let day: Int
        let next: String
    }

    struct Recurring: Decodable, Equatable, Sendable {
        let counterparty: String
        let amount: Double
        var previous: Double? = nil
    }

    let ready: Bool
    let transactions: Int
    let accounts: Int
    var currency: String? = nil
    var payday: Payday? = nil
    var recurring: [Recurring]? = nil
    var recurringTotal: Double? = nil
}

// MARK: Sources and banks

struct Bank: Codable, Hashable, Sendable, Identifiable {
    let id: String
    let name: String
    let short: String
    let color: String
    let popular: Bool

    /// "#F26A1B" → 0xF26A1B; nil for anything else.
    var hex: UInt32? {
        let s = color.hasPrefix("#") ? String(color.dropFirst()) : color
        guard s.count == 6 else { return nil }
        return UInt32(s, radix: 16)
    }
}

struct SourceAccount: Codable, Hashable, Sendable, Identifiable {
    let id: String
    let name: String
    let ibanLast4: String?
    /// Sources saved before the backend sent it have none.
    var currency: String? = nil
}

/// One line of a source's account list. A bank like Revolut opens an account per currency, each with
/// the holder's name, so accounts that look alike are grouped by currency instead of listed eight times.
struct AccountLine: Hashable, Sendable, Identifiable {
    let id: String
    let title: String
    let count: Int
    let ibanLast4: String?
}

struct Source: Codable, Hashable, Sendable, Identifiable {
    enum Status: String, LenientEnum { case active, reconfirm, expired; static let fallback = Status.active }

    let id: String
    let kind: String
    let bank: String
    let name: String
    let accounts: [SourceAccount]
    let status: Status
    let validUntil: String?
    let connectedAt: String?
    let lastSyncedAt: String?

    /// The accounts as the user should read them, in the bank's order: by currency when they all share
    /// one name (Revolut's "HUF account ×4"), else by name, with the currency when the bank sent it.
    var accountLines: [AccountLine] {
        let byName = Set(accounts.map(\.name)).count > 1
        var order: [String] = []
        var groups: [String: [SourceAccount]] = [:]
        for a in accounts {
            let key = byName ? "\(a.name)|\(a.currency ?? "")" : (a.currency ?? "")
            if groups[key] == nil { order.append(key) }
            groups[key, default: []].append(a)
        }
        return order.compactMap { key in
            guard let group = groups[key], let first = group.first else { return nil }
            let title = byName
                ? first.currency.map { "\(first.name) · \($0)" } ?? first.name
                : first.currency.map { "\($0) account" } ?? first.name
            let last4 = group.compactMap(\.ibanLast4).first { !$0.isEmpty }
            return AccountLine(id: key, title: title, count: group.count, ibanLast4: last4)
        }
    }

    /// The currencies held here, in the bank's order.
    var currencies: [String] {
        var seen: [String] = []
        for c in accounts.compactMap(\.currency) where !seen.contains(c) { seen.append(c) }
        return seen
    }

    /// One line for the whole source: "8 accounts · HUF, USD, EUR", or "Betaalrekening ··4471" for one.
    var accountsSummary: String {
        if accounts.count == 1, let a = accounts.first {
            let last4 = a.ibanLast4.flatMap { $0.isEmpty ? nil : "··\($0)" }
            return [a.name, last4].compactMap { $0 }.joined(separator: " ")
        }
        let count = "\(accounts.count) accounts"
        return currencies.isEmpty ? count : "\(count) · \(currencies.joined(separator: ", "))"
    }
}

struct OnboardingProfile: Decodable, Equatable, Sendable {
    let name: String?
    /// Older profiles have these; onboarding now asks only name, goals and what matters.
    var ageGroup: String? = nil
    var currentSituation: String? = nil
    var spendingHabits: String? = nil
    let financialGoals: [String]
    let appValues: [String]
    var completedAt: String? = nil
}

struct OnboardingProfileRequest: Encodable, Equatable, Sendable {
    let name: String
    /// Not asked any more (nil is left out of the JSON); the bank data says how someone spends.
    var ageGroup: String? = nil
    var currentSituation: String? = nil
    var spendingHabits: String? = nil
    let financialGoals: [String]
    let appValues: [String]

    enum CodingKeys: String, CodingKey {
        case name
        case ageGroup = "age_group"
        case currentSituation = "current_situation"
        case spendingHabits = "spending_habits"
        case financialGoals = "financial_goals"
        case appValues = "app_values"
    }
}

struct ConnectStart: Codable, Hashable, Sendable {
    let sessionId: String
    let authUrl: String
    /// Real banks (Enable Banking): the redirect URL the provider sends the user to when the bank is
    /// done. Nothing serves it locally, so the app catches it and opens `returnUrl` with its query.
    var redirectUrl: String?
    var returnUrl: String?

    /// Where to send the bank's redirect, when this connect needs it caught.
    var redirectCatch: BankRedirect? {
        guard let r = redirectUrl.flatMap(URL.init(string:)), let back = returnUrl.flatMap(URL.init(string:)) else { return nil }
        return BankRedirect(redirect: r, returnTo: back)
    }
}

/// Turns the provider's redirect (e.g. https://localhost:8000/callback?code=…&state=…) into our
/// backend's return route with the same query. Pure, so it can be tested.
struct BankRedirect: Hashable, Sendable {
    let redirect: URL
    let returnTo: URL

    func rewrite(_ url: URL) -> URL? {
        guard url.scheme == redirect.scheme, url.host == redirect.host, url.port == redirect.port,
              url.path == redirect.path,
              var back = URLComponents(url: returnTo, resolvingAgainstBaseURL: false) else { return nil }
        back.percentEncodedQuery = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedQuery
        return back.url
    }
}

// MARK: Settings

struct Settings: Codable, Hashable, Sendable {
    enum Frequency: String, LenientEnum, CaseIterable {
        case urgent, weekly, few, daily
        static let fallback = Frequency.weekly
    }
    enum Tone: String, LenientEnum, CaseIterable { case warm, direct; static let fallback = Tone.warm }

    var frequency: Frequency
    var paused: Bool
    var lockScreenAmounts: Bool
    var tone: Tone
    /// IANA name the backend reads reminder times in; the app sends `TimeZone.current` at launch.
    var timezone: String? = nil

    static let defaults = Settings(frequency: .weekly, paused: false, lockScreenAmounts: false, tone: .warm)
}

/// PATCH /users/{id}/settings: only the fields that changed are sent.
struct SettingsPatch: Codable, Equatable, Sendable {
    var frequency: Settings.Frequency?
    var paused: Bool?
    var lockScreenAmounts: Bool?
    var tone: Settings.Tone?
    var timezone: String?

    enum CodingKeys: String, CodingKey {
        case frequency, paused, tone, timezone
        case lockScreenAmounts = "lock_screen_amounts"
    }
}

/// A dated note Otis set (GET /users/{id}/reminders). The phone delivers it as a local notification,
/// so it fires on time even offline; nothing on the server wakes for it.
struct Reminder: Codable, Hashable, Identifiable, Sendable {
    let id: String
    let title: String
    let body: String
    /// ISO 8601 with the user's UTC offset, e.g. 2026-12-17T09:00:00+01:00.
    let fireAt: String
    let timezone: String
    var because: String = ""
    var watcherId: String?

    var date: Date? { ISO8601.parse(fireAt) }
}

/// Body of PUT /users/{id}/memory/topics/{path}.
struct TopicEdit: Codable, Equatable, Sendable {
    let description: String
    let content: String
}

// MARK: Money Insights (GET /users/{id}/insights)

enum InsightPeriod: String, Codable, CaseIterable, Sendable, Identifiable {
    case cycle
    case thirtyDays = "30d"
    case ninetyDays = "90d"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .cycle: "Since payday"
        case .thirtyDays: "30 days"
        case .ninetyDays: "3 months"
        }
    }
}

struct UpcomingBill: Codable, Hashable, Sendable, Identifiable {
    let date: String
    let counterparty: String
    let amount: Double

    var id: String { "\(date)-\(counterparty)-\(amount)" }
}

struct RunwayPoint: Codable, Hashable, Sendable, Identifiable {
    let date: String
    let balance: Double
    let projected: Bool
    let low: Double?
    let high: Double?
    let event: String?

    var id: String { "\(projected ? "p" : "h")-\(date)" }
}

struct RunwaySeries: Codable, Hashable, Sendable {
    let currency: String
    let currentBalance: Double
    let safeToSpend: Double?
    let low: Double?
    let high: Double?
    let payday: String?
    let daysToPayday: Int?
    let history: [RunwayPoint]
    let projection: [RunwayPoint]
    let upcomingBills: [UpcomingBill]
}

struct PacePoint: Codable, Hashable, Sendable, Identifiable {
    let day: Int
    let date: String
    let label: String
    let actual: Double?
    let usual: Double

    var id: Int { day }
}

struct PaceSeries: Codable, Hashable, Sendable {
    enum BucketKind: String, LenientEnum {
        case dailyCumulative = "daily_cumulative"
        case weekly
        static let fallback = BucketKind.dailyCumulative
    }

    let bucketKind: BucketKind
    let periodLabel: String
    let spentSoFar: Double
    let usualAtThisPoint: Double?
    let delta: Double?
    let points: [PacePoint]
}

struct MerchantTotal: Codable, Hashable, Sendable, Identifiable {
    let name: String
    let amount: Double
    let count: Int

    var id: String { name }
}

struct CategorySlice: Codable, Hashable, Sendable, Identifiable {
    enum Kind: String, LenientEnum {
        case fixed, everyday
        static let fallback = Kind.everyday
    }

    let key: String
    let label: String
    let kind: Kind
    let amount: Double
    let share: Double
    let usualAmount: Double?
    let delta: Double?
    let topMerchants: [MerchantTotal]

    var id: String { key }
}

struct CategoryBreakdown: Codable, Hashable, Sendable {
    let periodLabel: String
    let totalSpent: Double
    let fixedTotal: Double
    let everydayTotal: Double
    let categories: [CategorySlice]
}

struct MoneyInsights: Codable, Hashable, Sendable {
    let period: String
    let currency: String
    let asOf: String
    let hasData: Bool
    let paused: Bool
    let runway: RunwaySeries
    let pace: PaceSeries
    let breakdown: CategoryBreakdown
}
