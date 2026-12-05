import Foundation

/// A native Swift Charts model decoded from either Myner Chart v1 (`https://myner.app/schema/chart/v1.json`)
/// or Vega-Lite v5 (`https://vega.github.io/schema/vega-lite/v5.json`), plus helper builders for receipts.
/// Pure and Sendable so every branch is unit-tested without UI or WebKit.
struct OtisChartSpec: Equatable, Sendable {
    enum Kind: String, Equatable, Sendable {
        case bar
        case line
        case comparison
        case forecast
    }

    struct Point: Identifiable, Equatable, Sendable {
        let id: String
        let label: String
        let date: Date?
        let value: Double
        let low: Double?
        let high: Double?
        let series: String?
        let highlight: Bool
        let annotation: String?

        init(
            id: String,
            label: String,
            date: Date? = nil,
            value: Double,
            low: Double? = nil,
            high: Double? = nil,
            series: String? = nil,
            highlight: Bool = false,
            annotation: String? = nil
        ) {
            self.id = id
            self.label = label
            self.date = date
            self.value = value
            self.low = low
            self.high = high
            self.series = series
            self.highlight = highlight
            self.annotation = annotation
        }
    }

    let kind: Kind
    let title: String?
    let subtitle: String?
    let currency: String?
    let referenceValue: Double?
    let referenceLabel: String?
    let points: [Point]

    func format(_ value: Double, cents: Bool? = nil) -> String {
        if let currency, !currency.isEmpty {
            return Money.format(value, currency: currency, cents: cents)
        }
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.numberStyle = .decimal
        f.maximumFractionDigits = abs(value.rounded() - value) < 0.005 ? 0 : 2
        return f.string(from: NSNumber(value: value)) ?? String(value)
    }

    /// True when horizontal bars fit better on a phone (non-temporal text labels, <= 8 items).
    var prefersHorizontalBars: Bool {
        guard kind == .bar || kind == .comparison else { return false }
        if kind == .comparison { return true }
        let allDated = points.allSatisfy { $0.date != nil }
        return !allDated && points.count <= 8
    }

    /// A quiet one-line summary for VoiceOver and full-screen cards.
    var summaryLine: String? {
        guard !points.isEmpty else { return nil }
        switch kind {
        case .comparison:
            if let highlighted = points.first(where: \.highlight),
               let cheapest = points.map(\.value).min(),
               highlighted.value > cheapest {
                let diff = highlighted.value - cheapest
                return "Up to \(format(diff, cents: false)) lower than \(highlighted.label.lowercased())"
            }
            return "\(points.count) options compared"
        case .bar:
            let total = points.reduce(0) { $0 + $1.value }
            return "\(points.count) items · \(format(total)) total"
        case .line, .forecast:
            if let first = points.first, let last = points.last {
                return "\(first.label): \(format(first.value)) → \(last.label): \(format(last.value))"
            }
            return nil
        }
    }
}

enum ChartDecoder {
    enum DecodeError: LocalizedError, Equatable {
        case invalidJSON
        case unsupportedSpec(String)
        case emptyData

        var errorDescription: String? {
            switch self {
            case .invalidJSON: "This chart isn't valid JSON."
            case .unsupportedSpec(let detail): "I couldn't understand this chart (\(detail))."
            case .emptyData: "This chart doesn't have any numbers yet."
            }
        }
    }

    /// Parses "YYYY-MM-DD" at noon UTC (avoiding midnight timezone shifts) or full ISO-8601 timestamps.
    static func parseDay(_ s: String) -> Date? {
        let trimmed = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.count == 10, trimmed.range(of: #"^\d{4}-\d{2}-\d{2}$"#, options: .regularExpression) != nil {
            let f = DateFormatter()
            f.locale = Locale(identifier: "en_US_POSIX")
            f.timeZone = TimeZone(secondsFromGMT: 0)
            f.dateFormat = "yyyy-MM-dd"
            if let d = f.date(from: trimmed) { return d.addingTimeInterval(12 * 3600) }
        }
        return ISO8601.parse(trimmed)
    }

    static func shortDayLabel(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(secondsFromGMT: 0)
        f.dateFormat = "d MMM"
        return f.string(from: date)
    }

    static func decode(_ data: Data) throws -> OtisChartSpec {
        guard let root = try? JSONDecoder().decode([String: JSONValue].self, from: data) else {
            throw DecodeError.invalidJSON
        }
        let schema = root.string("$schema")
        if schema.contains("myner.app/schema/chart/v1") || root["template"] != nil {
            return try decodeChartV1(root)
        }
        if schema.contains("vega-lite") || root["mark"] != nil || root["layer"] != nil {
            return try decodeVegaLite(root)
        }
        throw DecodeError.unsupportedSpec("missing template or mark")
    }

