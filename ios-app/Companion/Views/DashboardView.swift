import SwiftUI
import WebKit

/// A saved Vega-Lite chart, by name (`GET /users/{id}/dashboards/{name}`). Watchers show the chart
/// they made. Dev viewer: loads vega-embed from a CDN.
struct DashboardChart: View {
    @Environment(AppStore.self) private var store
    let name: String
    @State private var page = LoadState<String>.idle

    var body: some View {
        Group {
            switch page {
            case .loaded(let html):
                VegaWebView(html: html)
            case .failed(let error, _):
                VStack(spacing: 8) {
                    Text("I couldn't draw this chart. \(error)").font(.footnote).foregroundStyle(Theme.warn)
                    Button("Try again") { Task { await load() } }.font(.footnote.weight(.semibold))
                }
                .padding()
            case .idle, .loading:
                ProgressView()
            }
        }
        .accessibilityLabel("Chart")
        .task(id: name) { await load() }
    }

    private func load() async {
        page.send(.start)
        do {
            let spec = String(decoding: try await store.api.dashboardSpec(name), as: UTF8.self)
            page.send(.succeeded(DashboardView.page(spec: spec)))
        } catch {
            page.send(.failed(error.localizedDescription))
        }
    }
}

/// A chart on its own screen.
struct DashboardView: View {
    let name: String
    let title: String

    var body: some View {
        DashboardChart(name: name)
            .groundBackground()
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
    }

    static func page(spec: String) -> String {
        """
        <!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
        <script src="https://cdn.jsdelivr.net/npm/vega@5"></script>
        <script src="https://cdn.jsdelivr.net/npm/vega-lite@5"></script>
        <script src="https://cdn.jsdelivr.net/npm/vega-embed@6"></script>
        <style>body{margin:0;padding:16px;background:#FBF6EE;font-family:-apple-system}#v{width:100%}</style>
        </head><body><div id="v"></div><script>
        const spec = \(spec);
        spec.width = "container";
        vegaEmbed('#v', spec, {actions:false, config:{background:'#FBF6EE', font:'-apple-system',
          range:{category:['#24574A','#E59A2F','#B4452A','#625D6E']}}});
        </script></body></html>
        """
    }
}

struct VegaWebView: UIViewRepresentable {
    let html: String
    func makeUIView(context: Context) -> WKWebView {
        let v = WKWebView()
        v.isOpaque = false
        v.backgroundColor = .clear
        return v
    }
    func updateUIView(_ view: WKWebView, context: Context) {
        guard context.coordinator.loaded != html else { return }
        context.coordinator.loaded = html
        view.loadHTMLString(html, baseURL: nil)
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator {
        var loaded: String?
    }
}
