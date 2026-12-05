import SwiftUI

/// Otis's speech: his face plus a rounded-type bubble.
struct OtisSays: View {
    var mood: OtisView.Mood = .calm
    var avatar: CGFloat = 56
    let text: String

    var body: some View {
        HStack(alignment: .bottom, spacing: 10) {
            OtisView(mood: mood, size: avatar)
            Text(text)
                .font(Theme.otis(17))
                .foregroundStyle(Theme.ink)
                .padding(.horizontal, 14)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    UnevenRoundedRectangle(topLeadingRadius: 20, bottomLeadingRadius: 6, bottomTrailingRadius: 20, topTrailingRadius: 20)
                        .fill(Theme.card)
                        .shadow(color: Theme.ink.opacity(0.06), radius: 9, y: 4)
                )
        }
    }
}

struct PrimaryButtonStyle: ButtonStyle {
    var filled = true
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.body.weight(.semibold))
            .frame(maxWidth: .infinity, minHeight: 46)
            .padding(.horizontal, 12)
            .foregroundStyle(filled ? Color.white : Theme.ink)
            .background(
                Capsule()
                    .fill(filled ? Theme.primary : Theme.ground)
                    .strokeBorder(filled ? Color.clear : Theme.ink.opacity(0.1), lineWidth: 1)
            )
            .opacity(configuration.isPressed ? 0.8 : 1)
    }
}

/// The one section heading style in the app: sentence case, semibold, muted. `inset` lines it up
/// with the text inside the cards below it.
struct SectionLabel: View {
    let text: String
    var inset: CGFloat = 4
    var body: some View {
        Text(text)
            .font(.headline)
            .foregroundStyle(Theme.mute)
            .padding(.horizontal, inset)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
    }
}

/// A rounded white card, like an inset grouped section.
struct Card<Content: View>: View {
    var fill: Color = Theme.card
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) { content }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .cardBackground(fill)
    }
}

extension View {
    /// Every card-like surface: the same fill, radius and corner style.
    func cardBackground(_ fill: Color = Theme.card, radius: CGFloat = Theme.Radius.card) -> some View {
        background(RoundedRectangle(cornerRadius: radius, style: .continuous).fill(fill))
    }
}

/// Small connection indicator for the nav bar.
struct ConnectionPill: View {
    @Environment(AppStore.self) private var store
    var body: some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(store.isPaused && store.connection == .online ? "Otis is paused" : store.connection.label)
                .font(.footnote.weight(.semibold))
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(Capsule().fill(Theme.card))
        .accessibilityElement(children: .combine)
    }

    private var color: Color {
        if store.isPaused && store.connection == .online { return Theme.mute }
        switch store.connection {
        case .connecting: return Theme.mute
        case .online: return Theme.positive
        case .offline: return Theme.warn
        }
    }
}

/// "3 min ago" that refreshes on its own instead of freezing at the value it had when drawn.
struct RelativeTime: View {
    let date: Date?
    var prefix = ""

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { ctx in
            Text(prefix + (date.map { RelativeTime.format($0, now: ctx.date) } ?? ""))
        }
    }

    nonisolated static func format(_ date: Date, now: Date) -> String {
        if now.timeIntervalSince(date) < 60 { return "just now" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .short
        return f.localizedString(for: date, relativeTo: now)
    }
}

extension View {
    func groundBackground() -> some View {
        background(Theme.ground.ignoresSafeArea())
    }
}

extension Date {
    var relative: String {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .short
        return f.localizedString(for: self, relativeTo: .now)
    }
}

/// A network screen's error line with a retry, in Otis's voice. The button shows it is working and
/// can't be tapped again until the retry finishes.
struct RetryNote: View {
    let text: String
    var detail: String?
    let retry: () async -> Void
    @State private var retrying = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(text).font(Theme.otis(15, weight: .semibold)).foregroundStyle(Theme.ink)
            if let detail { Text(detail).font(.caption).foregroundStyle(Theme.mute).lineLimit(3) }
            Button {
                retrying = true
                Task {
                    await retry()
                    retrying = false
                }
            } label: {
                HStack(spacing: 6) {
                    if retrying { ProgressView() } else { Image(systemName: "arrow.clockwise") }
                    Text(retrying ? "Trying…" : "Try again")
                }
            }
            .font(.subheadline.weight(.semibold))
            .disabled(retrying)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
    }
}

