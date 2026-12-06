import Foundation

/// The backend's HTTP API (`backend/src/myner/api/app.py`). Chat is asynchronous: POST returns 202
/// and the reply lands in the inbox, so the app polls the inbox.
struct APIClient: Sendable {
    var baseURL: URL
    var userId: String

    enum APIError: LocalizedError {
        case http(Int, String)
        /// What the user reads. The server's raw reply stays in `body`, never on screen.
        var errorDescription: String? {
            switch self {
            case .http(let code, _):
                switch code {
                case 500...: return "Something went wrong on my side. Try again in a moment."
                case 404: return "I couldn't find that any more."
                case 409: return "That changed in the meantime. Pull down to refresh."
                case 429: return "That's a lot at once. Give me a minute."
                default: return "That didn't go through."
                }
            }
        }

        var body: String { switch self { case .http(_, let body): body } }

        var status: Int { switch self { case .http(let code, _): code } }
    }

    /// The HTTP status of a failed call, if it got that far.
    static func status(of error: Error) -> Int? { (error as? APIError)?.status }

    // MARK: Endpoints

    func health() async throws -> Health { try await get("health") }

    func inbox(after: String? = nil) async throws -> [InboxItem] {
        var q = [URLQueryItem(name: "limit", value: "100")]
        if let after { q.append(URLQueryItem(name: "after", value: after)) }
        return try await get("users/\(userId)/inbox", query: q)
    }

    @discardableResult
    func feedback(_ itemId: String, _ action: Feedback) async throws -> InboxItem {
        try await post("users/\(userId)/inbox/\(itemId)/feedback", body: ["action": action.rawValue])
    }

    func chat(_ message: String) async throws -> Accepted {
        try await post("users/\(userId)/chat", body: ["message": message])
    }

    func syncBank() async throws -> Accepted { try await post("users/\(userId)/bank/sync", body: [String: String]()) }

