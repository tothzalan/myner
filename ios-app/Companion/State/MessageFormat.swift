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
