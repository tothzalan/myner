import SwiftUI
import UIKit

/// Otis's side of the conversation: no bubble, full-width text next to a small Otis, like the
/// assistant turns in Claude, ChatGPT and opencode. The mascot stays as a quiet avatar.
struct OtisTurn<Content: View>: View {
    var mood: OtisView.Mood = .calm
    @ViewBuilder var content: Content

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            OtisView(mood: mood, size: 30)
                .padding(.top, 1)
                .accessibilityHidden(true)
            content
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// One answer from Otis: what he did folded above it, a result block when the answer opens with one,
/// the toned-down markdown, a source footer, and (for an answer about a subscription) follow-up chips
/// that ask Otis to set up a reminder or a price watch.
struct OtisMessage: View {
    let text: String
    var trace: WakeActivity?
    /// The subscription this answer is about, for the follow-up chips.
    var subject: String?
    /// Sends a chat message; nil leaves out the chips and the chart's "Keep this updated".
    var onAsk: ((String) -> Void)?

    @State private var requested: [String] = []
    @State private var showingAutomations = false

    var body: some View {
        let parts = AnswerParts.split(text)
        OtisTurn {
            VStack(alignment: .leading, spacing: 8) {
                if let trace { WorkedRow(run: trace) }
                if let result = parts.result {
                    Text(MessageFormat.inline(result))
                        .font(.system(.title3, design: .rounded, weight: .bold))
                        .foregroundStyle(Theme.primary)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.inner, style: .continuous).fill(Theme.primary.opacity(0.1)))
                        .accessibilityLabel("Result: \(result)")
                }
                if !parts.body.isEmpty {
                    MessageBody(text: parts.body, onAsk: onAsk)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("Otis: \(MessageFormat.plain(parts.body))")
                }
                if let source = parts.source {
                    Label(source, systemImage: "checkmark.seal")
                        .font(.caption)
                        .foregroundStyle(Theme.mute)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let subject, let onAsk {
                    followUps(subject, onAsk)
                }
            }
        }
        .contextMenu {
            Button("Copy", systemImage: "doc.on.doc") { UIPasteboard.general.string = MessageFormat.plain(text) }
        }
        .sheet(isPresented: $showingAutomations) { WatchingView() }
    }

    @ViewBuilder private func followUps(_ name: String, _ ask: @escaping (String) -> Void) -> some View {
        let chips = [
            ("Remind me before it renews", "bell", ChatCopy.remindPrompt(name)),
            ("Watch this price", "eye", ChatCopy.watchPrompt(name)),
        ].filter { !requested.contains($0.0) }
        if !chips.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(chips, id: \.0) { chip in
                        Button {
                            requested.append(chip.0)
                            ask(chip.2)
                        } label: {
                            Label(chip.0, systemImage: chip.1)
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 8)
                                .background(Capsule().fill(Theme.card))
                                .overlay(Capsule().strokeBorder(Theme.primary.opacity(0.3)))
                        }
                        .foregroundStyle(Theme.primary)
                        .accessibilityHint("Asks Otis to set this up for \(name)")
                    }
                }
            }
        }
        if !requested.isEmpty {
            Button {
                showingAutomations = true
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.positive)
                    Text("Asked Otis to set this up").foregroundStyle(Theme.ink)
                    Text("· View").foregroundStyle(Theme.primary).fontWeight(.semibold)
                }
                .font(.footnote)
                .frame(minHeight: 32)
            }
            .buttonStyle(.plain)
            .accessibilityHint("Opens your automations")
        }
    }
}

/// Renders `MessageFormat.blocks`: paragraphs, a bold lead line for headings, simple lists and
/// plain code. Body size, generous line spacing, amounts in bold green.
struct MessageBody: View {
    let text: String
    /// Sends a chat message (the chart's "Keep this updated"); nil leaves it out.
    var onAsk: ((String) -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(MessageFormat.blocks(text).enumerated()), id: \.offset) { _, block in
                view(for: block)
            }
        }
        .font(Theme.otisBody)
        .foregroundStyle(Theme.ink)
        .lineSpacing(3)
        .tint(Theme.primary)
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func view(for block: MessageBlock) -> some View {
        switch block {
        case .paragraph(let s):
            Text(MessageFormat.inline(s, accent: Theme.primary))
        case .lead(let s):
            Text(MessageFormat.inline(s, accent: Theme.primary)).fontWeight(.bold)
        case .bullets(let items):
            ListBlock(items: items.map { ("•", $0) })
        case .numbered(let items):
            ListBlock(items: items.enumerated().map { ("\($0.offset + 1).", $0.element) })
        case .code(let s):
            ScrollView(.horizontal, showsIndicators: false) {
                Text(s).font(.system(.footnote, design: .monospaced)).padding(10)
            }
            .background(RoundedRectangle(cornerRadius: 8).fill(Theme.ink.opacity(0.05)))
        case .chart(let name):
            ChatChart(name: name, onAsk: onAsk)
        }
    }
}

/// A chart Otis drew in chat: the chart, "Open full screen" under its saved title, and "Keep this
/// updated", which asks Otis to rerun it on a schedule (he sets that up; nothing is promised here).
private struct ChatChart: View {
    @Environment(AppStore.self) private var store
    let name: String
    var onAsk: ((String) -> Void)?
    @State private var info: DashboardInfo?
    @State private var asked = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            DashboardChart(name: name, compact: true)
            if let caption = info?.caption, !caption.isEmpty {
                Text(caption).font(.caption).foregroundStyle(Theme.mute)
            }
            HStack(spacing: 14) {
                NavigationLink {
                    DashboardView(name: name, title: info?.title)
                } label: {
                    HStack(spacing: 4) {
                        Text("Open full screen")
                        Image(systemName: "arrow.up.left.and.arrow.down.right")
                    }
                }
                if let onAsk {
                    Button {
                        asked = true
                        onAsk(ChatCopy.keepUpdatedPrompt(info?.title))
                    } label: {
                        Label(asked ? "Asked Otis to keep it updated" : "Keep this updated",
                              systemImage: asked ? "checkmark.circle.fill" : "arrow.triangle.2.circlepath")
                    }
                    .disabled(asked)
                }
            }
            .font(.caption.weight(.semibold))
            .foregroundStyle(Theme.primary)
        }
        .padding(14)
        .cardBackground(radius: Theme.Radius.inner)
        .task(id: name) {
            info = (try? await store.api.dashboards())?.first { $0.name == name }
        }
    }
}

private struct ListBlock: View {
    let items: [(marker: String, text: String)]

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(item.marker)
                        .foregroundStyle(Theme.amber)
                        .fontWeight(.bold)
                        .frame(minWidth: 14, alignment: .leading)
                    Text(MessageFormat.inline(item.text, accent: Theme.primary))
                }
            }
        }
    }
}

/// The user's side: a soft tinted bubble on the right, at most about 80% of the width.
struct UserBubble: View {
    let text: String

    var body: some View {
        HStack {
            Spacer(minLength: 56)
            Text(text)
                .font(.body)
                .foregroundStyle(Theme.ink)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .background(
                    UnevenRoundedRectangle(
                        topLeadingRadius: 18, bottomLeadingRadius: 18, bottomTrailingRadius: 6, topTrailingRadius: 18,
                        style: .continuous
                    )
                    .fill(Theme.primary.opacity(0.12))
                )
                .contextMenu {
                    Button("Copy", systemImage: "doc.on.doc") { UIPasteboard.general.string = text }
                }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("You: \(text)")
    }
}
