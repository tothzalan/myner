import Charts
import SwiftUI

/// Compact 48pt sparkline embedded in Home's `GlanceCard`: solid past balance + dashed payday runway.
struct RunwaySparkline: View {
    let runway: RunwaySeries

    private struct Sample: Identifiable {
        let id: String
        let index: Int
        let balance: Double
        let projected: Bool
    }

    private var samples: [Sample] {
        var out: [Sample] = []
        let hist = runway.history.suffix(10)
        for (i, pt) in hist.enumerated() {
            out.append(Sample(id: "h-\(i)", index: i, balance: pt.balance, projected: false))
        }
        let startIdx = max(0, out.count - 1)
        for (j, pt) in runway.projection.enumerated() {
            out.append(Sample(id: "p-\(j)", index: startIdx + j, balance: pt.balance, projected: true))
        }
        return out
    }

    var body: some View {
        let pts = samples
        if pts.count >= 2 {
            let minVal = (pts.map(\.balance).min() ?? 0)
            let maxVal = (pts.map(\.balance).max() ?? 100)
            let pad = max((maxVal - minVal) * 0.18, 20)
            let todayIdx = max(0, min(runway.history.suffix(10).count - 1, pts.count - 1))

            Chart {
                ForEach(pts.filter { !$0.projected }) { s in
                    AreaMark(
                        x: .value("Day", s.index),
                        yStart: .value("Floor", minVal - pad),
                        yEnd: .value("Balance", s.balance)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [Theme.primary.opacity(0.18), Theme.primary.opacity(0.0)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    LineMark(
                        x: .value("Day", s.index),
                        y: .value("Balance", s.balance),
                        series: .value("Kind", "History")
                    )
                    .interpolationMethod(.catmullRom)
                    .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round))
                    .foregroundStyle(Theme.primary)
                }
                ForEach(pts.filter(\.projected)) { s in
                    LineMark(
                        x: .value("Day", s.index),
                        y: .value("Balance", s.balance),
                        series: .value("Kind", "Projected")
                    )
                    .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, dash: [4, 3]))
                    .foregroundStyle(Theme.primary.opacity(0.75))
                }
                PointMark(
                    x: .value("Today", todayIdx),
                    y: .value("Balance", runway.currentBalance)
                )
                .symbolSize(36)
                .foregroundStyle(Theme.primary)
            }
            .chartYScale(domain: (minVal - pad)...(maxVal + pad))
            .chartXAxis(.hidden)
            .chartYAxis(.hidden)
            .chartLegend(.hidden)
            .frame(height: 46)
            .accessibilityHidden(true)
        }
    }
}

/// "Your Money": opened by tapping `GlanceCard` on Home. Keeps the 3-tab navigation intact while giving
/// interactive Swift Charts for Runway, Spending Pace vs. Usual, Fixed vs. Everyday Breakdown, and Otis's saved charts.
struct MoneyOverviewView: View {
    @Environment(AppStore.self) private var store
    @State private var period: InsightPeriod = .cycle
    @State private var loaded: [InsightPeriod: MoneyInsights] = [:]
    @State private var state = LoadState<MoneyInsights>.idle
    @State private var dashboards: [DashboardInfo] = []

