import SwiftUI

struct QuestionnaireView: View {
    @Environment(AppStore.self) private var store
    @State private var draft = QuestionnaireDraft()
    @State private var questionIndex = 0

    private var isNameStep: Bool { questionIndex == 0 }
    private var question: QuestionnaireQuestion { QuestionnaireQuestion.all[max(0, questionIndex - 1)] }
    private var answerIndex: Int { questionIndex - 1 }
    private var stepCount: Int { QuestionnaireQuestion.all.count + 1 }
    private var multipleChoice: Bool {
        guard !isNameStep else { return false }
        if case .multiple = question.selection { return true }
        return false
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                StepSegments(count: stepCount, current: questionIndex)
                    .padding(.top, 12)

                // Otis introduces himself once; the later steps are just the question, so the
                // options fit on one screen without scrolling.
                if isNameStep {
                    OtisView(mood: .calm, size: 72)
                    Text("Hi, I'm Otis.")
                        .font(Theme.otis(30))
                        .foregroundStyle(Theme.ink)
                        .accessibilityAddTraits(.isHeader)
                    Text("Three quick questions, so I know where to look first.")
                        .font(.subheadline)
                        .foregroundStyle(Theme.mute)
                }

                Text(isNameStep ? "What should I call you?" : question.prompt)
                    .font(Theme.otis(22, weight: .semibold))
                    .foregroundStyle(Theme.ink)
                    .accessibilityAddTraits(.isHeader)
                if multipleChoice {
                    Text(selectionHint)
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                }

                if isNameStep {
                    TextField("First name or nickname", text: $draft.name)
                        .textContentType(.givenName)
                        .textInputAutocapitalization(.words)
                        .autocorrectionDisabled()
                        .font(.body)
                        .padding(14)
                        .cardBackground(radius: Theme.Radius.inner)
                } else {
                    VStack(spacing: 10) {
                        ForEach(question.options, id: \.self) { option in
                            optionButton(option)
                        }
                    }
                }

                if let error = store.questionnaireError {
                    Text("I couldn't save your answers. \(error)")
                        .font(.footnote)
                        .foregroundStyle(Theme.warn)
                }

                if isNameStep {
                    Text("I keep your answers in your profile and use them to decide what to show you first.")
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                        .padding(.top, 4)
                }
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
                    if questionIndex == stepCount - 1 {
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
                .disabled(!draft.canContinue(step: questionIndex) || store.questionnaireSaving)
            }
            .padding(.horizontal, 24)
            .padding(.vertical, 10)
            .background(Theme.ground)
        }
        .groundBackground()
    }

    private var continueLabel: String {
        if store.questionnaireSaving { return "Saving…" }
        return "Continue"
    }

    private var selectionHint: String {
        switch question.selection {
        case .single:
            ""
        case .multiple(let limit):
            limit.map { "Choose up to \($0)." } ?? "Select all that apply."
        }
    }

    private func optionButton(_ option: String) -> some View {
        let isSelected = draft.selected(for: answerIndex).contains(option)
        let canSelect = draft.canSelect(option, question: answerIndex)
        return Button {
            withAnimation(.snappy) { draft.choose(option, question: answerIndex) }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: question.selection == .single
                      ? (isSelected ? "checkmark.circle.fill" : "circle")
                      : (isSelected ? "checkmark.square.fill" : "square"))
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

/// Three short bars instead of "Question 1 of 6": the length is visible at a glance, and short looks short.
struct StepSegments: View {
    let count: Int
    let current: Int

    var body: some View {
        HStack(spacing: 6) {
            ForEach(0..<count, id: \.self) { i in
                Capsule()
                    .fill(i <= current ? Theme.primary : Theme.ink.opacity(0.1))
                    .frame(height: 5)
            }
        }
        .animation(.snappy, value: current)
        .accessibilityElement()
        .accessibilityLabel("Step \(current + 1) of \(count)")
    }
}
