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
        #expect(profile?.ageGroup == "18-24")
        #expect(profile?.biggestChallenge == ["Saving money"])
        #expect(profile?.financialGoals == ["Build an emergency fund"])
        #expect(profile?.appValues == ["Find ways to save money"])
    }

    @Test func challengesAreMultipleChoiceAndAppValuesCapAtThree() {
        var draft = QuestionnaireDraft()
        draft.name = "Sam"
        let challenges = QuestionnaireQuestion.all[3]
        draft.choose(challenges.options[0], question: challenges.id)
        draft.choose(challenges.options[1], question: challenges.id)
        #expect(draft.selected(for: challenges.id) == Array(challenges.options.prefix(2)))

        let values = QuestionnaireQuestion.all[5]
        draft.choose(values.options[0], question: values.id)
        draft.choose(values.options[1], question: values.id)
        draft.choose(values.options[2], question: values.id)
        #expect(!draft.canSelect(values.options[3], question: values.id))
        draft.choose(values.options[3], question: values.id)
        #expect(draft.selected(for: values.id) == Array(values.options.prefix(3)))
    }
}
