import SwiftUI

/// The presenter's hidden tools: nothing on screen opens them. Control-Option-D on a hardware keyboard
/// (the Mac's keyboard in the Simulator), the link otisdemo://tools (`xcrun simctl openurl booted otisdemo://tools`,
/// which needs no keyboard focus), or a 1.5 s press on Otis on Home bring up the panel from any screen.
/// They drive the real backend pipeline; the sample bank is the fallback if the live bank connect fails.
extension View {
    /// `active: false` where a cover is up over this view (the cover's own screen hosts the tools then),
    /// so only one view ever tries to present the panel.
    func demoTools(active: Bool = true) -> some View { modifier(DemoToolsModifier(active: active)) }
}

private struct DemoToolsModifier: ViewModifier {
    @Environment(AppStore.self) private var store
    let active: Bool
    /// Follows `store.demoPanelOpen` a beat later, so a sheet the screen had open (chat, a card) can close
    /// first: SwiftUI can't present this one over another.
    @State private var shown = false

    func body(content: Content) -> some View {
        content
            .background {
                if active {
                    Button("Demo tools") { store.demoPanelOpen.toggle() }
                        .keyboardShortcut("d", modifiers: [.control, .option])
                        .opacity(0)
                        .accessibilityHidden(true)
                        .allowsHitTesting(false)
                }
            }
            .task(id: active && store.demoPanelOpen) {
                guard active && store.demoPanelOpen else { shown = false; return }
                try? await Task.sleep(for: .milliseconds(450))
                shown = true
            }
            .sheet(isPresented: Binding(
                get: { shown },
                set: { if !$0 { shown = false; store.demoPanelOpen = false } }
            )) {
                DemoPanel().presentationDetents([.medium, .large])
            }
    }
}

private struct DemoPanel: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var confirmReset = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button {
                        Task {
                            dismiss()
                            try? await Task.sleep(for: .milliseconds(400))
                            await store.lookAround()
                        }
                    } label: {
                        Label(store.seedingSample ? "Connecting the sample bank…" : "Connect the sample bank",
                              systemImage: "building.columns")
                    }
                    .disabled(store.seedingSample || !store.hasNoBank && store.gate == .ready)
                    if let error = store.sampleError {
                        Text(error).font(.footnote).foregroundStyle(Theme.warn)
                    }
                } header: {
                    Text("If the live bank connect fails")
                } footer: {
                    Text("A sample Hungarian account (mock data), connected the way a real bank connects: Otis does the same live first look.")
                }

                if store.gate == .ready {
                    Section("Wake Otis") {
                        trigger("Payday lands", icon: "banknote") { _ = try await $0.devSalary(amount: 3240) }
                        trigger("Price rise", icon: "arrow.up.right.circle") { try await $0.devPriceRise() }
                        trigger("Sync bank", icon: "arrow.triangle.2.circlepath") { _ = try await $0.syncBank() }
                        trigger("Run scheduled check-ins", icon: "clock") { _ = try await $0.devFireSchedules() }
                        trigger("Run recap", icon: "sparkles") { try await $0.devRecap() }
                        if case .failed(let label, let reason) = store.action {
                            Text("\(label) didn't work. \(reason)").font(.footnote).foregroundStyle(Theme.warn)
                        }
                    }
                }

                Section {
                    Button("Start over", systemImage: "arrow.counterclockwise", role: .destructive) { confirmReset = true }
                } footer: {
                    Text("Otis forgets this user on the local backend: memory, automations, cards and the bank connection.")
                }
            }
            .navigationTitle("Demo tools")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
            .confirmationDialog("Start over?", isPresented: $confirmReset, titleVisibility: .visible) {
                Button("Forget everything and start over", role: .destructive) {
                    Task {
                        dismiss()
                        await store.startOver()
                    }
                }
            }
        }
    }

    private func trigger(_ title: String, icon: String, _ call: @escaping @Sendable (APIClient) async throws -> Void) -> some View {
        Button {
            Task {
                await store.run(title, call)
                await store.loadRecap()
            }
        } label: {
            HStack {
                Label(title, systemImage: icon)
                Spacer()
                if store.action.isRunning { ProgressView() }
            }
        }
        .disabled(store.activity.isBusy || store.action.isRunning)
    }
}
