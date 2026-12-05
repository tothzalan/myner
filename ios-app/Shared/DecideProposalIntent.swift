import AppIntents
import Foundation
import WidgetKit

/// One decision on one proposal, built once and used by the widget's buttons (it runs in place,
/// without opening the app). Posts the same decision the in-app card would.
struct DecideProposalIntent: AppIntent {
    static let title: LocalizedStringResource = "Answer Otis"
    static let description = IntentDescription("Answers one thing Otis asked you about.")
    static let isDiscoverable = false

    @Parameter(title: "Proposal") var proposalId: String
    /// "approve", "not_now" or "never".
    @Parameter(title: "Decision") var decision: String

    init() {}

    init(proposalId: String, decision: Decision) {
        self.proposalId = proposalId
        self.decision = decision.rawValue
    }

    func perform() async throws -> some IntentResult {
        let choice = Decision(rawValue: decision) ?? .notNow
        do {
            _ = try await SharedConfig.client().decide(proposalId, choice)
        } catch where APIClient.status(of: error) == 409 {
            // Already answered somewhere else: the widget just needs to catch up.
        }
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }
}
