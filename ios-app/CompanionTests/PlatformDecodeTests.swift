import Foundation
import Testing
@testable import Companion

/// Every platform model decodes example payloads shaped like the backend's platform API, with the app's own decoder.
enum Fixtures {
    static func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try APIClient.decoder.decode(T.self, from: Data(json.utf8))
    }

    static let proposal = """
    {
      "id": "1796460951364-ab12cd34",
      "kind": "action",
      "title": "Storytel renews Friday",
      "because": "It has charged €12.99 for 7 months, and in October you said you'd stopped listening.",
      "action": "Remind me Tuesday",
      "effect": "I'll send you the cancel steps on Tue 22 Dec at 18:00. Nothing changes at your bank.",
      "evidence": ["txn-id-1", "txn-id-2"],
      "amount": 12.99,
      "confidence": "high",
      "urgency": "soon",
      "status": "open",
      "watcher_id": "subscription-check",
      "created_at": "2026-12-05T09:00:00+00:00",
      "expires_at": "2026-12-19T09:00:00+00:00",
      "decided_at": null,
      "decision": null
    }
    """

    static func proposal(
        _ id: String, urgency: String = "soon", status: String = "open", created: String = "2026-12-05T09:00:00+00:00",
        kind: String = "action", action: String = "Remind me Tuesday", extra: String = ""
    ) -> Proposal {
        let json = """
        {\(extra)"id": "\(id)", "kind": "\(kind)", "title": "Storytel renews Friday", "because": "it renews",
         "action": "\(action)", "effect": "I'll remind you.", "confidence": "high", "urgency": "\(urgency)",
         "status": "\(status)", "created_at": "\(created)"}
        """
        return try! decode(Proposal.self, json)
    }
}

@Suite struct PlatformDecodeTests {
    @Test func watcher() throws {
        let w = try Fixtures.decode(Watcher.self, """
        {
          "id": "subscription-check",
          "title": "Subscription check",
          "promise": "Every Monday I compare your subscriptions with last month and tell you if a price changes.",
          "script": "tools/subscription_audit.py",
          "schedule": "weekly",
          "on_events": ["transactions.new"],
          "state": "active",
          "frequency": "normal",
          "created_at": "2026-12-05T09:00:00+00:00",
          "last_run_at": "2026-12-07T08:00:00+00:00",
          "last_result": "quiet",
          "last_summary": "Nothing new",
          "next_run_at": "2026-12-14T08:00:00+00:00",
          "runs": [ {"at": "2026-12-07T08:00:00+00:00", "result": "quiet", "summary": "Nothing new"} ],
          "dashboard": "subscriptions"
        }
        """)
        #expect(w.id == "subscription-check")
        #expect(w.state == .active && w.frequency == .normal)
        #expect(w.onEvents == ["transactions.new"])
        #expect(w.lastResult == .quiet)
        #expect(w.recentRuns.first?.summary == "Nothing new")
        #expect(w.dashboard == "subscriptions")
        #expect(w.lastRunDate != nil)
    }

    @Test func watcherBeforeFirstRunAndUnknownState() throws {
        let w = try Fixtures.decode(Watcher.self, """
        {"id": "w", "title": "Fee finder", "promise": "p", "schedule": null, "state": "hibernating",
         "frequency": "less", "last_run_at": null, "last_result": null, "next_run_at": null}
        """)
        #expect(w.state == .active)  // unknown values fall back instead of failing
        #expect(w.frequency == .less)
        #expect(w.lastRunDate == nil && w.recentRuns.isEmpty && w.dashboard == nil)
    }

    @Test func proposal() throws {
        let p = try Fixtures.decode(Proposal.self, Fixtures.proposal)
        #expect(p.kind == .action && p.urgency == .soon && p.confidence == .high && p.status == .open)
        #expect(p.receipts == ["txn-id-1", "txn-id-2"])
        #expect(p.amount == 12.99)
        #expect(p.watcherId == "subscription-check")
        #expect(p.decision == nil && p.decidedAt == nil)
    }

