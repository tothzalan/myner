import Foundation

/// Any JSON value. Used for free-form fields (inbox `data`, dev agent-db rows).
enum JSONValue: Codable, Hashable, Sendable {
    case string(String), number(Double), bool(Bool), object([String: JSONValue]), array([JSONValue]), null

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .bool(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }

    /// A short human-readable rendering.
    var text: String {
        switch self {
        case .string(let v): return v
        case .number(let v): return v.rounded() == v ? String(Int(v)) : String(v)
        case .bool(let v): return v ? "yes" : "no"
        case .null: return ""
        case .object, .array:
            let data = (try? JSONEncoder().encode(self)) ?? Data()
            return String(decoding: data, as: UTF8.self)
        }
    }
}

typealias Row = [String: JSONValue]

extension Dictionary where Key == String, Value == JSONValue {
    func string(_ key: String) -> String { self[key]?.text ?? "" }
}

/// Mirrors `myner.models.InboxItem`.
struct InboxItem: Codable, Identifiable, Hashable, Sendable {
    enum Kind: String, Codable, Sendable { case notification, chatReply = "chat_reply" }
    enum Status: String, Codable, Sendable { case new, opened, dismissed, muted }

    let id: String
    let userId: String
    let kind: Kind
    let title: String
    let body: String
    let template: String?
    let createdAt: String
    let wakeId: String?
    var status: Status
    let data: [String: JSONValue]

    var inReplyTo: String? {
        if case .string(let v)? = data["in_reply_to"] { return v }
        return nil
    }

    var date: Date? { ISO8601.parse(createdAt) }

    /// Set when the notification is about a proposal, so its actions can answer it.
    var proposalId: String? {
        if case .string(let v)? = data["proposal_id"], !v.isEmpty { return v }
        return nil
    }
}

/// Feedback actions the backend accepts (`myner.core.inbox.Feedback`).
enum Feedback: String, Codable, Sendable { case opened, dismissed, muted }

struct Accepted: Codable, Sendable {
    let wakeId: String
    let messageId: String?
}

struct DashboardInfo: Codable, Identifiable, Hashable, Sendable {
    let name: String
    let title: String
    let updatedAt: String
    /// The period and definition, e.g. "Food = groceries + takeaway, 28 Nov–6 Dec" (newer servers).
    var caption: String? = nil
    /// Where it was made: "chat" for a one-off answer, "watcher" or "money" for kept charts (newer servers).
    var origin: String? = nil
    var id: String { name }

    /// Your money lists only kept charts: a one-off chart from chat stays in its conversation.
    /// Without an origin (older servers) every chart is listed, as before.
    var listedInMoney: Bool { origin?.lowercased() != "chat" }
}

/// One turn of `GET /users/{id}/chats` (memory.db chat_turns).
struct ChatTurn: Codable, Hashable, Sendable {
    let id: Int
    let role: String
    let content: String
    let at: String?
}

/// A memory topic: `GET /users/{id}/memory` lists them, `/memory/topics/{path}` adds the content.
struct MemoryTopic: Codable, Hashable, Sendable, Identifiable {
    let path: String
    let description: String
    let sensitive: Bool
    let updatedAt: String
    var content: String?

    var id: String { path }
    /// "/memories/about-me.md" → "About me"
    var title: String {
        let name = path.split(separator: "/").last.map(String.init) ?? path
        let base = name.hasSuffix(".md") ? String(name.dropLast(3)) : name
        let words = base.replacingOccurrences(of: "-", with: " ").replacingOccurrences(of: "_", with: " ")
        return words.prefix(1).uppercased() + words.dropFirst()
    }
}

struct MemoryIndex: Codable, Sendable {
    let topics: [MemoryTopic]
}

struct Health: Codable, Sendable {
    let ok: Bool
    let env: String
}

enum ISO8601 {
    static func parse(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        if let d = f.date(from: s) { return d }
        let m = DateFormatter()
        m.locale = Locale(identifier: "en_US_POSIX")
        m.dateFormat = "yyyy-MM-dd'T'HH:mmxxx"
        if let d = m.date(from: s) { return d }
        // SQLite CURRENT_TIMESTAMP: "2026-12-04 19:51:28" (UTC)
        let g = DateFormatter()
        g.locale = Locale(identifier: "en_US_POSIX")
        g.timeZone = TimeZone(identifier: "UTC")
        g.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return g.date(from: String(s.prefix(19)).replacingOccurrences(of: "T", with: " "))
    }
}

/// Mirrors `myner.core.activity`: what one wake is doing, with friendly step labels.
struct WakeActivity: Codable, Identifiable, Hashable, Sendable {
    enum Phase: String, Codable, Sendable {
        case starting, thinking, working, waiting, done, failed

        init(from decoder: Decoder) throws {
            let raw = try decoder.singleValueContainer().decode(String.self)
            self = Phase(rawValue: raw) ?? .working
        }

        /// Still in flight: the app keeps showing progress.
        var isActive: Bool { self != .done && self != .failed }
    }

    struct Step: Codable, Hashable, Sendable {
        enum Status: String, Codable, Sendable { case running, done, error }
        let label: String
        let tool: String
        let status: Status
        let at: String
    }

    let wakeId: String
    let kind: String
    let reason: String
    let messageId: String?
    let phase: Phase
    let detail: String
    let steps: [Step]
    let startedAt: String
    let updatedAt: String

    var id: String { wakeId }
    var startDate: Date? { ISO8601.parse(startedAt) }
}
