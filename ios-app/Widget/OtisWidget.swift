import AppIntents
import SwiftUI
import WidgetKit

@main
struct OtisWidgetBundle: WidgetBundle {
    var body: some Widget {
        OtisWidget()
    }
}

/// The daily glance on the Home Screen. Small: Otis's mood and the one number. Medium: the top
/// proposal with buttons that answer it in place.
struct OtisWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "OtisGlance", provider: GlanceProvider()) { entry in
            OtisWidgetView(entry: entry)
                .containerBackground(Theme.ground, for: .widget)
        }
        .configurationDisplayName("Otis")
        .description("Safe to spend until payday, and anything that needs you.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

struct GlanceEntry: TimelineEntry {
    let date: Date
    let glance: Glance?
    let failed: Bool

    static let sample = GlanceEntry(
        date: .now,
        glance: Glance(
            safeToSpend: 212, low: 180, high: 240, currency: "EUR", payday: nil, daysToPayday: 8,
            computedAt: nil, mood: .calm, headline: "All calm.", openProposals: 0, topProposal: nil, paused: false
        ),
        failed: false
    )
}

struct GlanceProvider: TimelineProvider {
    func placeholder(in context: Context) -> GlanceEntry { .sample }

    func getSnapshot(in context: Context, completion: @escaping @Sendable (GlanceEntry) -> Void) {
        if context.isPreview {
            completion(.sample)
            return
        }
        Task { completion(await Self.fetch()) }
    }

    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<GlanceEntry>) -> Void) {
        Task {
            let entry = await Self.fetch()
            // The app reloads timelines when the glance changes; this is the fallback refresh.
            completion(Timeline(entries: [entry], policy: .after(.now.addingTimeInterval(entry.failed ? 5 * 60 : 30 * 60))))
        }
    }

    static func fetch() async -> GlanceEntry {
        do {
            return GlanceEntry(date: .now, glance: try await SharedConfig.client().glance(), failed: false)
        } catch {
            return GlanceEntry(date: .now, glance: nil, failed: true)
        }
    }
}

struct OtisWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: GlanceEntry

    var body: some View {
        if let g = entry.glance {
            switch family {
            case .systemMedium: MediumGlance(glance: g)
            default: SmallGlance(glance: g)
            }
        } else {
            VStack(alignment: .leading, spacing: 6) {
                OtisView(mood: .calm, size: 40)
                Spacer(minLength: 0)
                Text("Can't reach Otis").font(.system(.subheadline, design: .rounded, weight: .bold)).foregroundStyle(Theme.ink)
                Text("Open the app to check").font(.caption2).foregroundStyle(Theme.mute)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

private struct SmallGlance: View {
    let glance: Glance

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            OtisView(mood: OtisView.Mood(glance.mood), size: 44)
            Spacer(minLength: 0)
            if let number = GlanceCopy.widgetNumber(glance) {
                Text(number)
                    .font(.system(size: 28, weight: .bold, design: .rounded))
                    .foregroundStyle(Theme.ink)
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
                    .privacySensitive()
            }
            Text(GlanceCopy.widgetCaption(glance))
                .font(.caption2)
                .foregroundStyle(Theme.mute)
                .lineLimit(2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibility)
    }

    private var accessibility: String {
        [GlanceCopy.moodLine(glance), GlanceCopy.widgetNumber(glance), GlanceCopy.widgetCaption(glance)]
            .compactMap { $0 }.joined(separator: ", ")
    }
}

private struct MediumGlance: View {
    let glance: Glance

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            SmallGlance(glance: glance)
                .frame(width: 110)
            if let p = glance.topProposal, !glance.paused {
                VStack(alignment: .leading, spacing: 8) {
                    Text(p.title)
                        .font(.system(.subheadline, design: .rounded, weight: .bold))
                        .foregroundStyle(Theme.ink)
                        .lineLimit(3)
                        .privacySensitive()
                    Spacer(minLength: 0)
                    HStack(spacing: 6) {
                        Button(intent: DecideProposalIntent(proposalId: p.id, decision: .approve)) {
                            Text(p.action.isEmpty ? "Yes" : p.action).lineLimit(1).minimumScaleFactor(0.7)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(Theme.primary)
                        Button(intent: DecideProposalIntent(proposalId: p.id, decision: .notNow)) {
                            Text("Not now").lineLimit(1)
                        }
                        .buttonStyle(.bordered)
                        .tint(Theme.ink)
                    }
                    .font(.caption.weight(.semibold))
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                VStack(alignment: .leading, spacing: 4) {
                    Text(GlanceCopy.moodLine(glance)).font(.system(.subheadline, design: .rounded, weight: .bold)).foregroundStyle(Theme.ink)
                    Text(glance.headline).font(.caption).foregroundStyle(Theme.mute).lineLimit(4)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}
