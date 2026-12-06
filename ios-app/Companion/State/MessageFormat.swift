import Foundation
import SwiftUI

/// One block of an Otis message, after toning down the model's markdown for a phone:
/// headings become a bold lead line, tables become simple rows, rules disappear, code stays plain.
enum MessageBlock: Equatable, Sendable {
    case paragraph(String)
    case lead(String)
    case bullets([String])
    case numbered([String])
    case code(String)
    case chart(String)
}

/// Pure markdown handling for chat. Block structure is parsed here; inline styles (bold, italic,
/// links) use Foundation's inline markdown, and money amounts get a gentle emphasis.
enum MessageFormat {
    static func blocks(_ text: String) -> [MessageBlock] {
        var out: [MessageBlock] = []
        var paragraph: [String] = []
        var bullets: [String] = []
        var numbered: [String] = []
        var code: [String]?
        // At most one of paragraph / bullets / numbered is non-empty at a time.

        func flush() {
            if !paragraph.isEmpty { out.append(.paragraph(paragraph.joined(separator: " "))); paragraph = [] }
            if !bullets.isEmpty { out.append(.bullets(bullets)); bullets = [] }
            if !numbered.isEmpty { out.append(.numbered(numbered)); numbered = [] }
        }

        for raw in text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("```") {
                if let body = code {
                    out.append(.code(body.joined(separator: "\n")))
                    code = nil
                } else {
                    flush()
                    code = []
                }
                continue
            }
            if code != nil { code?.append(raw); continue }

            if line.isEmpty || isRule(line) { flush(); continue }
            if let slug = chartSlug(line) {
                flush()
                out.append(.chart(slug))
                continue
            }
            if let heading = strip(line, prefix: #"^#{1,6}\s+"#) {
                flush()
                out.append(.lead(heading.replacingOccurrences(of: "**", with: "")))
                continue
            }
            if line.hasPrefix("|") {
                if isTableSeparator(line) {
                    if !bullets.isEmpty { bullets.removeLast() }  // the header row: the rows speak for themselves
                    continue
                }
                if !paragraph.isEmpty || !numbered.isEmpty { flush() }
                let cells = line.split(separator: "|").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                if !cells.isEmpty { bullets.append(cells.joined(separator: " · ")) }
                continue
            }
            if let item = strip(line, prefix: #"^[-*•+]\s+"#) {
                if !paragraph.isEmpty || !numbered.isEmpty { flush() }
                bullets.append(item)
                continue
            }
            if let item = strip(line, prefix: #"^\d{1,2}[.)]\s+"#) {
                if !paragraph.isEmpty || !bullets.isEmpty { flush() }
                numbered.append(item)
                continue
            }
            if let quoted = strip(line, prefix: #"^>\s?"#) {
                if !bullets.isEmpty || !numbered.isEmpty { flush() }
                paragraph.append(quoted)
                continue
            }
            if !bullets.isEmpty || !numbered.isEmpty { flush() }
            paragraph.append(line)
        }
        if let body = code { out.append(.code(body.joined(separator: "\n"))) }
        flush()
        return out
    }

    /// Inline markdown (bold, italic, code, links) with money amounts emphasised.
    static func inline(_ text: String, accent: Color? = nil) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            interpretedSyntax: .inlineOnlyPreservingWhitespace,
            failurePolicy: .returnPartiallyParsedIfPossible
        )
        var attr = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        for range in moneyRanges(in: attr) {
            attr[range].inlinePresentationIntent = .stronglyEmphasized
            if let accent { attr[range].foregroundColor = accent }
        }
        return attr
    }

    /// The text without markdown, for VoiceOver and copying.
    static func plain(_ text: String) -> String {
        blocks(text).compactMap { block -> String? in
            switch block {
            case .paragraph(let s), .lead(let s), .code(let s): return String(inline(s).characters)
            case .bullets(let items), .numbered(let items): return items.map { String(inline($0).characters) }.joined(separator: "\n")
            case .chart: return nil
            }
        }.joined(separator: "\n\n")
    }

    /// Amounts such as €3,240, 3 240.00 EUR, $12.99 or 40 EUR.
    static var money: Regex<Substring> { #/(?:[€$£]\s?\d[\d,. ]*\d|[€$£]\s?\d|\d[\d,. ]*\d\s?(?:EUR|USD|GBP|HUF|CHF|€)|\d\s?(?:EUR|USD|GBP|HUF|CHF|€))/# }

    static func moneyRanges(in attr: AttributedString) -> [Range<AttributedString.Index>] {
        let plain = String(attr.characters)
        return plain.matches(of: money).compactMap { m in
            let start = plain.distance(from: plain.startIndex, to: m.range.lowerBound)
            let length = plain.distance(from: m.range.lowerBound, to: m.range.upperBound)
            let lower = attr.characters.index(attr.startIndex, offsetBy: start)
            let upper = attr.characters.index(lower, offsetBy: length)
            return lower..<upper
        }
    }

    private static func strip(_ line: String, prefix pattern: String) -> String? {
        guard let r = line.range(of: pattern, options: .regularExpression) else { return nil }
        return String(line[r.upperBound...]).trimmingCharacters(in: .whitespaces)
    }

    private static func isRule(_ line: String) -> Bool {
        line.range(of: #"^([-*_])(\s*\1){2,}$"#, options: .regularExpression) != nil
    }

    private static func isTableSeparator(_ line: String) -> Bool {
        line.range(of: #"^\|?[\s:\-|]+\|?$"#, options: .regularExpression) != nil && line.contains("-")
    }

    private static func chartSlug(_ line: String) -> String? {
        guard line.hasPrefix("[[chart:"), line.hasSuffix("]]") else { return nil }
        let slug = String(line.dropFirst(8).dropLast(2)).trimmingCharacters(in: .whitespaces)
        guard slug.range(of: #"^[a-z0-9][a-z0-9\-]{0,47}$"#, options: .regularExpression) != nil else { return nil }
        return slug
    }
}

// MARK: Answer parts

/// An answer split for display: an optional result line on top ("Save ~1,400 Ft/mo (16,800 Ft/yr)"),
/// the body, and an optional source footer ("Prices: geopriced.com, 5 Dec · Your charges: bank, read-only").
struct AnswerParts: Equatable, Sendable {
    var result: String?
    var body: String
    var source: String?

    static func split(_ text: String) -> AnswerParts {
        var lines = text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var result: String?
        var source: String?
        if let first = lines.firstIndex(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }) {
            if let (r, rest) = leadingResult(lines[first]) {
                // "Save about 394 Ft/mo (4,723 Ft/yr) is the most… — rest of the sentence": the figure leads.
                result = r
                lines[first] = rest
            } else if let r = resultLine(lines[first]) {
                result = r
                lines.remove(at: first)
            }
        }
        // The source line is the last text line; a chart marker may follow it.
        let isMarker = { (l: String) in l.trimmingCharacters(in: .whitespaces).hasPrefix("[[") }
        if let last = lines.lastIndex(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty && !isMarker($0) }),
           let s = sourceLine(lines[last]) {
            source = s
            lines.remove(at: last)
        }
        let body = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        return AnswerParts(result: result, body: body, source: source)
    }

    /// Strips markdown wrapped around a whole line: "## **Save …**", "_Prices: …_".
    private static func bare(_ line: String) -> String {
        var s = line.trimmingCharacters(in: .whitespaces)
        if let r = s.range(of: #"^(#{1,6}\s+|>\s?)"#, options: .regularExpression) { s = String(s[r.upperBound...]) }
        for mark in ["**", "__", "*", "_"] where s.hasPrefix(mark) && s.hasSuffix(mark) && s.count > mark.count * 2 {
            s = String(s.dropFirst(mark.count).dropLast(mark.count))
        }
        return s.trimmingCharacters(in: .whitespaces)
    }

    static func resultLine(_ line: String) -> String? {
        var s = bare(line)
        if s.lowercased().hasPrefix("result:") { s = String(s.dropFirst(7)).trimmingCharacters(in: .whitespaces) }
        let starts = ["save ", "save~", "you could save", "you'd save", "you would save", "you can save"]
        guard starts.contains(where: { s.lowercased().hasPrefix($0) }), s.count <= 120,
              s.range(of: #"\d"#, options: .regularExpression) != nil
        else { return nil }
        return s
    }

    /// A long first line that opens with the saving: its bold figure (or first clause) becomes the result,
    /// the rest stays in the body. "Save about **394 Ft/mo (4,723 Ft/yr)** is the most…" → ("Save about 394
    /// Ft/mo (4,723 Ft/yr)", "is the most…").
    static func leadingResult(_ line: String) -> (String, String)? {
        let s = line.trimmingCharacters(in: .whitespaces)
        guard ["save ", "you could save", "you'd save", "you can save"].contains(where: { s.lowercased().hasPrefix($0) }) else { return nil }
        if let close = s.range(of: "**", range: (s.range(of: "**")?.upperBound ?? s.endIndex)..<s.endIndex) {
            let head = s[..<close.upperBound].replacingOccurrences(of: "**", with: "")
            let rest = s[close.upperBound...].trimmingCharacters(in: .whitespaces)
            if head.range(of: #"\d"#, options: .regularExpression) != nil, head.count <= 80 {
                return (head.trimmingCharacters(in: .whitespaces), String(rest))
            }
        }
        if let cut = s.range(of: #"( — |\. )"#, options: .regularExpression) {
            let head = String(s[..<cut.lowerBound])
            let rest = s[cut.upperBound...].trimmingCharacters(in: .whitespaces)
            if let r = resultLine(head), !rest.isEmpty { return (r, String(rest)) }
        }
        return nil
    }

    static func sourceLine(_ line: String) -> String? {
        let s = bare(line)
        let lower = s.lowercased()
        guard ["prices:", "price:", "source:", "sources:"].contains(where: { lower.hasPrefix($0) }), s.count <= 240 else { return nil }
        return s
    }
}

// MARK: Chat suggestions and follow-ups

enum ChatCopy {
    /// Starter questions from the user's own payments: a price that went up first, then the smaller
    /// regular payments (subscriptions tend to be small; rent-sized ones are left out), then general
    /// ones. At most four.
    static func starters(recurring: [FirstLookFacts.Recurring], bills: [UpcomingBill] = []) -> [String] {
        var names = recurring.filter { ($0.previous ?? $0.amount) < $0.amount }.map(\.counterparty)
        let all = recurring.map { ($0.counterparty, abs($0.amount)) } + bills.map { ($0.counterparty, abs($0.amount)) }
        if let biggest = all.map(\.1).max() {
            names += all.filter { $0.1 < biggest * 0.2 }.sorted { $0.1 > $1.1 }.map(\.0)
        }
        var seen = Set<String>()
        let picks = names.filter { !$0.isEmpty && seen.insert($0.lowercased()).inserted }.prefix(2)
        var out = picks.map { "Can I pay less for \($0)?" }
        if !all.isEmpty { out.append("What do my subscriptions cost a year?") }
        out.append("Am I on track this month?")
        if out.count < 3 { out.insert("Which subscriptions could I drop?", at: 0) }
        return Array(out.prefix(4))
    }

    /// The subscription an answer is about: from "pay less for X" in the question, else the first known
    /// regular payment named in the answer. Nil when it isn't about one (no follow-up chips then).
    static func subject(question: String?, answer: String, known: [String]) -> String? {
        if let q = question, let r = q.range(of: #"(?i)pay less for\s+"#, options: .regularExpression) {
            let name = q[r.upperBound...].trimmingCharacters(in: CharacterSet(charactersIn: " ?.!\n"))
            if !name.isEmpty && name.count <= 40 { return name }
        }
        let lower = answer.lowercased()
        return known.first { $0.count >= 3 && lower.contains($0.lowercased()) }
    }

    /// What a follow-up chip sends: a request, so Otis sets the automation up himself.
    static func remindPrompt(_ name: String) -> String {
        "Remind me a few days before my \(name) payment renews, so I can decide in time."
    }

    static func watchPrompt(_ name: String) -> String {
        "Watch the \(name) price for me and tell me if it changes."
    }

    static func keepUpdatedPrompt(_ title: String?) -> String {
        let t = title.map { "the \"\($0)\" chart" } ?? "that chart"
        return "Keep \(t) updated: rerun it every week and tell me if something changes."
    }

    /// Under a message Otis is working on: the elapsed time, and after 8 s what to expect.
    static func wait(elapsed: TimeInterval) -> (time: String, note: String?) {
        let s = max(0, Int(elapsed))
        return ("\(s) s", s >= 8 ? "Usually 10–30 s. You can close this, I'll notify you." : nil)
    }
}
