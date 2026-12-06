import Charts
import SwiftUI

/// A saved chart (`GET /users/{id}/dashboards/{name}`), rendered natively with Swift Charts
/// (zero WebView or CDN dependencies; works offline with Dynamic Type and touch scrubbing).
struct DashboardChart: View {
    @Environment(AppStore.self) private var store
    let name: String
    var compact: Bool = false
    @State private var spec = LoadState<OtisChartSpec>.idle

    var body: some View {
        Group {
            switch spec {
            case .loaded(let chart):
                OtisChartView(spec: chart, compact: compact)
            case .failed(let error, _):
                VStack(alignment: .leading, spacing: 8) {
                    Text("I couldn't draw this chart.").font(Theme.otis(15, weight: .semibold)).foregroundStyle(Theme.ink)
                    Text(error).font(.caption).foregroundStyle(Theme.mute).lineLimit(3)
                    Button {
                        Task { await load() }
                    } label: {
                        Label("Try again", systemImage: "arrow.clockwise")
                    }
                    .font(.footnote.weight(.semibold))
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
            case .idle, .loading:
                HStack {
                    Spacer()
                    ProgressView()
                    Spacer()
                }
                .frame(minHeight: compact ? 140 : 200)
            }
        }
        .accessibilityElement(children: .contain)
        .task(id: name) { await load() }
    }

    private func load() async {
        spec.send(.start)
        do {
            let raw = try await store.api.dashboardSpec(name)
            spec.send(.succeeded(try ChartDecoder.decode(raw)))
        } catch {
            spec.send(.failed(error.localizedDescription))
        }
    }
}

/// A native Swift Charts renderer for `OtisChartSpec` (`bar`, `line`, `comparison`, `forecast`).
struct OtisChartView: View {
    let spec: OtisChartSpec
    var compact: Bool = false

    @State private var selectedIndex: Int?

    private var selectedPoint: OtisChartSpec.Point? {
        guard let idx = selectedIndex, spec.points.indices.contains(idx) else { return nil }
        return spec.points[idx]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            chartBody
            if !compact, let summary = spec.summaryLine {
                Text(summary)
                    .font(.caption)
                    .foregroundStyle(Theme.mute)
                    .privacySensitive()
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilitySummary)
    }