    func activity(limit: Int = 5) async throws -> [WakeActivity] {
        try await get("users/\(userId)/activity", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    func dashboards() async throws -> [DashboardInfo] { try await get("users/\(userId)/dashboards") }

    func dashboardSpec(_ name: String) async throws -> Data { try await raw("users/\(userId)/dashboards/\(name)") }

    // Dev and demo triggers (served only when the backend is not in the cloud).

    func devSalary(amount: Double) async throws -> Accepted {
        try await post("dev/users/\(userId)/salary", body: ["amount": amount])
    }

    func devFireSchedules() async throws -> Row { try await post("dev/schedules/fire?user=\(userId)", body: [String: String]()) }

    func chats(limit: Int = 100) async throws -> [ChatTurn] {
        try await get("users/\(userId)/chats", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    /// Every memory topic with its content (the index, then each topic).
    func memoryTopics() async throws -> [MemoryTopic] {
        let index: MemoryIndex = try await get("users/\(userId)/memory")
        // agent-notes/ are Otis's own scratch notes (plans, what to check next), not facts about the user.
        let topics = index.topics.filter { !$0.path.contains("/agent-notes/") }
        return try await withThrowingTaskGroup(of: (Int, MemoryTopic).self) { group in
            for (i, t) in topics.enumerated() {
                let path = t.path.hasPrefix("/") ? String(t.path.dropFirst()) : t.path
                group.addTask { (i, try await self.get("users/\(self.userId)/memory/topics/\(path)")) }
            }
            var out = topics
            for try await (i, t) in group { out[i] = t }
            return out
        }
    }

    @discardableResult
    func putTopic(_ path: String, _ edit: TopicEdit) async throws -> MemoryTopic {
        try await send("users/\(userId)/memory/topics/\(Self.topicPath(path))", method: "PUT", body: edit)
    }

    func deleteTopic(_ path: String) async throws {
        try await sendEmpty("users/\(userId)/memory/topics/\(Self.topicPath(path))", method: "DELETE")
    }

    static func topicPath(_ path: String) -> String { path.hasPrefix("/") ? String(path.dropFirst()) : path }

    func devRuns() async throws -> [Row] { try await get("dev/users/\(userId)/runs") }

    // MARK: Platform (backend/src/myner/api/platform.py)

    func watchers() async throws -> [Watcher] { try await get("users/\(userId)/watchers") }

    func watcher(_ id: String) async throws -> Watcher { try await get("users/\(userId)/watchers/\(id)") }

    func patchWatcher(_ id: String, _ patch: WatcherPatch) async throws -> Watcher {
        try await send("users/\(userId)/watchers/\(id)", method: "PATCH", body: patch)
    }

    func deleteWatcher(_ id: String) async throws { try await sendEmpty("users/\(userId)/watchers/\(id)", method: "DELETE") }

    /// Run now: one extra run of an automation that is on. 409 when it is off, 429 if it ran in the last minute.
    func runWatcher(_ id: String) async throws { try await sendEmpty("users/\(userId)/watchers/\(id)/run", method: "POST") }

    /// Open proposals (at most three, ordered by urgency then newest), or every recent one.
    func proposals(openOnly: Bool = true) async throws -> [Proposal] {
        try await get("users/\(userId)/proposals", query: openOnly ? [URLQueryItem(name: "status", value: "open")] : [])
    }

    func decide(_ proposalId: String, _ decision: Decision) async throws -> Proposal {
        try await send("users/\(userId)/proposals/\(proposalId)/decision", method: "POST", body: ["decision": decision.rawValue])
    }

    func transactions(ids: [String]) async throws -> [Transaction] {
        guard !ids.isEmpty else { return [] }
        return try await get("users/\(userId)/transactions", query: [URLQueryItem(name: "ids", value: ids.joined(separator: ","))])
    }

    func glance() async throws -> Glance { try await get("users/\(userId)/glance") }

    func insights(period: InsightPeriod = .cycle) async throws -> MoneyInsights {
        try await get("users/\(userId)/insights", query: [URLQueryItem(name: "period", value: period.rawValue)])
    }

    /// The newest story of a kind, or nil when there is none yet (404).
    func latestStory(_ kind: Story.Kind) async throws -> Story? {
        do {
            let story: Story = try await get("users/\(userId)/stories/latest", query: [URLQueryItem(name: "kind", value: kind.rawValue)])
            return story
        } catch let error as APIError where error.status == 404 {
            return nil
        }
    }

    func markStorySeen(_ id: String) async throws { try await sendEmpty("users/\(userId)/stories/\(id)/seen", method: "POST") }

    /// The banks to pick from: Enable Banking's list for the backend's configured country, or the mock catalog.
    func banks() async throws -> [Bank] { try await get("banks") }

    func sources() async throws -> [Source] { try await get("users/\(userId)/sources") }

    func onboardingProfile() async throws -> OnboardingProfile? {
        do {
            return try await get("users/\(userId)/onboarding-profile")
        } catch let error as APIError where error.status == 404 {
            return nil
        }
    }

    func saveOnboardingProfile(_ profile: OnboardingProfileRequest) async throws -> OnboardingProfile {
        try await send(
            "users/\(userId)/onboarding-profile",
            method: "PUT",
            body: profile
        )
    }

    func connectSource(bank: String) async throws -> ConnectStart {
        try await send("users/\(userId)/sources/connect", method: "POST", body: ["bank": bank])
    }

    func completeSource(sessionId: String) async throws -> Source {
        try await send("users/\(userId)/sources/callback", method: "POST", body: ["session_id": sessionId])
    }

    func deleteSource(_ id: String) async throws { try await sendEmpty("users/\(userId)/sources/\(id)", method: "DELETE") }

    func settings() async throws -> Settings { try await get("users/\(userId)/settings") }

    func patchSettings(_ patch: SettingsPatch) async throws -> Settings {
        try await send("users/\(userId)/settings", method: "PATCH", body: patch)
    }

    /// Scheduled reminders, soonest first (including ones that fired in the last two days).
    func reminders() async throws -> [Reminder] { try await get("users/\(userId)/reminders") }

    func cancelReminder(_ id: String) async throws { try await sendEmpty("users/\(userId)/reminders/\(id)", method: "DELETE") }

    // Dev triggers for the platform demo.

    func devReset() async throws { try await sendEmpty("dev/users/\(userId)/reset", method: "POST") }

    /// Seeds disclosed mock data (fixture bank, forecast, proposals, watcher, story) so the app is
    /// explorable before a real bank is connected. Served only when the backend is not in the cloud.
    func devSampleData() async throws { try await sendEmpty("dev/users/\(userId)/sample-data", method: "POST") }
    /// The hidden demo panel's sample bank, connected like a real one (Otis does a live first look). MOCK.
    func connectSample() async throws -> Source {
        try await post("dev/users/\(userId)/sample-data/connect", body: [String: String]())
    }
    func firstLookFacts() async throws -> FirstLookFacts { try await get("users/\(userId)/first-look/facts") }
    func watchingSummary() async throws -> WatchingSummary { try await get("users/\(userId)/watching/summary") }
    func devPriceRise() async throws { try await sendEmpty("dev/users/\(userId)/price-rise", method: "POST") }
    func devRecap() async throws { try await sendEmpty("dev/users/\(userId)/recap", method: "POST") }
    func devRunWatcher(_ id: String) async throws { try await sendEmpty("dev/users/\(userId)/watchers/\(id)/run", method: "POST") }

    // MARK: Plumbing

    /// Shared with tests, so decode tests use exactly what the app uses.
    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    private func request(_ path: String, query: [URLQueryItem] = [], method: String = "GET", body: Data? = nil) -> URLRequest {
        var comps = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if let qIndex = path.firstIndex(of: "?") {
            comps = URLComponents(url: baseURL.appendingPathComponent(String(path[..<qIndex])), resolvingAgainstBaseURL: false)!
            comps.query = String(path[path.index(after: qIndex)...])
        }
        if !query.isEmpty { comps.queryItems = (comps.queryItems ?? []) + query }
        var req = URLRequest(url: comps.url!, timeoutInterval: 15)
        req.httpMethod = method
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return req
    }

    private func send(_ req: URLRequest) async throws -> Data {
        let (data, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else { throw APIError.http(code, String(decoding: data, as: UTF8.self)) }
        return data
    }

    private func raw(_ path: String) async throws -> Data { try await send(request(path)) }

    private func get<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        try Self.decoder.decode(T.self, from: try await send(request(path, query: query)))
    }

    private func post<T: Decodable, B: Encodable>(_ path: String, body: B) async throws -> T {
        try await send(path, method: "POST", body: body)
    }

    private func send<T: Decodable, B: Encodable>(_ path: String, method: String, body: B) async throws -> T {
        let data = try JSONEncoder().encode(body)
        return try Self.decoder.decode(T.self, from: try await send(request(path, method: method, body: data)))
    }

    /// A call whose response body does not matter (204, or a 202 the app does not read).
    private func sendEmpty(_ path: String, method: String) async throws {
        _ = try await send(request(path, method: method, body: method == "POST" ? Data("{}".utf8) : nil))
    }
}