    private var current: MoneyInsights? {
        if let cached = loaded[period] { return cached }
        if period == .cycle, let homeInsights = store.insights.value { return homeInsights }
        return state.value
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Picker("Period", selection: $period) {
                    ForEach(InsightPeriod.allCases) { p in
                        Text(p.label).tag(p)
                    }
                }
                .pickerStyle(.segmented)

                if let data = current {
                    if data.paused {
                        Card(fill: Theme.peach) {
                            HStack(spacing: 12) {
                                OtisView(mood: .sleeping, size: 56)
                                Text("I'm paused right now. Wake me in You whenever you want fresh numbers.")
                                    .font(Theme.otis(16))
                                    .foregroundStyle(Theme.ink)
                            }
                        }
                    } else if !data.hasData {
                        Card(fill: Theme.peach) {
                            HStack(spacing: 12) {
                                OtisView(mood: .calm, size: 56)
                                Text("Connect a bank account on You and I'll chart your runway, pace and bills here.")
                                    .font(Theme.otis(16))
                                    .foregroundStyle(Theme.ink)
                            }
                        }
                    } else {
                        RunwayCard(runway: data.runway)
                        PaceCard(pace: data.pace, currency: data.currency)
                        CategoryBreakdownCard(breakdown: data.breakdown, currency: data.currency)
                    }
                } else if let error = state.error {
                    Card {
                        RetryNote(text: "I couldn't load your charts.", detail: error) { await reload(force: true) }
                    }
                } else {
                    HStack { Spacer(); ProgressView(); Spacer() }.padding(.vertical, 40)
                }

                if !dashboards.isEmpty {
                    SavedDashboardsSection(dashboards: dashboards)
                }
            }
            .padding(16)
            .padding(.bottom, 24)
        }
        .animation(.snappy, value: period)
        .groundBackground()
        .navigationTitle("Your money")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: period) { await reload(force: false) }
        .task { await loadDashboards() }
        .refreshable {
            await reload(force: true)
            await loadDashboards()
        }
    }

    private func reload(force: Bool) async {
        if !force, loaded[period] != nil { return }
        if !force, period == .cycle, let existing = store.insights.value {
            loaded[.cycle] = existing
            return
        }
        state.send(.start)
        do {
            let fresh = try await store.api.insights(period: period)
            loaded[period] = fresh
            state.send(.succeeded(fresh))
        } catch {
            state.send(.failed(error.localizedDescription))
        }
    }

    private func loadDashboards() async {
        if let list = try? await store.api.dashboards() {
            dashboards = list.filter(\.listedInMoney)
        }
    }
}

// MARK: 1. Balance & Safe-to-Spend Runway

private struct RunwayCard: View {
    let runway: RunwaySeries
    @State private var selectedStep: Int?

    private struct TimelineItem: Identifiable {
        let id: String
        let step: Int
        let date: String
        let label: String
        let balance: Double
        let projected: Bool
        let low: Double?
        let high: Double?
        let event: String?
    }

    private var timeline: [TimelineItem] {
        var items: [TimelineItem] = []
        for (i, h) in runway.history.enumerated() {
            let lbl = ChartDecoder.parseDay(h.date).map(ChartDecoder.shortDayLabel) ?? h.date
            items.append(
                TimelineItem(
                    id: "h-\(h.date)", step: i, date: h.date, label: lbl,
                    balance: h.balance, projected: false, low: nil, high: nil, event: nil
                )
            )
        }
        let todayIndex = max(0, items.count - 1)
        for (j, p) in runway.projection.enumerated() {
            let lbl = ChartDecoder.parseDay(p.date).map(ChartDecoder.shortDayLabel) ?? p.date
            items.append(
                TimelineItem(
                    id: "p-\(p.date)", step: todayIndex + j, date: p.date, label: lbl,
                    balance: p.balance, projected: true, low: p.low, high: p.high, event: p.event
                )
            )
        }
        return items
    }

    private var todayStep: Int { max(0, runway.history.count - 1) }

