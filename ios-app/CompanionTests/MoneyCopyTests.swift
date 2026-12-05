import Foundation
import Testing
@testable import Companion

private func point(_ date: String, _ balance: Double, projected: Bool) -> RunwayPoint {
    RunwayPoint(date: date, balance: balance, projected: projected, low: nil, high: nil, event: nil)
}

private func runway(end: Double? = 540_250, payday: String? = "2026-12-10", bills: Int = 2) -> RunwaySeries {
    RunwaySeries(
        currency: "HUF", currentBalance: 718_321.4, safeToSpend: nil, low: nil, high: nil, payday: payday,
        daysToPayday: payday == nil ? nil : 5,
        history: [point("2026-12-04", 720_000, projected: false), point("2026-12-05", 718_321.4, projected: false)],
        projection: end.map { [point(payday ?? "2026-12-19", $0, projected: true)] } ?? [],
        upcomingBills: (0..<bills).map { UpcomingBill(date: "2026-12-0\($0 + 6)", counterparty: "Bill \($0)", amount: 9_200) }
    )
}

private func glance(safe: Double? = nil, paused: Bool = false) -> Glance {
    Glance(
        safeToSpend: safe, low: nil, high: nil, currency: "HUF", payday: "2026-12-10", daysToPayday: safe == nil ? nil : 5,
        computedAt: nil, mood: .calm, headline: "", openProposals: 0, topProposal: nil, paused: paused
    )
}

struct MoneyCopyTests {
    @Test func theCardAlwaysLeadsWithANumber() {
        let forecast = MoneyCopy.headline(glance(safe: 412_000), runway: runway())
        #expect(forecast?.label == "Safe to spend until payday" && forecast?.amount == "about 412\u{00A0}000\u{00A0}Ft")
        // Before the forecast helper is on: today's balance, not an unlabelled chart.
        let balance = MoneyCopy.headline(glance(), runway: runway())
        #expect(balance == MoneyCopy.Headline(label: "In your accounts today", amount: "718\u{00A0}321\u{00A0}Ft", detail: "5 days to payday"))
        #expect(MoneyCopy.headline(glance(), runway: nil) == nil)
        #expect(MoneyCopy.headline(glance(paused: true), runway: runway()) == nil)
    }

    @Test func theTakeawaySaysWhereTheLineIsHeading() {
        #expect(MoneyCopy.takeaway(runway()) == "About 540\u{00A0}250\u{00A0}Ft left by payday on 10 Dec, after 2 bills.")
        #expect(MoneyCopy.takeaway(runway(bills: 1)) == "About 540\u{00A0}250\u{00A0}Ft left by payday on 10 Dec, after 1 bill.")
        #expect(MoneyCopy.takeaway(runway(payday: nil, bills: 0)) == "About 540\u{00A0}250\u{00A0}Ft left in two weeks.")
        #expect(MoneyCopy.takeaway(runway(end: -12_300.5)) == "At your usual pace you'd be about 12\u{00A0}301\u{00A0}Ft short by payday on 10 Dec, after 2 bills.")
        #expect(MoneyCopy.takeaway(runway(end: nil)) == "2 bills coming up: 18\u{00A0}400\u{00A0}Ft.")
        #expect(MoneyCopy.takeaway(runway(end: nil, bills: 0)) == nil)
    }

    @Test func theChartEndsAreLabelled() {
        let ends = MoneyCopy.ends(runway())
        #expect(ends.start == "Today · 718\u{00A0}321\u{00A0}Ft")
        #expect(ends.end == "10 Dec · ≈ 540\u{00A0}250\u{00A0}Ft")
        #expect(MoneyCopy.ends(runway(end: nil)).end == nil)
    }
}