    @ViewBuilder private var header: some View {
        if let selected = selectedPoint {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(selected.label)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.mute)
                Text(spec.format(selected.value))
                    .font(.subheadline.monospacedDigit().weight(.bold))
                    .foregroundStyle(Theme.ink)
                    .privacySensitive()
                if let low = selected.low, let high = selected.high, low < high {
                    Text("(\(spec.format(low, cents: false))–\(spec.format(high, cents: false)))")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(Theme.mute)
                        .privacySensitive()
                } else if let note = selected.annotation {
                    Pill(text: note, tone: .attention)
                }
                Spacer(minLength: 0)
            }
        } else if spec.title != nil || spec.subtitle != nil {
            VStack(alignment: .leading, spacing: 2) {
                if let title = spec.title {
                    Text(title)
                        .font(Theme.otis(compact ? 16 : 18))
                        .foregroundStyle(Theme.ink)
                }
                if let subtitle = spec.subtitle {
                    Text(subtitle)
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                        .privacySensitive()
                }
            }
        }
    }

    @ViewBuilder private var chartBody: some View {
        if spec.prefersHorizontalBars {
            horizontalBarChart
        } else {
            switch spec.kind {
            case .bar, .comparison:
                verticalBarChart
            case .line, .forecast:
                lineOrForecastChart
            }
        }
    }

    private var horizontalBarChart: some View {
        let rowHeight: CGFloat = compact ? 34 : 40
        let totalHeight = max(CGFloat(spec.points.count) * rowHeight + 16, 100)
        let maxVal = max(spec.points.map(\.value).max() ?? 1, spec.referenceValue ?? 0, 1)

        return Chart {
            ForEach(spec.points) { pt in
                BarMark(
                    x: .value("Amount", pt.value),
                    y: .value("Item", pt.label)
                )
                .cornerRadius(6)
                .foregroundStyle(pt.highlight ? Theme.amber : Theme.primary)
                .annotation(position: .trailing, alignment: .leading, spacing: 6) {
                    HStack(spacing: 4) {
                        Text(spec.format(pt.value))
                            .font(.caption.monospacedDigit().weight(.semibold))
                            .foregroundStyle(pt.highlight ? Theme.amberText : Theme.ink)
                            .privacySensitive()
                        if let note = pt.annotation {
                            Text(note)
                                .font(.caption2.weight(.bold))
                                .foregroundStyle(Theme.warn)
                                .privacySensitive()
                        }
                    }
                }
            }
            if let ref = spec.referenceValue {
                RuleMark(x: .value(spec.referenceLabel ?? "Reference", ref))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 4]))
                    .foregroundStyle(Theme.mute.opacity(0.7))
            }
        }
        .chartXScale(domain: 0...(maxVal * 1.32))
        .chartXAxis(.hidden)
        .chartYAxis {
            AxisMarks(position: .leading) { _ in
                AxisValueLabel()
                    .font(.caption.weight(.medium))
                    .foregroundStyle(Theme.ink)
            }
        }
        .chartPlotStyle { plotArea in
            plotArea.padding(.leading, 8)
        }
        .chartLegend(.hidden)
        .frame(height: totalHeight)
    }

    private var verticalBarChart: some View {
        Chart {
            ForEach(Array(spec.points.enumerated()), id: \.element.id) { idx, pt in
                BarMark(
                    x: .value("Step", idx),
                    y: .value("Amount", pt.value)
                )
                .cornerRadius(6)
                .foregroundStyle(barColor(index: idx, point: pt))
            }
            if let ref = spec.referenceValue {
                RuleMark(y: .value(spec.referenceLabel ?? "Usual", ref))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 4]))
                    .foregroundStyle(Theme.mute.opacity(0.65))
            }
            if let idx = selectedIndex, spec.points.indices.contains(idx) {
                RuleMark(x: .value("Selected", idx))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    .foregroundStyle(Theme.mute.opacity(0.45))
            }
        }
        .chartXSelection(value: $selectedIndex)
        .chartXAxis { indexAxisMarks }
        .chartYAxis { valueAxisMarks }
        .chartLegend(.hidden)
        .frame(height: compact ? 155 : 205)
    }

    private var lineOrForecastChart: some View {
        Chart {
            ForEach(Array(spec.points.enumerated()), id: \.element.id) { idx, pt in
                if let low = pt.low, let high = pt.high, low < high {
                    AreaMark(
                        x: .value("Step", idx),
                        yStart: .value("Low", low),
                        yEnd: .value("High", high)
                    )
                    .foregroundStyle(Theme.primary.opacity(0.12))
                } else {
                    AreaMark(
                        x: .value("Step", idx),
                        y: .value("Value", pt.value)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [Theme.primary.opacity(0.20), Theme.primary.opacity(0.01)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                }

                LineMark(
                    x: .value("Step", idx),
                    y: .value("Value", pt.value),
                    series: .value("Series", pt.series ?? "Primary")
                )
                .interpolationMethod(.catmullRom)
                .lineStyle(StrokeStyle(lineWidth: 2.5, lineCap: .round))
                .foregroundStyle(pt.series == nil ? Theme.primary : Theme.amber)

                if pt.highlight || selectedIndex == idx || spec.points.count <= 8 {
                    PointMark(
                        x: .value("Step", idx),
                        y: .value("Value", pt.value)
                    )
                    .symbolSize(selectedIndex == idx || pt.highlight ? 56 : 26)
                    .foregroundStyle(pt.highlight ? Theme.amber : Theme.primary)
                }
            }
            if let ref = spec.referenceValue {
                RuleMark(y: .value(spec.referenceLabel ?? "Usual", ref))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 4]))
                    .foregroundStyle(Theme.mute.opacity(0.65))
            }
            if let idx = selectedIndex, spec.points.indices.contains(idx) {
                RuleMark(x: .value("Selected", idx))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    .foregroundStyle(Theme.mute.opacity(0.5))
            }
        }
        .chartXSelection(value: $selectedIndex)
        .chartXAxis { indexAxisMarks }
        .chartYAxis { valueAxisMarks }
        .chartLegend(.hidden)
        .frame(height: compact ? 160 : 215)
    }

    private func barColor(index: Int, point: OtisChartSpec.Point) -> Color {
        if let selectedIndex, selectedIndex != index {
            return (point.highlight ? Theme.amber : Theme.primary).opacity(0.45)
        }
        return point.highlight ? Theme.amber : Theme.primary
    }

    @AxisContentBuilder private var indexAxisMarks: some AxisContent {
        let count = spec.points.count
        let stride = max(1, count / 4)
        let indices = Array(Swift.stride(from: 0, to: count, by: stride))
        AxisMarks(values: indices) { val in
            if let idx = val.as(Int.self), spec.points.indices.contains(idx) {
                AxisValueLabel {
                    Text(spec.points[idx].label)
                        .font(.caption2)
                        .foregroundStyle(Theme.mute)
                }
            }
        }
    }

    @AxisContentBuilder private var valueAxisMarks: some AxisContent {
        AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { val in
            AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                .foregroundStyle(Theme.ink.opacity(0.10))
            if let d = val.as(Double.self) {
                AxisValueLabel {
                    Text(spec.format(d, cents: false))
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(Theme.mute)
                        .privacySensitive()
                }
            }
        }
    }

    private var accessibilitySummary: String {
        let head = spec.title ?? "Chart"
        let detail = spec.summaryLine ?? "\(spec.points.count) values"
        return "\(head), \(detail)"
    }
}

/// A chart on its own screen, with summary figures below.
struct DashboardView: View {
    @Environment(AppStore.self) private var store
    let name: String
    /// The saved title; nil looks it up (a chart opened from chat), so the screen is never just "Chart".
    var title: String?
    @State private var info: DashboardInfo?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Card {
                    DashboardChart(name: name, compact: false)
                    if let caption = info?.caption, !caption.isEmpty {
                        Text(caption).font(.caption).foregroundStyle(Theme.mute)
                    }
                }
                OtisSays(
                    mood: .calm,
                    avatar: 44,
                    text: "Drag across the chart to inspect individual values, or ask me on Home if something looks off."
                )
            }
            .padding(16)
        }
        .groundBackground()
        .navigationTitle(title ?? info?.title ?? "")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: name) {
            info = (try? await store.api.dashboards())?.first { $0.name == name }
        }
    }
}
