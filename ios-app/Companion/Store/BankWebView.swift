import UIKit
import WebKit

/// The bank's consent pages for a real bank (Enable Banking), in an in-app web view.
///
/// The provider ends on its registered redirect URL (https://localhost:8000/callback), which nothing
/// serves on this machine and which the system browser sheet can't hand back to the app. This web
/// view catches that redirect before it loads, opens our backend's return route with the same query
/// instead, and finishes when the backend sends it on to `otis://connected`. Links into other apps
/// (a bank's own app) are handed to iOS.
@MainActor
final class BankWebView: NSObject, WKNavigationDelegate {
    private let redirect: BankRedirect
    private var continuation: CheckedContinuation<URL, Error>?
    private var sheet: UINavigationController?

    init(redirect: BankRedirect) {
        self.redirect = redirect
    }

    func start(_ url: URL) async throws -> URL {
        try await withCheckedThrowingContinuation { continuation in
            self.continuation = continuation
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()  // like the ephemeral browser session: no bank cookies kept
            let web = WKWebView(frame: .zero, configuration: config)
            web.navigationDelegate = self
            let page = UIViewController()
            page.view = web
            page.title = url.host
            page.navigationItem.leftBarButtonItem = UIBarButtonItem(
                systemItem: .cancel, primaryAction: UIAction { [weak self] _ in self?.finish(.failure(WebAuth.Failure.cancelled)) }
            )
            let nav = UINavigationController(rootViewController: page)
            nav.isModalInPresentation = true  // no swipe-away mid-consent; Cancel says what happens
            sheet = nav
            guard let top = Self.topController() else {
                finish(.failure(WebAuth.Failure.couldNotStart))
                return
            }
            top.present(nav, animated: true)
            web.load(URLRequest(url: url))
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = navigationAction.request.url else { return .allow }
        if url.scheme == "otis" {
            finish(.success(url))
            return .cancel
        }
        if let back = redirect.rewrite(url) {
            webView.load(URLRequest(url: back))
            return .cancel
        }
        if let scheme = url.scheme, scheme != "http", scheme != "https", scheme != "about" {
            await UIApplication.shared.open(url)
            return .cancel
        }
        return .allow
    }

    /// A server redirect to `otis://` can surface as a failed load instead of a policy question.
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let failing = (error as NSError).userInfo[NSURLErrorFailingURLErrorKey] as? URL
        if let failing, failing.scheme == "otis" { finish(.success(failing)) }
    }

    private func finish(_ result: Result<URL, Error>) {
        guard let continuation else { return }
        self.continuation = nil
        sheet?.dismiss(animated: true)
        sheet = nil
        continuation.resume(with: result)
    }

    private static func topController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let window = scenes.flatMap(\.windows).first(where: \.isKeyWindow) ?? scenes.first?.windows.first
        var top = window?.rootViewController
        while let next = top?.presentedViewController { top = next }
        return top
    }
}