/// The app's one small capsule: "Active", "Paused", "New automation", "On". An optional icon or dot.
struct Pill: View {
    enum Tone { case good, attention, urgent, quiet }
    let text: String
    var tone: Tone = .quiet
    var icon: String?
    var dot = false

    var body: some View {
        HStack(spacing: 5) {
            if dot { Circle().fill(dotColor).frame(width: 7, height: 7) }
            if let icon { Image(systemName: icon) }
            Text(text)
        }
        .font(.caption.weight(.semibold))
        .foregroundStyle(fg)
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Capsule().fill(bg))
        .fixedSize()
    }

    private var fg: Color {
        switch tone {
        case .good: Theme.primary
        case .attention: Theme.amberText
        case .urgent: Theme.warn
        case .quiet: Theme.mute
        }
    }

    private var bg: Color {
        switch tone {
        case .good: Theme.primarySoft
        case .attention, .urgent: Theme.peach
        case .quiet: Theme.quietFill
        }
    }

    private var dotColor: Color { tone == .good ? Theme.positive : tone == .quiet ? Theme.mute : Theme.amber }
}

/// A coloured square with a short label: banks and proposal tiles ("ING", "St").
struct LetterTile: View {
    let text: String
    var color: Color = Theme.primary
    var size: CGFloat = 40

    var body: some View {
        Text(text)
            .font(.system(size: size * (text.count > 2 ? 0.3 : 0.38), weight: .bold, design: .rounded))
            .foregroundStyle(.white)
            .minimumScaleFactor(0.5)
            .lineLimit(1)
            .padding(4)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.26, style: .continuous).fill(color))
            .accessibilityHidden(true)
    }

    /// "Storytel renews Friday" → "St"
    static func initials(_ title: String) -> String {
        let word = title.split(separator: " ").first.map(String.init) ?? title
        return String(word.prefix(2))
    }
}

/// A bank's own app icon (bundled in Assets › Banks, from the bank's App Store listing), so the
/// picker and the sources look like the banks people know; a letter tile for banks we have no icon for.
struct BankIcon: View {
    let name: String
    var short: String? = nil
    var color: Color = Theme.primary
    var size: CGFloat = 40

    var body: some View {
        if let asset = Self.asset(for: name) {
            Image(asset)
                .resizable()
                .interpolation(.high)
                .scaledToFill()
                .frame(width: size, height: size)
                .clipShape(RoundedRectangle(cornerRadius: size * 0.26, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: size * 0.26, style: .continuous)
                        .strokeBorder(Theme.ink.opacity(0.08), lineWidth: 0.5)
                )
                .accessibilityHidden(true)
        } else {
            let text = short ?? name
            LetterTile(text: text.count <= 3 ? text : String(text.prefix(2)), color: color, size: size)
        }
    }

    nonisolated static let known = [
        "revolut", "otp", "wise", "kh", "cib", "n26", "raiffeisen", "erste", "unicredit", "airwallex", "bunq",
        "genome", "granit", "ibanfirst", "magnet", "mbh", "oberbank", "paypal",
    ]

    /// "K&H" → "bank-kh", "Gránit Bank" → "bank-granit", "MBH Bank (ex-MKB Bank)" → "bank-mbh".
    nonisolated static func asset(for name: String) -> String? {
        let key = name.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil)
            .lowercased()
            .filter { $0.isLetter || $0.isNumber }
        return known.first { key.hasPrefix($0) }.map { "bank-\($0)" }
    }
}

/// The confirmation after a decision, at the bottom of the screen.
struct ToastView: View {
    let toast: Toast

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: toast.failed ? "exclamationmark.circle.fill" : "checkmark.circle.fill")
                .foregroundStyle(toast.failed ? Theme.amber : Theme.primarySoft)
            Text(toast.text).font(Theme.otis(15, weight: .semibold)).foregroundStyle(.white)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(Capsule().fill(Theme.ink.opacity(0.92)))
        .padding(.horizontal, 16)
        .accessibilityElement(children: .combine)
    }
}
