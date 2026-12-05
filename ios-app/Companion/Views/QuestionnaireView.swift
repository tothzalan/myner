import SwiftUI

struct QuestionnaireView: View {
    @Environment(AppStore.self) private var store
    @State private var draft = QuestionnaireDraft()
    @State private var questionIndex = 0

    private var question: QuestionnaireQuestion { QuestionnaireQuestion.all[questionIndex] }
    private var multipleChoice: Bool {
        if case .multiple = question.selection { true } else { false }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                OtisView(mood: .calm, size: 72)
                    .padding(.top, 24)
                Text("Let's get to know you.")
                    .font(Theme.otis(30))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                Text("A few quick answers will help Otis focus on what matters to you.")
                    .font(.subheadline)
                    .foregroundStyle(Theme.mute)

                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("Question \(questionIndex + 1) of \(QuestionnaireQuestion.all.count)")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Theme.mute)
                        Spacer()
                        Text(question.title)
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Theme.primary)
                    }
                    ProgressView(
                        value: Double(questionIndex + 1),
                        total: Double(QuestionnaireQuestion.all.count)
                    )
                    .tint(Theme.primary)
                }

                Text(question.prompt)
                    .font(Theme.otis(22, weight: .semibold))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                if multipleChoice {
                    Text(selectionHint)
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                }

                VStack(spacing: 10) {
                    ForEach(question.options, id: \.self) { option in
                        optionButton(option)
                    }
                }

                if let error = store.questionnaireError {
                    Text("I couldn't save your answers. \(error)")
                        .font(.footnote)
                        .foregroundStyle(Theme.warn)
                }

                Text("Your answers are saved to your profile and included in Otis's AI context to tailor his analysis. Connect a bank next to start the financial analysis.")
                    .font(.caption)
                    .foregroundStyle(Theme.mute)
                    .padding(.top, 4)
            }
            .padding(24)
        }
        .safeAreaInset(edge: .bottom) {
            HStack(spacing: 12) {
                if questionIndex > 0 {
                    Button("Back") {
                        withAnimation(.snappy) { questionIndex -= 1 }
                    }
                    .buttonStyle(PrimaryButtonStyle(filled: false))
                }
                Button {
                    if questionIndex == QuestionnaireQuestion.all.count - 1 {
                        if let profile = draft.profile { Task { await store.submitQuestionnaire(profile) } }
                    } else {
                        withAnimation(.snappy) { questionIndex += 1 }
                    }
                } label: {
                    HStack(spacing: 8) {
                        if store.questionnaireSaving { ProgressView().tint(.white) }
                        Text(continueLabel)
                    }
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(!draft.canContinue(question: questionIndex) || store.questionnaireSaving)
            }
            .padding(.horizontal, 24)
            .padding(.vertical, 10)
            .background(Theme.ground)
        }
        .groundBackground()
    }

    private var continueLabel: String {
        if store.questionnaireSaving { return "Saving…" }
        return questionIndex == QuestionnaireQuestion.all.count - 1 ? "Continue to my bank" : "Continue"
    }

    private var selectionHint: String {
        switch questionIndex {
        case 4: "Select all that apply."
        case 5: "Select all that apply. “I rarely overspend” stands on its own."
        case 7: "Choose up to 2."
        default: "Select all that apply."
        }
    }

    private func optionButton(_ option: String) -> some View {
        let isSelected = draft.selected(for: questionIndex).contains(option)
        let canSelect = draft.canSelect(option, question: questionIndex)
        return Button {
            withAnimation(.snappy) { draft.choose(option, question: questionIndex) }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(isSelected ? Theme.primary : Theme.mute.opacity(0.55))
                Text(option)
                    .font(.subheadline.weight(isSelected ? .semibold : .regular))
                    .foregroundStyle(Theme.ink)
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background {
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(isSelected ? Theme.primarySoft : Theme.card)
                    .strokeBorder(isSelected ? Theme.primary : Theme.ink.opacity(0.06), lineWidth: 1)
            }
        }
        .buttonStyle(.plain)
        .disabled(!canSelect)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}
