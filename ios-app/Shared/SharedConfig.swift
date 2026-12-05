import Foundation

/// Connection settings the app shares with its widget through the App Group. The app writes them at
/// launch; the widget and its intents read them, falling back to the local backend and alice.
enum SharedConfig {
    static let appGroup = "group.com.otis.companion"
    static let defaultServer = "http://127.0.0.1:8000"
    static let defaultUser = "alice"

    private enum Key {
        static let server = "server", user = "user", token = "token"
    }

    private static var defaults: UserDefaults? { UserDefaults(suiteName: appGroup) }

    static func write(server: String, user: String, token: String) {
        guard let d = defaults else { return }
        d.set(server, forKey: Key.server)
        d.set(user, forKey: Key.user)
        d.set(token, forKey: Key.token)
    }

    static func client() -> APIClient {
        let d = defaults
        let server = d?.string(forKey: Key.server) ?? defaultServer
        let user = d?.string(forKey: Key.user) ?? defaultUser
        let token = d?.string(forKey: Key.token)
        return APIClient(
            baseURL: URL(string: server) ?? URL(string: defaultServer)!,
            userId: user,
            token: token
        )
    }
}