    @Test func answeredProposal() throws {
        let json = Fixtures.proposal
            .replacingOccurrences(of: "\"decision\": null", with: "\"decision\": \"not_now\"")
            .replacingOccurrences(of: "\"status\": \"open\"", with: "\"status\": \"dismissed\"")
        let p = try Fixtures.decode(Proposal.self, json)
        #expect(p.decision == .notNow && p.status == .dismissed)
    }

    @Test func transaction() throws {
        let t = try Fixtures.decode([Transaction].self, """
        [{"id": "txn-id-1", "booking_date": "2026-11-20", "amount": -12.99, "currency": "EUR",
          "counterparty": "Storytel", "description": "Subscription", "category": "Subscriptions"}]
        """)
        #expect(t.first?.amount == -12.99 && t.first?.bookingDate == "2026-11-20")
    }

    @Test func onboardingProfileDecodesBackendFieldsAndEncodesRequestKeys() throws {
        let profile = try Fixtures.decode(OnboardingProfile.self, """
        {"name":"Sam","age_group":"25-34","current_situation":"Student","spending_habits":"I track my spending occasionally",
         "biggest_challenge":["Saving money","Debt"],"financial_goals":["Build an emergency fund"],
         "app_values":["Track subscriptions"],"completed_at":"2026-12-05T10:00:00+00:00"}
        """)
        #expect(profile.name == "Sam" && profile.ageGroup == "25-34" && profile.completedAt != nil)
        let encoded = try JSONEncoder().encode(OnboardingProfileRequest(
            name: "Sam",
            ageGroup: "25-34",
            currentSituation: "Student",
            spendingHabits: "I track my spending occasionally",
            biggestChallenge: ["Saving money", "Debt"],
            financialGoals: ["Build an emergency fund"],
            appValues: ["Track subscriptions"]
        ))
        let json = try #require(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        #expect(json["name"] as? String == "Sam")
        #expect(json["age_group"] as? String == "25-34")
        #expect(json["biggest_challenge"] as? [String] == ["Saving money", "Debt"])
        #expect(json["app_values"] as? [String] == ["Track subscriptions"])
    }

    @Test func glance() throws {
        let g = try Fixtures.decode(Glance.self, """
        {
          "safe_to_spend": 212.0, "low": 180.0, "high": 240.0, "currency": "EUR",
          "payday": "2026-12-25", "days_to_payday": 8, "computed_at": "2026-12-05T07:00:00+00:00",
          "mood": "peeking", "headline": "Two things need you.", "open_proposals": 2,
          "top_proposal": \(Fixtures.proposal), "paused": false
        }
        """)
        #expect(g.safeToSpend == 212 && g.daysToPayday == 8 && g.mood == .peeking)
        #expect(g.topProposal?.title == "Storytel renews Friday")
    }

    @Test func glanceWithoutForecast() throws {
        let g = try Fixtures.decode(Glance.self, """
        {"safe_to_spend": null, "low": null, "high": null, "currency": "EUR", "payday": null,
         "days_to_payday": null, "computed_at": null, "mood": "sleeping", "headline": "Resting.",
         "open_proposals": 0, "top_proposal": null, "paused": true}
        """)
        #expect(g.safeToSpend == nil && g.daysToPayday == nil && g.mood == .sleeping && g.paused)
    }

    @Test func story() throws {
        let s = try Fixtures.decode(Story.self, """
        {
          "id": "st-1", "kind": "first_look", "title": "First look", "created_at": "2026-12-05T09:00:00+00:00",
          "cards": [
            {"headline": "You have 6 subscriptions.", "number": "€67.94", "caption": "a month, about €815 a year",
             "lines": [ {"label": "Netflix", "value": "€13.99"} ], "evidence": ["txn-id"]},
            {"headline": "Payday is the 25th."}
          ],
          "proposal_id": "p-1", "seen": false
        }
        """)
        #expect(s.kind == .firstLook && s.cards.count == 2 && s.proposalId == "p-1" && !s.seen)
        #expect(s.cards[0].lines?.first == StoryLine(label: "Netflix", value: "€13.99"))
        #expect(s.cards[1].number == nil)
    }

