import SwiftUI
import UIKit

/// Colours and type from the design canvas: warm ground, evergreen primary, amber accents,
/// native SF for the app's own controls and SF Rounded for Otis's voice.
enum Theme {
    static let ground = Color(hex: 0xFBF6EE)
    static let card = Color.white
    static let ink = Color(hex: 0x1F1C2C)
    static let mute = Color(hex: 0x625D6E)
    static let primary = Color(hex: 0x24574A)
    static let primarySoft = Color(hex: 0xE4EFE9)
    static let amber = Color(hex: 0xE59A2F)
    static let amberText = Color(hex: 0x8A5300)
    static let peach = Color(hex: 0xFFF1DE)
    static let sand = Color(hex: 0xF6E3C8)
    static let warn = Color(hex: 0x9A3412)
    /// "Online", "On", a check that passed.
    static let positive = Color(hex: 0x16A34A)
    /// The background of a quiet pill or tile.
    static let quietFill = Color(hex: 0xEFEBE4)

    /// One set of corner radii: cards, blocks inside a card, small tiles.
    enum Radius {
        static let card: CGFloat = 20
        static let inner: CGFloat = 14
        static let tile: CGFloat = 10
    }

    /// Otis's chat text: the body style (follows Dynamic Type) in the rounded design, regular weight.
    static let otisBody = Font.system(.body, design: .rounded)

    /// Otis speaks in rounded type so his voice is always recognisable.
    static func otis(_ size: CGFloat, weight: Font.Weight = .bold) -> Font {
        .system(size: UIFontMetrics.default.scaledValue(for: size), weight: weight, design: .rounded)
    }
}

extension Color {
    init(hex: UInt32) {
        self.init(
            red: Double((hex >> 16) & 0xFF) / 255,
            green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255
        )
    }
}

/// Otis, the old tortoise (designed by Fable). Three moods as vector assets; sleeping is the calm
/// face dimmed with a "z".
struct OtisView: View {
    enum Mood: String, Sendable { case calm, glad, thinking, sleeping }
    var mood: Mood = .calm
    var size: CGFloat = 64

    var body: some View {
        Image(mood == .sleeping ? "otis-calm" : "otis-\(mood.rawValue)")
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
            .opacity(mood == .sleeping ? 0.55 : 1)
            .saturation(mood == .sleeping ? 0.4 : 1)
            .overlay(alignment: .topTrailing) {
                if mood == .sleeping {
                    Text("z")
                        .font(.system(size: size * 0.3, weight: .heavy, design: .rounded))
                        .foregroundStyle(Theme.mute)
                        .offset(x: size * 0.05, y: -size * 0.08)
                }
            }
            .accessibilityElement()
            .accessibilityLabel("Otis, \(mood.label)")
    }
}

extension OtisView.Mood {
    /// The glance's mood as a face: peeking uses the thinking face.
    init(_ mood: Glance.Mood) {
        switch mood {
        case .calm: self = .calm
        case .peeking: self = .thinking
        case .glad: self = .glad
        case .sleeping: self = .sleeping
        }
    }

    var label: String {
        switch self {
        case .calm: "calm"
        case .glad: "glad"
        case .thinking: "peeking"
        case .sleeping: "sleeping"
        }
    }
}
