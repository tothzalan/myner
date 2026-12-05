import Foundation

struct QuestionnaireQuestion: Equatable, Sendable, Identifiable {
    enum Selection: Equatable, Sendable {
        case single
        case multiple(limit: Int?, exclusive: String?)
    }

    let id: Int
    let title: String
    let prompt: String
    let options: [String]
    let selection: Selection

    static let all: [QuestionnaireQuestion] = [
        .init(id: 0, title: "Age group", prompt: "What age group are you in?",
              options: ["18-24", "25-34", "35-44", "45-54", "55+"], selection: .single),
        .init(id: 1, title: "Current situation", prompt: "Which best describes your current situation?",
              options: [
                "Student", "Early Career Professional", "Mid-Career Professional", "Senior Professional",
                "Freelancer / Contractor", "Business Owner", "Between Jobs", "Retired",
              ], selection: .single),
        .init(id: 2, title: "Spending habits", prompt: "How would you describe your spending habits?",
              options: [
                "I spend almost everything I earn", "I don't really track my spending",
                "I try to budget but often exceed it", "I track my spending occasionally",
                "I actively manage my finances",
              ], selection: .single),
        .init(id: 3, title: "Biggest challenge", prompt: "What is your biggest financial challenge?",
              options: [
                "Saving money", "Overspending", "Debt", "Investing", "Growing my income",
                "Planning for the future", "Managing subscriptions", "Staying consistent",
              ], selection: .single),
        .init(id: 4, title: "Financial goals", prompt: "What are your financial goals?",
              options: [
                "Build an emergency fund", "Save for a home", "Save for a car", "Become debt free",
                "Travel more", "Invest more", "Retire comfortably", "Increase my income",
                "Stop living paycheck to paycheck",
              ], selection: .multiple(limit: nil, exclusive: nil)),
        .init(id: 5, title: "Spending triggers", prompt: "When are you most likely to overspend?",
              options: [
                "Right after payday", "Online shopping", "Weekends", "Traveling", "Going out with friends",
                "Sales and discounts", "Stressful periods", "I rarely overspend",
              ], selection: .multiple(limit: nil, exclusive: "I rarely overspend")),
        .init(id: 6, title: "Purchase decisions", prompt: "How do you usually make purchase decisions?",
              options: [
                "I buy things immediately", "I think about it for a day or two", "I research before buying",
                "I compare multiple options", "I rarely buy non-essential items",
              ], selection: .single),
        .init(id: 7, title: "What matters to you", prompt: "What would make this app valuable to you?",
              options: [
                "Find ways to save money", "Help me avoid impulse purchases", "Help me reach goals faster",
                "Track subscriptions", "Improve my spending habits", "Investment guidance",
                "Future financial projections", "Personalized financial coaching",
              ], selection: .multiple(limit: 2, exclusive: nil)),
    ]
}

struct QuestionnaireDraft: Equatable, Sendable {
    private(set) var selections: [[String]] = Array(repeating: [], count: QuestionnaireQuestion.all.count)

    func selected(for question: Int) -> [String] { selections[question] }

    func canContinue(question: Int) -> Bool { !selections[question].isEmpty }

    func canSelect(_ option: String, question: Int) -> Bool {
        guard let item = QuestionnaireQuestion.all.first(where: { $0.id == question }),
              item.options.contains(option) else { return false }
        guard !selections[question].contains(option) else { return true }
        if case .multiple(let limit, _) = item.selection, let limit, selections[question].count >= limit {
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
        case .multiple(_, let exclusive):
            if selections[question].contains(option) {
                selections[question].removeAll { $0 == option }
            } else if option == exclusive {
                selections[question] = [option]
            } else {
                if let exclusive { selections[question].removeAll { $0 == exclusive } }
                selections[question].append(option)
            }
        }
    }

    var profile: OnboardingProfile? {
        guard selections.count == QuestionnaireQuestion.all.count,
              selections.allSatisfy({ !$0.isEmpty }) else { return nil }
        return OnboardingProfile(
            ageGroup: selections[0][0],
            currentSituation: selections[1][0],
            spendingHabits: selections[2][0],
            biggestChallenge: selections[3][0],
            financialGoals: selections[4],
            overspendingTriggers: selections[5],
            purchaseDecisions: selections[6][0],
            appValues: selections[7]
        )
    }
}
