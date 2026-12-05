import AuthenticationServices
import UIKit

/// Opens the bank's consent page in the system browser sheet (never a web view, so the bank's own
/// app can take over) and returns the `otis://` callback URL.
@MainActor
final class WebAuth: NSObject, ASWebAuthenticationPresentationContextProviding {
    enum Failure: LocalizedError {
        case cancelled
        case couldNotStart
        var errorDescription: String? {
            switch self {
            case .cancelled: "Cancelled"
            case .couldNotStart: "Couldn't open the bank's page"
            }
        }
    }

    private var session: ASWebAuthenticationSession?

    func start(_ url: URL, callbackScheme: String = "otis") async throws -> URL {
        defer { session = nil }
        return try await withCheckedThrowingContinuation { continuation in
            let s = ASWebAuthenticationSession(url: url, callbackURLScheme: callbackScheme) { callback, error in
                if let callback {
                    continuation.resume(returning: callback)
                } else if let error = error as? ASWebAuthenticationSessionError, error.code == .canceledLogin {
                    continuation.resume(throwing: Failure.cancelled)
                } else {
                    continuation.resume(throwing: error ?? Failure.couldNotStart)
                }
            }
            s.presentationContextProvider = self
            s.prefersEphemeralWebBrowserSession = true
            session = s
            if !s.start() {
                session = nil
                continuation.resume(throwing: Failure.couldNotStart)
            }
        }
    }

    nonisolated func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        MainActor.assumeIsolated {
            let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            let windows = scenes.flatMap(\.windows)
            return windows.first(where: \.isKeyWindow) ?? windows.first ?? ASPresentationAnchor()
        }
    }
}