    // MARK: Myner Chart v1

    private static func decodeChartV1(_ root: [String: JSONValue]) throws -> OtisChartSpec {
        let rawKind = root.string("template")
        guard let kind = OtisChartSpec.Kind(rawValue: rawKind) else {
            throw DecodeError.unsupportedSpec("unknown template '\(rawKind)'")
        }
        guard case .array(let items)? = root["points"], !items.isEmpty else {
            throw DecodeError.emptyData
        }
        var points: [OtisChartSpec.Point] = []
        for (idx, item) in items.enumerated() {
            guard case .object(let obj) = item, let val = double(obj["value"]) else { continue }
            let rawLabel = obj.string("label")
            let dateVal = nonEmpty(obj.string("date")).flatMap(parseDay) ?? parseDay(rawLabel)
            let displayLabel = nonEmpty(rawLabel) ?? dateVal.map(shortDayLabel) ?? "#\(idx + 1)"
            let highlight: Bool = {
                if case .bool(let b)? = obj["highlight"] { return b }
                return false
            }()
            points.append(
                OtisChartSpec.Point(
                    id: "\(idx)-\(displayLabel)",
                    label: displayLabel,
                    date: dateVal,
                    value: val,
                    low: double(obj["low"]),
                    high: double(obj["high"]),
                    series: nonEmpty(obj.string("series")),
                    highlight: highlight,
                    annotation: nonEmpty(obj.string("annotation"))
                )
            )
        }
        guard !points.isEmpty else { throw DecodeError.emptyData }
        return OtisChartSpec(
            kind: kind,
            title: nonEmpty(root.string("title")),
            subtitle: nonEmpty(root.string("subtitle")),
            currency: nonEmpty(root.string("currency"))?.uppercased(),
            referenceValue: double(root["reference_value"]),
            referenceLabel: nonEmpty(root.string("reference_label")),
            points: points
        )
    }

    // MARK: Vega-Lite v5 Adapter

    private static func decodeVegaLite(_ root: [String: JSONValue]) throws -> OtisChartSpec {
        let rows = extractVegaRows(root)
        guard !rows.isEmpty else { throw DecodeError.emptyData }

        let (markType, encoding) = extractMarkAndEncoding(root)
        let xChan = object(encoding["x"])
        let yChan = object(encoding["y"])
        let thetaChan = object(encoding["theta"])
        let colorChan = object(encoding["color"])
        let y2Chan = object(encoding["y2"])

        // Pick quantitative vs category/temporal fields.
        let (valField, labelField, temporal, axisHints) = resolveFields(
            rows: rows, x: xChan, y: yChan, theta: thetaChan, color: colorChan
        )
        guard let valField else { throw DecodeError.unsupportedSpec("no quantitative field") }

        let seriesField = nonEmpty(colorChan?["field"]?.text ?? "")
        let y2Field = nonEmpty(y2Chan?["field"]?.text ?? "")

        let kind: OtisChartSpec.Kind = {
            switch markType {
            case "line", "area", "point", "trail":
                return y2Field != nil ? .forecast : .line
            default:
                return .bar
            }
        }()

        var points: [OtisChartSpec.Point] = []
        for (idx, row) in rows.enumerated() {
            guard let val = double(row[valField]) else { continue }
            let rawLabel = labelField.map { row.string($0) } ?? ""
            let dateVal = (temporal || labelField != nil) ? parseDay(rawLabel) : nil
            let cleanLabel: String = {
                if let d = dateVal, temporal || rawLabel.count >= 10 { return shortDayLabel(d) }
                return nonEmpty(rawLabel) ?? "#\(idx + 1)"
            }()
            let y2Val = y2Field.flatMap { double(row[$0]) }
            let seriesVal = (seriesField != nil && seriesField != labelField) ? nonEmpty(row.string(seriesField!)) : nil
            points.append(
                OtisChartSpec.Point(
                    id: "\(idx)-\(cleanLabel)-\(seriesVal ?? "")",
                    label: cleanLabel,
                    date: dateVal,
                    value: val,
                    low: y2Val.map { min(val, $0) },
                    high: y2Val.map { max(val, $0) },
                    series: seriesVal
                )
            )
        }
        guard !points.isEmpty else { throw DecodeError.emptyData }

        let titleText: String? = {
            if case .object(let tObj)? = root["title"] { return nonEmpty(tObj.string("text")) }
            return nonEmpty(root.string("title"))
        }()
        let subtitleText: String? = {
            if case .object(let tObj)? = root["title"] { return nonEmpty(tObj.string("subtitle")) }
            return nonEmpty(root.string("description"))
        }()

        return OtisChartSpec(
            kind: kind,
            title: titleText,
            subtitle: subtitleText,
            currency: inferCurrency(hints: [titleText, subtitleText] + axisHints, rows: rows),
            referenceValue: extractRuleValue(root),
            referenceLabel: nil,
            points: points
        )
    }

