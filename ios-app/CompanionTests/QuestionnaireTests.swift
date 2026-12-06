import Foundation
import Testing
@testable import Companion

@Suite struct QuestionnaireTests {
    @Test func allQuestionsAreRequiredAndBuildTheBackendProfile() {
        var draft = QuestionnaireDraft()
        #expect(!draft.canContinue(step: 0))
        draft.name = " Sam "
        #expect(draft.canContinue(step: 0))
        #expect(draft.profile == nil)

        for question in QuestionnaireQuestion.all {
            draft.choose(question.options[0], question: question.id)
        }

        let profile = draft.profile
        #expect(profile?.name == "Sam")
        #expect(profile?.ageGroup == nil)
        #expect(profile?.financialGoals == ["Build an emergency fund"])
        #expect(profile?.appValues == ["Find ways to save money"])
    }

    @Test func onboardingIsThreeStepsNameGoalsAndWhatMatters() {
        #expect(QuestionnaireQuestion.all.map(\.title) == ["Your goals", "Where I help"])
    }

    @Test func goalsAreMultipleChoiceAndAppValuesCapAtThree() {
        var draft = QuestionnaireDraft()
        draft.name = "Sam"
        let goals = QuestionnaireQuestion.all[0]
        draft.choose(goals.options[0], question: goals.id)
        draft.choose(goals.options[1], question: goals.id)
        #expect(draft.selected(for: goals.id) == Array(goals.options.prefix(2)))

        let values = QuestionnaireQuestion.all[1]
        draft.choose(values.options[0], question: values.id)
        draft.choose(values.options[1], question: values.id)
        draft.choose(values.options[2], question: values.id)
        #expect(!draft.canSelect(values.options[3], question: values.id))
        draft.choose(values.options[3], question: values.id)
        #expect(draft.selected(for: values.id) == Array(values.options.prefix(3)))
    }
}
