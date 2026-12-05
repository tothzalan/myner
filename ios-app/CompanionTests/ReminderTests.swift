import Foundation
import Testing
@testable import Companion

@Suite struct ReminderTests {
    private func reminder(_ id: String, _ fireAt: String, zone: String = "Europe/Budapest") -> Reminder {
        Reminder(id: id, title: "Cancel Netflix today", body: "It renews tomorrow.", fireAt: fireAt, timezone: zone)
    }

    private let now = ISO8601.parse("2026-12-05T10:00:00+00:00")!

    @Test func decodesTheServerShape() throws {
        let json = #"[{"id":"r1","title":"Cancel Netflix today","body":"It renews tomorrow.","fire_at":"2026-12-17T09:00:00+01:00","timezone":"Europe/Budapest","because":"You asked me in chat.","watcher_id":null,"status":"scheduled","created_at":"2026-12-05T10:12:00+00:00"}]"#
        let list = try APIClient.decoder.decode([Reminder].self, from: Data(json.utf8))
        #expect(list.first?.because == "You asked me in chat.")
        #expect(list.first?.date == ISO8601.parse("2026-12-17T08:00:00+00:00"))
    }

    @Test func schedulesNewFutureOnesAndDropsWhatTheServerNoLongerLists() {
        let server = [
            reminder("past", "2026-12-04T09:00:00+01:00"),  // already shown: left alone
            reminder("kept", "2026-12-17T09:00:00+01:00"),
            reminder("new", "2026-12-18T18:30:00+01:00"),
        ]
        let pending: Set<String> = ["reminder-kept", "reminder-cancelled", "01JFNUDGE"]
        let plan = ReminderSync.plan(server: server, pending: pending, now: now)
        #expect(plan.add.map(\.id) == ["new"])
        #expect(plan.remove == ["reminder-cancelled"])  // other notifications are not touched
        #expect(ReminderSync.plan(server: server, pending: ["reminder-kept", "reminder-new"], now: now).isEmpty)
    }

    @Test func triggerFiresAtTheWallClockTimeOfItsZone() throws {
        let comps = try #require(ReminderSync.components(reminder("r", "2026-12-17T09:00:00+01:00")))
        #expect(comps.hour == 9 && comps.minute == 0 && comps.day == 17 && comps.month == 12)
        #expect(comps.timeZone?.identifier == "Europe/Budapest")
        #expect(ReminderSync.components(reminder("bad", "the 18th")) == nil)
    }

    @Test func showsTheTimeWhereThePhoneIs() {
        let r = reminder("r", "2026-12-17T09:00:00+01:00")
        #expect(ReminderCopy.when(r, zone: TimeZone(identifier: "Europe/Budapest")!) == "Thu 17 Dec · 09:00")
        #expect(ReminderCopy.when(r, zone: TimeZone(identifier: "Europe/London")!) == "Thu 17 Dec · 08:00")
    }

    @Test func timezoneTravelsInTheSettingsPatch() throws {
        let data = try JSONEncoder().encode(SettingsPatch(timezone: "Europe/Budapest"))
        #expect(String(decoding: data, as: UTF8.self) == #"{"timezone":"Europe\/Budapest"}"#)
    }
}