    private var activeItem: TimelineItem? {
        guard let step = selectedStep else { return nil }
        return timeline.last { $0.step == step }
    }

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Balance until payday")
                        .font(Theme.otis(19))
                        .foregroundStyle(Theme.ink)
                    Spacer()
                    if let days = GlanceCopy.daysToPayday(runway.daysToPayday) {
                        Pill(text: days, tone: .good)
                    }
                }
                if let item = activeItem {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(Money.format(item.balance, currency: runway.currency))
                            .font(.title3.monospacedDigit().weight(.bold))
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                        Text(item.projected ? "\(item.label) · projected" : "\(item.label) · booked")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Theme.mute)
                        if let ev = item.event, ev != "Today" {
                            Pill(text: ev, tone: .attention)
                        }
                    }
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(Money.format(runway.currentBalance, currency: runway.currency))
                            .font(.title3.monospacedDigit().weight(.bold))
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                        Text("in your account today")
                            .font(.caption)
                            .foregroundStyle(Theme.mute)
                    }
                }
            }

            let pts = timeline
            let maxStep = pts.map(\.step).max() ?? 1
            let allVals = pts.map(\.balance) + pts.compactMap(\.low) + pts.compactMap(\.high)
            let minY = (allVals.min() ?? 0)
            let maxY = (allVals.max() ?? 100)
            let pad = max((maxY - minY) * 0.14, 40)

            Chart {
                ForEach(pts.filter { !$0.projected }) { pt in
                    AreaMark(
                        x: .value("Day", pt.step),
                        yStart: .value("Floor", minY - pad),
                        yEnd: .value("Balance", pt.balance)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [Theme.primary.opacity(0.18), Theme.primary.opacity(0.01)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    LineMark(
                        x: .value("Day", pt.step),
                        y: .value("Balance", pt.balance),
                        series: .value("Segment", "Booked")
                    )
                    .interpolationMethod(.catmullRom)
                    .lineStyle(StrokeStyle(lineWidth: 2.6, lineCap: .round))
                    .foregroundStyle(Theme.primary)
                }

                ForEach(pts.filter(\.projected)) { pt in
                    if let low = pt.low, let high = pt.high {
                        AreaMark(
                            x: .value("Day", pt.step),
                            yStart: .value("Low", low),
                            yEnd: .value("High", high)
                        )
                        .foregroundStyle(Theme.primary.opacity(0.11))
                    }
                    LineMark(
                        x: .value("Day", pt.step),
                        y: .value("Balance", pt.balance),
                        series: .value("Segment", "Projected")
                    )
                    .lineStyle(StrokeStyle(lineWidth: 2.2, lineCap: .round, dash: [5, 4]))
                    .foregroundStyle(Theme.primary)

                    if let ev = pt.event, ev != "Today", ev != "Payday" {
                        PointMark(
                            x: .value("Day", pt.step),
                            y: .value("Balance", pt.balance)
                        )
                        .symbolSize(46)
                        .foregroundStyle(Theme.amber)
                    }
                }

                RuleMark(x: .value("Today", todayStep))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    .foregroundStyle(Theme.mute.opacity(0.45))

                if let sel = selectedStep {
                    RuleMark(x: .value("Selected", sel))
                        .lineStyle(StrokeStyle(lineWidth: 1.5))
                        .foregroundStyle(Theme.amber)
                }
            }
            .chartYScale(domain: (minY - pad)...(maxY + pad))
            .chartXSelection(value: $selectedStep)
            .chartXAxis {
                let marks = [0, todayStep, maxStep].uniqued()
                AxisMarks(values: marks) { val in
                    if let s = val.as(Int.self), let item = pts.last(where: { $0.step == s }) {
                        AxisValueLabel {
                            Text(s == todayStep ? "Today" : item.label)
                                .font(.caption2.weight(s == todayStep ? .semibold : .regular))
                                .foregroundStyle(s == todayStep ? Theme.ink : Theme.mute)
                        }
                    }
                }
            }
            .chartYAxis {
                AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { val in
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                        .foregroundStyle(Theme.ink.opacity(0.10))
                    if let d = val.as(Double.self) {
                        AxisValueLabel {
                            Text(Money.format(d, currency: runway.currency, cents: false))
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(Theme.mute)
                                .privacySensitive()
                        }
                    }
                }
            }
            .chartLegend(.hidden)
            .frame(height: 195)

            if !runway.upcomingBills.isEmpty {
                Divider()
                VStack(alignment: .leading, spacing: 6) {
                    Text("Expected before payday")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Theme.mute)
                    ForEach(runway.upcomingBills.prefix(3)) { bill in
                        HStack {
                            Circle().fill(Theme.amber).frame(width: 6, height: 6)
                            Text(bill.counterparty).font(.caption).foregroundStyle(Theme.ink)
                            Text("· \(ChartDecoder.parseDay(bill.date).map(ChartDecoder.shortDayLabel) ?? bill.date)")
                                .font(.caption)
                                .foregroundStyle(Theme.mute)
                            Spacer()
                            Text("-\(Money.format(bill.amount, currency: runway.currency))")
                                .font(.caption.monospacedDigit().weight(.semibold))
                                .foregroundStyle(Theme.ink)
                                .privacySensitive()
                        }
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
    }
}

// MARK: 2. Spending Pace vs. Usual

private struct PaceCard: View {
    let pace: PaceSeries
    let currency: String
    @State private var selectedDay: Int?

    private var activePoint: PacePoint? {
        guard let day = selectedDay else { return nil }
        return pace.points.first { $0.day == day }
    }

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("Everyday pace")
                        .font(Theme.otis(19))
                        .foregroundStyle(Theme.ink)
                    Spacer()
                    Text(pace.periodLabel)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Theme.mute)
                }

                if let pt = activePoint {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        if let act = pt.actual {
                            Text(Money.format(act, currency: currency, cents: false))
                                .font(.title3.monospacedDigit().weight(.bold))
                                .foregroundStyle(Theme.ink)
                                .privacySensitive()
                        }
                        Text("\(pt.label) · usual \(Money.format(pt.usual, currency: currency, cents: false))")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(Theme.mute)
                            .privacySensitive()
                    }
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(Money.format(pace.spentSoFar, currency: currency, cents: false))
                            .font(.title3.monospacedDigit().weight(.bold))
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                        Text("everyday spending (excl. rent & bills)")
                            .font(.caption)
                            .foregroundStyle(Theme.mute)
                    }
                    if let badge = deltaBadge {
                        Pill(text: badge.text, tone: badge.tone)
                            .privacySensitive()
                    }
                }
            }

            if pace.bucketKind == .weekly {
                weeklyPaceChart
            } else {
                cumulativePaceChart
            }
        }
        .accessibilityElement(children: .contain)
    }

    private var deltaBadge: (text: String, tone: Pill.Tone)? {
        guard let delta = pace.delta else { return nil }
        if delta <= -5 {
            return ("\(Money.format(abs(delta), currency: currency, cents: false)) under usual pace", .good)
        }
        if delta >= 5 {
            return ("\(Money.format(delta, currency: currency, cents: false)) above usual pace", .attention)
        }
        return ("Right on your usual pace", .quiet)
    }

    private var cumulativePaceChart: some View {
        Chart {
            ForEach(pace.points) { pt in
                LineMark(
                    x: .value("Day", pt.day),
                    y: .value("Usual", pt.usual),
                    series: .value("Curve", "Usual")
                )
                .interpolationMethod(.catmullRom)
                .lineStyle(StrokeStyle(lineWidth: 1.8, dash: [4, 4]))
                .foregroundStyle(Theme.mute.opacity(0.55))

                if let actual = pt.actual {
                    AreaMark(
                        x: .value("Day", pt.day),
                        y: .value("Spent", actual)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [Theme.primary.opacity(0.16), Theme.primary.opacity(0.01)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    LineMark(
                        x: .value("Day", pt.day),
                        y: .value("Spent", actual),
                        series: .value("Curve", "Actual")
                    )
                    .interpolationMethod(.catmullRom)
                    .lineStyle(StrokeStyle(lineWidth: 2.8, lineCap: .round))
                    .foregroundStyle(Theme.primary)
                }
            }
            if let sel = selectedDay {
                RuleMark(x: .value("Day", sel))
                    .lineStyle(StrokeStyle(lineWidth: 1.2, dash: [3, 3]))
                    .foregroundStyle(Theme.amber)
            }
        }
        .chartXSelection(value: $selectedDay)
        .chartXAxis { paceXAxis }
        .chartYAxis { paceYAxis }
        .chartLegend(.hidden)
        .frame(height: 185)
    }

    private var weeklyPaceChart: some View {
        let median = pace.points.first?.usual ?? 0
        return Chart {
            ForEach(pace.points) { pt in
                BarMark(
                    x: .value("Week", pt.day),
                    y: .value("Spent", pt.actual ?? 0)
                )
                .cornerRadius(5)
                .foregroundStyle(
                    selectedDay == nil || selectedDay == pt.day
                        ? ((pt.actual ?? 0) > median * 1.15 ? Theme.amber : Theme.primary)
                        : Theme.primary.opacity(0.4)
                )
            }
            if median > 0 {
                RuleMark(y: .value("Median week", median))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 4]))
                    .foregroundStyle(Theme.mute.opacity(0.75))
            }
        }
        .chartXSelection(value: $selectedDay)
        .chartXAxis { paceXAxis }
        .chartYAxis { paceYAxis }
        .chartLegend(.hidden)
        .frame(height: 185)
    }

    @AxisContentBuilder private var paceXAxis: some AxisContent {
        let n = pace.points.count
        let stride = max(1, n / 4)
        let days = Array(Swift.stride(from: 1, through: max(1, n), by: stride)).filter { n < 8 || $0 <= n - stride / 2 }
        AxisMarks(values: days) { val in
            if let d = val.as(Int.self), let pt = pace.points.first(where: { $0.day == d }) {
                AxisValueLabel {
                    Text(pt.label)
                        .font(.caption2)
                        .foregroundStyle(Theme.mute)
                }
            }
        }
    }

    @AxisContentBuilder private var paceYAxis: some AxisContent {
        AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { val in
            AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                .foregroundStyle(Theme.ink.opacity(0.10))
            if let v = val.as(Double.self) {
                AxisValueLabel {
                    Text(Money.format(v, currency: currency, cents: false))
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(Theme.mute)
                        .privacySensitive()
                }
            }
        }
    }
}