    /// Builds a chronological charge-history chart when a proposal's receipts show >= 2 payments to the same payee.
    static func receiptHistory(_ transactions: [Transaction]) -> OtisChartSpec? {
        guard transactions.count >= 2 else { return nil }
        var grouped: [String: [Transaction]] = [:]
        for t in transactions {
            let key = (t.counterparty ?? t.description ?? "Payment").trimmingCharacters(in: .whitespaces)
            grouped[key.isEmpty ? "Payment" : key, default: []].append(t)
        }
        guard let (payee, group) = grouped.max(by: { $0.value.count < $1.value.count }), group.count >= 2 else {
            return nil
        }
        // A card about several payees gets no chart for one of them picked at random; one payee gets a
        // chart only when its price moved or there are enough payments to show a steady line.
        let steadyPrice = Set(group.map { (abs($0.amount) * 100).rounded() }).count == 1
        if grouped.count > 1 && steadyPrice { return nil }
        if steadyPrice && group.count < 3 { return nil }
        let sorted = group.sorted { $0.bookingDate < $1.bookingDate }.suffix(8)
        let currency = sorted.first?.currency.uppercased() ?? "EUR"
        let amounts = sorted.map { abs($0.amount) }
        guard let latest = amounts.last else { return nil }
        let prior = Array(amounts.dropLast())
        let prev = prior.last ?? latest
        let diff = latest - prev
        let changed = abs(diff) >= 0.01

        let pts: [OtisChartSpec.Point] = sorted.enumerated().map { idx, txn in
            let isLast = idx == sorted.count - 1
            let mag = abs(txn.amount)
            let d = parseDay(txn.bookingDate)
            let label = d.map(shortDayLabel) ?? txn.bookingDate
            var note: String?
            if isLast && changed {
                let sign = diff > 0 ? "+" : "-"
                note = "\(sign)\(Money.format(abs(diff), currency: currency))"
            }
            return OtisChartSpec.Point(
                id: txn.id,
                label: label,
                date: d,
                value: mag,
                highlight: isLast && changed,
                annotation: note
            )
        }

        let sortedPrior = prior.sorted()
        let usual = sortedPrior.isEmpty ? nil : sortedPrior[sortedPrior.count / 2]
        let subtitle: String = {
            if changed {
                let dir = diff > 0 ? "up" : "down"
                return "Latest charge \(dir) \(Money.format(abs(diff), currency: currency)) from \(Money.format(prev, currency: currency))"
            }
            return "\(pts.count) payments at \(Money.format(latest, currency: currency))"
        }()

        return OtisChartSpec(
            kind: .bar,
            title: "\(payee) charges",
            subtitle: subtitle,
            currency: currency,
            referenceValue: changed ? usual : nil,
            referenceLabel: changed ? "Usual" : nil,
            points: pts
        )
    }

    // MARK: Vega-Lite Helpers

    private static func extractVegaRows(_ root: [String: JSONValue]) -> [[String: JSONValue]] {
        if let rows = rowsFromData(root["data"]) { return rows }
        if case .array(let layers)? = root["layer"] {
            for layer in layers {
                if case .object(let lObj) = layer, let rows = rowsFromData(lObj["data"]), !rows.isEmpty {
                    return rows
                }
            }
        }
        return []
    }

    private static func rowsFromData(_ dataVal: JSONValue?) -> [[String: JSONValue]]? {
        guard case .object(let dObj)? = dataVal, case .array(let vals)? = dObj["values"] else { return nil }
        let objs = vals.compactMap { item -> [String: JSONValue]? in
            if case .object(let o) = item { return o }
            return nil
        }
        return objs.isEmpty ? nil : objs
    }