    @Test func banksAndSource() throws {
        let banks = try Fixtures.decode([Bank].self, """
        [{"id": "ing", "name": "ING", "short": "ING", "color": "#F26A1B", "popular": true}]
        """)
        #expect(banks.first?.hex == 0xF26A1B && banks.first?.popular == true)

        let s = try Fixtures.decode(Source.self, """
        {
          "id": "src-ing-1", "kind": "bank", "bank": "ing", "name": "ING",
          "accounts": [ {"id": "a1", "name": "Betaalrekening", "iban_last4": "4471"} ],
          "status": "reconfirm", "valid_until": "2027-06-03", "connected_at": "2026-12-05T09:00:00+00:00",
          "last_synced_at": null
        }
        """)
        #expect(s.status == .reconfirm && s.accounts.first?.ibanLast4 == "4471" && s.lastSyncedAt == nil)
        #expect(s.accounts.first?.currency == nil && s.accountsSummary == "Betaalrekening ··4471")

        // Revolut: an account per currency, every one named after the holder. One line per currency.
        let rev = try Fixtures.decode(Source.self, """
        {
          "id": "src-revolut", "kind": "bank", "bank": "revolut", "name": "Revolut",
          "accounts": [
            {"id": "a1", "name": "Holder", "iban_last4": "4735", "currency": "HUF"},
            {"id": "a2", "name": "Holder", "iban_last4": "4735", "currency": "USD"},
            {"id": "a3", "name": "Holder", "iban_last4": "", "currency": "HUF"},
            {"id": "a4", "name": "Holder", "iban_last4": "", "currency": "HUF"}
          ],
          "status": "active", "valid_until": null, "connected_at": null, "last_synced_at": null
        }
        """)
        #expect(rev.accountLines.map(\.title) == ["HUF account", "USD account"])
        #expect(rev.accountLines.map(\.count) == [3, 1] && rev.accountLines.first?.ibanLast4 == "4735")
        #expect(rev.accountsSummary == "4 accounts · HUF, USD")

        // Differently named accounts keep their names, with the currency when the bank sent it.
        let ing = Source(
            id: "s", kind: "bank", bank: "ing", name: "ING",
            accounts: [
                SourceAccount(id: "a", name: "Current", ibanLast4: "1111", currency: "EUR"),
                SourceAccount(id: "b", name: "Savings", ibanLast4: "2222"),
            ],
            status: .active, validUntil: nil, connectedAt: nil, lastSyncedAt: nil
        )
        #expect(ing.accountLines.map(\.title) == ["Current · EUR", "Savings"])

        let start = try Fixtures.decode(ConnectStart.self, """
        {"session_id": "sess-1", "auth_url": "http://127.0.0.1:8000/mock-bank/consent?session=sess-1"}
        """)
        #expect(start.sessionId == "sess-1" && start.authUrl.hasSuffix("session=sess-1"))
    }

    @Test func settingsAndPatchEncoding() throws {
        let s = try Fixtures.decode(Settings.self, """
        {"frequency": "weekly", "paused": false, "lock_screen_amounts": false, "tone": "warm"}
        """)
        #expect(s == .defaults)

        let body = String(decoding: try JSONEncoder().encode(SettingsPatch(lockScreenAmounts: true)), as: UTF8.self)
        #expect(body == #"{"lock_screen_amounts":true}"#)
        let watcher = String(decoding: try JSONEncoder().encode(WatcherPatch(state: .paused)), as: UTF8.self)
        #expect(watcher == #"{"state":"paused"}"#)
    }

    @Test func inboxItemCarriesProposalId() throws {
        let item = try Fixtures.decode(InboxItem.self, """
        {"id": "i1", "user_id": "alice", "kind": "notification", "title": "Storytel renews Friday",
         "body": "Want the cancel steps?", "template": "alert", "created_at": "2026-12-05T09:00:00+00:00",
         "wake_id": null, "status": "new", "data": {"proposal_id": "p-1"}}
        """)
        #expect(item.proposalId == "p-1")
    }
}
