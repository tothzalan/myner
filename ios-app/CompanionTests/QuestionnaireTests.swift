import Foundation
import Testing
@testable import Companion

@Suite struct QuestionnaireTests {
    @Test func allQuestionsAreRequiredAndBuildTheBackendProfile() {
        var draft = QuestionnaireDraft()
        #expect(draft.profile == nil)

        for question in QuestionnaireQuestion.all {
            draft.choose(question.options[0], question: question.id)
        }

        let profile = draft.profile
        #expect(profile?.ageGroup == "18-24")
        #expect(profile?.financialGoals == ["Build an emergency fund"])
        #expect(profile?.appValues == ["Find ways to save money"])
        #expect(profile?.overspendingTriggers == ["Right after payday"])
    }

    @Test func multipleChoiceCapsAtTwoAndRarelyOverspendIsExclusive() {
        var draft = QuestionnaireDraft()
        let values = QuestionnaireQuestion.all[7]
        draft.choose(values.options[0], question: values.id)
        draft.choose(values.options[1], question: values.id)
        #expect(!draft.canSelect(values.options[2], question: values.id))
        draft.choose(values.options[2], question: values.id)
        #expect(draft.selected(for: values.id) == Array(values.options.prefix(2)))

        let triggers = QuestionnaireQuestion.all[5]
        draft.choose("I rarely overspend", question: triggers.id)
        draft.choose("Weekends", question: triggers.id)
        #expect(draft.selected(for: triggers.id) == ["Weekends"])
        draft.choose("I rarely overspend", question: triggers.id)
        #expect(draft.selected(for: triggers.id) == ["I rarely overspend"])
    }
}
