import Foundation

/// The overall progress on the Connected screen while Otis writes the first look. The run's length
/// varies, so this is an honest estimate rather than a real percentage: the run's own steps
/// set a floor for each stage, elapsed time eases the bar forward between steps, and it never shows
/// full until the story has arrived. Pure, so it is testable.
struct FirstLookProgress: Equatable, Sendable {
    enum Stage: Int, CaseIterable, Sendable {
        case reading, payments, payday, watching, writing

        var label: String {
            switch self {
            case .reading: "Reading your accounts"
            case .payments: "Finding your regular payments"
            case .payday: "Working out your payday"
            case .watching: "Setting up what I'll keep an eye on"
            case .writing: "Writing up what I found"
            }
        }

        /// Where the bar is at least, once this stage has started.
        var floor: Double { [0.05, 0.2, 0.45, 0.65, 0.85][rawValue] }
    }

    /// What the store knows: the current run's steps (if one is on screen), when the bank connected,
    /// and whether the story is in.
    let steps: [WakeActivity.Step]
    let since: Date
    let now: Date
    let ready: Bool

    /// A first look usually takes a minute or two.
    static let typical: TimeInterval = 75

    var stage: Stage {
        if ready { return .writing }
        let tools = steps.map(\.tool)
        if tools.contains("tell_story") { return .writing }
        if tools.contains("watch") || tools.contains("save_dashboard") { return .watching }
        let helpers = steps.filter { $0.tool == "edit_file" && $0.label == "Building a helper" }.count
        if helpers >= 2 { return .payday }
        if helpers == 1 || tools.contains("shell") { return .payments }
        return .reading
    }

    var fraction: Double {
        if ready { return 1 }
        let elapsed = max(0, now.timeIntervalSince(since))
        let eased = 0.9 * (1 - exp(-elapsed / Self.typical))
        return min(0.95, max(stage.floor, eased))
    }

    /// "About a minute left", "Almost there", or nothing once it's ready.
    var remaining: String? {
        if ready { return nil }
        let elapsed = now.timeIntervalSince(since)
        if stage == .writing || elapsed > Self.typical * 1.2 { return "Almost there" }
        let left = Self.typical - elapsed
        return left > 45 ? "About a minute left" : "Less than a minute left"
    }
}
