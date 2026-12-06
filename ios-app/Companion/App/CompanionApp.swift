import SwiftUI

@main
struct CompanionApp: App {
    @State private var store = AppStore()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(store)
                .tint(Theme.primary)
                .onAppear { store.start() }
                .onChange(of: phase) { _, now in
                    if now == .active { store.start() }
                }
        }
    }
}

/// Onboarding until a source is connected, then Home / Watching / You. Ask is a sheet from Home.
struct RootView: View {
    @Environment(AppStore.self) private var store

    var body: some View {
        Group {
            switch store.gate {
            case .checking:
                VStack(spacing: 16) {
                    OtisView(mood: .calm, size: 96)
                    ProgressView()
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .groundBackground()
                .accessibilityLabel("Otis is getting ready")
            case .questionnaire:
                QuestionnaireView()
            case .failed(let reason):
                VStack(alignment: .leading, spacing: 18) {
                    OtisView(mood: .calm, size: 80)
                    Text("I can't reach the server right now.").font(Theme.otis(24)).foregroundStyle(Theme.ink)
                    Text(reason).font(.footnote).foregroundStyle(Theme.mute).lineLimit(4)
                    Button("Try again") { Task { await store.checkSources() } }.buttonStyle(PrimaryButtonStyle())
                }
                .padding(24)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .groundBackground()
            case .onboarding:
                OnboardingView()
            case .ready:
                TabView {
                    Tab("Home", systemImage: "house.fill") { HomeView() }
                        .badge(store.unseenCount)
                    Tab("Automations", systemImage: "binoculars.fill") { WatchingView() }
                    Tab("You", systemImage: "person.crop.circle") { YouView() }
                }
                .fullScreenCover(
                    isPresented: Binding(
                        get: { store.isAddingSource },
                        set: { if !$0 { store.cancelAddingSource() } }
                    )
                ) {
                    OnboardingView()
                }
            }
        }
        .animation(.snappy, value: store.gate)
        // The presenter's tools reach every screen: Control-Option-D, the otisdemo:// link, or a long press on
        // Otis on Home. While the add-a-bank cover is up, that cover hosts them instead.
        .demoTools(active: !store.isAddingSource)
        .onOpenURL { url in
            if url.scheme == "otisdemo" { store.demoPanelOpen = true }
        }
    }
}
