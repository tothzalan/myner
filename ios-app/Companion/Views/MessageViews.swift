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

/// One answer from Otis: the toned-down markdown, with what he did folded above it.
struct OtisMessage: View {
    let text: String
    var trace: WakeActivity?

    var body: some View {
        OtisTurn {
            VStack(alignment: .leading, spacing: 4) {
                if let trace { WorkedRow(run: trace) }
                MessageBody(text: text)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Otis: \(MessageFormat.plain(text))")
            }
        }
        .contextMenu {
            Button("Copy", systemImage: "doc.on.doc") { UIPasteboard.general.string = MessageFormat.plain(text) }
        }
    }
}

/// Renders `MessageFormat.blocks`: paragraphs, a bold lead line for headings, simple lists and
/// plain code. Body size, generous line spacing, amounts in bold green.
struct MessageBody: View {
    let text: String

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
            VStack(alignment: .leading, spacing: 8) {
                DashboardChart(name: name, compact: true)
                NavigationLink {
                    DashboardView(name: name, title: "Chart")
                } label: {
                    HStack(spacing: 4) {
                        Text("Open full screen")
                        Image(systemName: "arrow.up.left.and.arrow.down.right")
                    }
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.primary)
                }
            }
            .padding(14)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Theme.card))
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