// MARK: 3. Where Money Goes (Fixed vs. Everyday + Category Bars)

private struct CategoryBreakdownCard: View {
    let breakdown: CategoryBreakdown
    let currency: String
    @State private var expandedKey: String?

    private var fixedRatio: CGFloat {
        guard breakdown.totalSpent > 0 else { return 0.5 }
        return CGFloat(min(max(breakdown.fixedTotal / breakdown.totalSpent, 0), 1))
    }

    var body: some View {
        Card {
            HStack {
                Text("Where it goes")
                    .font(Theme.otis(19))
                    .foregroundStyle(Theme.ink)
                Spacer()
                Text(Money.format(breakdown.totalSpent, currency: currency, cents: false))
                    .font(.subheadline.monospacedDigit().weight(.bold))
                    .foregroundStyle(Theme.ink)
                    .privacySensitive()
            }

            // Proportional Fixed vs. Everyday capsule bar
            VStack(alignment: .leading, spacing: 8) {
                GeometryReader { geo in
                    let w = geo.size.width
                    HStack(spacing: 3) {
                        if breakdown.fixedTotal > 0 {
                            RoundedRectangle(cornerRadius: 6)
                                .fill(Theme.primary)
                                .frame(width: max(12, w * fixedRatio - 1.5))
                        }
                        if breakdown.everydayTotal > 0 {
                            RoundedRectangle(cornerRadius: 6)
                                .fill(Theme.primary.opacity(0.35))
                                .frame(maxWidth: .infinity)
                        }
                    }
                }
                .frame(height: 12)

                HStack {
                    HStack(spacing: 5) {
                        Circle().fill(Theme.primary).frame(width: 8, height: 8)
                        Text("Fixed & bills \(Money.format(breakdown.fixedTotal, currency: currency, cents: false))")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                    }
                    Spacer()
                    HStack(spacing: 5) {
                        Circle().fill(Theme.primary.opacity(0.35)).frame(width: 8, height: 8)
                        Text("Everyday \(Money.format(breakdown.everydayTotal, currency: currency, cents: false))")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                    }
                }
            }
            .padding(.bottom, 4)

            Divider()

            let maxCat = max(breakdown.categories.map(\.amount).max() ?? 1, 1)
            VStack(spacing: 12) {
                ForEach(breakdown.categories) { slice in
                    CategoryRow(
                        slice: slice,
                        maxAmount: maxCat,
                        currency: currency,
                        expanded: expandedKey == slice.key
                    ) {
                        withAnimation(.snappy) {
                            expandedKey = (expandedKey == slice.key) ? nil : slice.key
                        }
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
    }
}

private struct CategoryRow: View {
    let slice: CategorySlice
    let maxAmount: Double
    let currency: String
    let expanded: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button(action: toggle) {
                VStack(alignment: .leading, spacing: 5) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(slice.label)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(Theme.ink)
                        if slice.kind != .fixed, let delta = slice.delta, abs(delta) >= 5 {
                            let sign = delta > 0 ? "+" : "\u{2212}"
                            Text("\(sign)\(Money.format(abs(delta), currency: currency, cents: false)) vs usual")
                                .font(.caption2.monospacedDigit().weight(.semibold))
                                .foregroundStyle(delta > 0 ? Theme.amberText : Theme.primary)
                                .privacySensitive()
                        }
                        Spacer()
                        Text(Money.format(slice.amount, currency: currency, cents: false))
                            .font(.subheadline.monospacedDigit().weight(.bold))
                            .foregroundStyle(Theme.ink)
                            .privacySensitive()
                        Image(systemName: expanded ? "chevron.up" : "chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(Theme.mute)
                    }

                    GeometryReader { geo in
                        let ratio = CGFloat(min(max(slice.amount / maxAmount, 0.04), 1))
                        ZStack(alignment: .leading) {
                            Capsule().fill(Theme.ground)
                            Capsule()
                                .fill(slice.kind == .fixed ? Theme.primary : Theme.primary.opacity(0.35))
                                .frame(width: geo.size.width * ratio)
                        }
                    }
                    .frame(height: 8)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if expanded && !slice.topMerchants.isEmpty {
                VStack(spacing: 4) {
                    ForEach(slice.topMerchants) { m in
                        HStack {
                            Text(m.name)
                                .font(.caption)
                                .foregroundStyle(Theme.mute)
                            if m.count > 1 {
                                Text("×\(m.count)")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(Theme.mute)
                            }
                            Spacer()
                            Text(Money.format(m.amount, currency: currency))
                                .font(.caption.monospacedDigit().weight(.medium))
                                .foregroundStyle(Theme.ink)
                                .privacySensitive()
                        }
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.tile, style: .continuous).fill(Theme.ground))
            }
        }
    }
}

// MARK: 4. Saved Dashboards Otis Made

private struct SavedDashboardsSection: View {
    let dashboards: [DashboardInfo]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionLabel(text: "Charts I made")
            ForEach(dashboards) { d in
                Card {
                    HStack {
                        Text(d.title)
                            .font(Theme.otis(17))
                            .foregroundStyle(Theme.ink)
                        Spacer()
                        NavigationLink {
                            DashboardView(name: d.name, title: d.title)
                        } label: {
                            HStack(spacing: 4) {
                                Text("Full screen")
                                Image(systemName: "arrow.up.left.and.arrow.down.right")
                            }
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Theme.primary)
                        }
                    }
                    DashboardChart(name: d.name, compact: true)
                }
            }
        }
    }
}

private extension Array where Element: Hashable {
    func uniqued() -> [Element] {
        var seen: Set<Element> = []
        return filter { seen.insert($0).inserted }
    }
}
