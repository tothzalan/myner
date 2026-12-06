import Foundation

struct QuestionnaireQuestion: Equatable, Sendable, Identifiable {
    enum Selection: Equatable, Sendable {
        case single
        case multiple(limit: Int?)
    }

    let id: Int
    let title: String
    let prompt: String
    let options: [String]
    let selection: Selection

    /// Only what the bank data can't tell: what the user wants. Each answer changes what Otis leads with
    /// in the first look. Age, situation and spending habits were cut: the transactions answer those.
    static let all: [QuestionnaireQuestion] = [
        .init(id: 0, title: "Your goals", prompt: "What are you working towards?",
              options: [
                "Build an emergency fund", "Save for a home", "Save for a car", "Become debt free",
                "Travel more", "Invest more", "Retire comfortably", "Increase my income",
                "Stop living paycheck to paycheck",
              ], selection: .multiple(limit: nil)),
        .init(id: 1, title: "Where I help", prompt: "Where should I help most?",
              options: [
                "Find ways to save money", "Help me avoid impulse purchases", "Help me reach goals faster",
                "Track subscriptions", "Improve my spending habits", "Investment guidance",
                "Future financial projections", "Personalized financial coaching",
              ], selection: .multiple(limit: 3)),
    ]
}

struct QuestionnaireDraft: Equatable, Sendable {
    var name = ""
    private(set) var selections: [[String]] = Array(repeating: [], count: QuestionnaireQuestion.all.count)

    func selected(for question: Int) -> [String] {
        guard selections.indices.contains(question) else { return [] }
        return selections[question]
    }

    func canContinue(step: Int) -> Bool {
        if step == 0 { return !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        return !selected(for: step - 1).isEmpty
    }

    func canSelect(_ option: String, question: Int) -> Bool {
        guard let item = QuestionnaireQuestion.all.first(where: { $0.id == question }),
              item.options.contains(option) else { return false }
        let current = selected(for: question)
        guard !current.contains(option) else { return true }
        if case .multiple(let limit) = item.selection, let limit, current.count >= limit {
            return false
        }
        return true
    }

    mutating func choose(_ option: String, question: Int) {
        guard canSelect(option, question: question),
              let item = QuestionnaireQuestion.all.first(where: { $0.id == question }) else { return }
        switch item.selection {
        case .single:
            selections[question] = [option]
        case .multiple:
            if selections[question].contains(option) {
                selections[question].removeAll { $0 == option }
            } else {
                selections[question].append(option)
            }
        }
    }

    var profile: OnboardingProfileRequest? {
        let cleanName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanName.isEmpty, selections.count == QuestionnaireQuestion.all.count,
              selections.allSatisfy({ !$0.isEmpty }) else { return nil }
        return OnboardingProfileRequest(name: cleanName, financialGoals: selections[0], appValues: selections[1])
    }
}
