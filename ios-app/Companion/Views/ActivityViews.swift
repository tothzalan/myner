import SwiftUI

/// Otis at work: a headline, the steps he has taken (each with a live status), the line he is on now
/// and the elapsed time. Shown on Today while any wake runs, and in Ask under the message he is answering.
struct OtisWorkingCard: View {
    let headline: String
    let steps: [WakeActivity.Step]
    let status: String
    let finished: Bool
    let failed: Bool
    let since: Date?

    init(activity a: WakeActivity) {
        headline = ActivityCopy.headline(a)
        steps = a.steps
        status = ActivityCopy.status(a)
        finished = !a.phase.isActive
        failed = a.phase == .failed
        since = a.startDate
    }

    init(queuedLabel: String, since: Date) {
        headline = queuedLabel
        steps = []
        status = "Waking up…"
        finished = false
        failed = false
        self.since = since
    }

    var body: some View {
        Card(fill: Theme.peach) {
            HStack(alignment: .top, spacing: 10) {
                OtisView(mood: finished ? (failed ? .calm : .glad) : .thinking, size: 48)
                VStack(alignment: .leading, spacing: 8) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(headline).font(Theme.otis(17)).foregroundStyle(Theme.ink)
                        Spacer(minLength: 8)
                        if let since, !finished { Elapsed(since: since) }
                    }
                    StepList(steps: steps)
                    StatusLine(text: status, live: !finished, failed: failed)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .animation(.snappy, value: steps)
        .animation(.snappy, value: status)
    }
}

/// The chat version: Otis's turn while he works, in the same unbubbled layout as his answers.
struct OtisWorkingRow: View {
    let run: WakeActivity?

    var body: some View {
        OtisTurn(mood: .thinking) {
            VStack(alignment: .leading, spacing: 6) {
                if let run {
                    StepList(steps: run.steps, compact: true)
                    StatusLine(text: ActivityCopy.status(run), live: run.phase.isActive, failed: run.phase == .failed)
                } else {
                    StatusLine(text: "Got it. Getting started…", live: true, failed: false)
                }
            }
        }
        .animation(.snappy, value: run)
        .accessibilityElement(children: .combine)
    }
}

/// After a reply: one quiet line saying how Otis got there ("Worked 9s · 4 steps"), tap to see the steps.
struct WorkedRow: View {
    let run: WakeActivity
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button {
                withAnimation(.snappy) { open.toggle() }
            } label: {
                HStack(spacing: 4) {
                    Text(ActivityCopy.worked(run))
                    Image(systemName: "chevron.right")
                        .font(.caption2.weight(.semibold))
                        .rotationEffect(.degrees(open ? 90 : 0))
                }
                .font(.footnote)
                .foregroundStyle(Theme.mute)
                .frame(minHeight: 28)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(open ? "Hides the steps" : "Shows the steps Otis took")
            if open { StepList(steps: run.steps, compact: true, finished: true) }
        }
    }
}

struct StepList: View {
    let steps: [WakeActivity.Step]
    var compact = false
    /// Shown after the run ended: a step still marked running is drawn as done.
    var finished = false

    var body: some View {
        if !steps.isEmpty {
            VStack(alignment: .leading, spacing: compact ? 3 : 5) {
                ForEach(Array(collapsed.enumerated()), id: \.offset) { _, s in
                    HStack(spacing: 8) {
                        icon(finished && s.step.status == .running ? .done : s.step.status).frame(width: 16)
                        Text(s.count > 1 ? "\(s.step.label) ×\(s.count)" : s.step.label)
                            .font(compact ? .footnote : .subheadline)
                            .foregroundStyle(s.step.status == .running && !finished ? Theme.ink : Theme.mute)
                    }
                    .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
        }
    }

    /// Runs of the same label merge into one row ("Checking my notes ×3"), like an agent trace.
    private var collapsed: [(step: WakeActivity.Step, count: Int)] {
        var out: [(step: WakeActivity.Step, count: Int)] = []
        for s in steps {
            if let last = out.last, last.step.label == s.label, last.step.status != .running {
                out[out.count - 1] = (s, last.count + 1)
            } else {
                out.append((s, 1))
            }
        }
        return out
    }

    @ViewBuilder private func icon(_ status: WakeActivity.Step.Status) -> some View {
        switch status {
        case .running: ProgressView().controlSize(.mini)
        case .done: Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.primary)
        case .error: Image(systemName: "arrow.uturn.left.circle.fill").foregroundStyle(Theme.amber)
        }
    }
}

struct StatusLine: View {
    let text: String
    let live: Bool
    let failed: Bool

    var body: some View {
        HStack(spacing: 6) {
            if live { PulsingDot() }
            Text(text)
                .font(Theme.otis(15, weight: .semibold))
                .foregroundStyle(failed ? Theme.warn : live ? Theme.ink : Theme.primary)
                .contentTransition(.opacity)
        }
    }
}

private struct PulsingDot: View {
    @State private var on = false
    var body: some View {
        Circle()
            .fill(Theme.amber)
            .frame(width: 8, height: 8)
            .opacity(on ? 1 : 0.3)
            .onAppear { withAnimation(.easeInOut(duration: 0.7).repeatForever()) { on = true } }
    }
}

private struct Elapsed: View {
    let since: Date
    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            Text("\(max(0, Int(ctx.date.timeIntervalSince(since))))s")
                .font(.caption.monospacedDigit())
                .foregroundStyle(Theme.mute)
        }
    }
}

/// Today's slot for Otis's work, driven by `ActivityMachine.State`.
struct ActivitySlot: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        switch store.activity.state {
        case .idle:
            EmptyView()
        case .queued(let label, let since):
            OtisWorkingCard(queuedLabel: label, since: since).transition(.opacity)
        case .working(let a), .finished(let a, _):
            OtisWorkingCard(activity: a).transition(.opacity)
        }
    }
}