    private static func extractMarkAndEncoding(_ root: [String: JSONValue]) -> (String, [String: JSONValue]) {
        let baseEnc = object(root["encoding"]) ?? [:]
        if let m = markName(root["mark"]), m != "rule" {
            return (m, baseEnc)
        }
        if case .array(let layers)? = root["layer"] {
            for layer in layers {
                guard case .object(let lObj) = layer else { continue }
                let m = markName(lObj["mark"]) ?? "bar"
                if m == "rule" { continue }
                var merged = baseEnc
                if let lEnc = object(lObj["encoding"]) {
                    for (k, v) in lEnc { merged[k] = v }
                }
                return (m, merged)
            }
        }
        return (markName(root["mark"]) ?? "bar", baseEnc)
    }

    private static func extractRuleValue(_ root: [String: JSONValue]) -> Double? {
        guard case .array(let layers)? = root["layer"] else { return nil }
        for layer in layers {
            guard case .object(let lObj) = layer, markName(lObj["mark"]) == "rule",
                  let enc = object(lObj["encoding"]) else { continue }
            for key in ["y", "x"] {
                if let chan = object(enc[key]), let datum = double(chan["datum"]) {
                    return datum
                }
            }
        }
        return nil
    }

    private static func resolveFields(
        rows: [[String: JSONValue]],
        x: [String: JSONValue]?,
        y: [String: JSONValue]?,
        theta: [String: JSONValue]?,
        color: [String: JSONValue]?
    ) -> (valField: String?, labelField: String?, temporal: Bool, axisHints: [String?]) {
        let sample = rows[0]
        func isQuant(_ chan: [String: JSONValue]?) -> Bool {
            guard let chan else { return false }
            let t = chan.string("type").lowercased()
            if t == "quantitative" { return true }
            if t == "nominal" || t == "ordinal" || t == "temporal" { return false }
            let f = chan.string("field")
            return !f.isEmpty && double(sample[f]) != nil
        }

        let hints = [x?["title"]?.text, y?["title"]?.text, x?["field"]?.text, y?["field"]?.text, theta?["field"]?.text]

        if let theta, let tf = nonEmpty(theta.string("field")) {
            let lf = nonEmpty(color?.string("field") ?? "") ?? nonEmpty(x?.string("field") ?? "")
            return (tf, lf, false, hints)
        }
        if isQuant(y) && !isQuant(x) {
            let vf = nonEmpty(y?.string("field") ?? "")
            let lf = nonEmpty(x?.string("field") ?? "") ?? nonEmpty(color?.string("field") ?? "")
            let temp = (x?.string("type").lowercased() == "temporal")
            return (vf, lf, temp, hints)
        }
        if isQuant(x) && !isQuant(y) {
            let vf = nonEmpty(x?.string("field") ?? "")
            let lf = nonEmpty(y?.string("field") ?? "") ?? nonEmpty(color?.string("field") ?? "")
            let temp = (y?.string("type").lowercased() == "temporal")
            return (vf, lf, temp, hints)
        }
        // Fallback when both look numeric or untyped: y is value, x is label.
        if let yf = nonEmpty(y?.string("field") ?? "") {
            return (yf, nonEmpty(x?.string("field") ?? ""), x?.string("type").lowercased() == "temporal", hints)
        }
        // Last resort: inspect first row keys.
        let numKey = sample.first { double($0.value) != nil }?.key
        let strKey = sample.first { $0.key != numKey }?.key
        return (numKey, strKey, false, hints)
    }

    private static func inferCurrency(hints: [String?], rows: [[String: JSONValue]]) -> String? {
        if let rowCur = nonEmpty(rows.first?.string("currency") ?? "") { return rowCur.uppercased() }
        let joined = hints.compactMap { $0 }.joined(separator: " ")
        if joined.contains("€") || joined.range(of: #"\bEUR\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return "EUR"
        }
        if joined.range(of: #"\b(HUF|Ft)\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return "HUF"
        }
        if joined.contains("$") || joined.range(of: #"\bUSD\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return "USD"
        }
        if joined.contains("£") || joined.range(of: #"\bGBP\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
            return "GBP"
        }
        return nil
    }

    private static func markName(_ val: JSONValue?) -> String? {
        guard let val else { return nil }
        switch val {
        case .string(let s): return s.lowercased()
        case .object(let o): return nonEmpty(o.string("type"))?.lowercased()
        default: return nil
        }
    }

    private static func object(_ val: JSONValue?) -> [String: JSONValue]? {
        if case .object(let o)? = val { return o }
        return nil
    }

    private static func double(_ val: JSONValue?) -> Double? {
        guard let val else { return nil }
        switch val {
        case .number(let d): return d
        case .string(let s): return Double(s.trimmingCharacters(in: .whitespaces))
        default: return nil
        }
    }

    private static func nonEmpty(_ s: String) -> String? {
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }
}
