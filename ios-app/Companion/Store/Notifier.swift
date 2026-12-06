import Foundation
import UserNotifications

/// Local notifications stand in for APNs while running locally. A plain nudge carries the inbox item
/// id and the three feedback actions. A notification about a proposal (`data.proposal_id`) gets the
/// three decisions instead, with the proposal's own action label on the yes button, so it can be
/// answered without opening the app.
@MainActor
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let nudgeCategory = "otis.nudge"
    static let proposalCategoryPrefix = "otis.proposal."

    var onFeedback: ((String, Feedback) -> Void)?
    var onDecision: ((_ proposalId: String, _ itemId: String, Decision) -> Void)?
    /// The notification itself was tapped: open that card.
    var onOpenProposal: ((_ proposalId: String, _ itemId: String) -> Void)?

    private var categories: [String: UNNotificationCategory] = [:]

    override init() {
        super.init()
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let done = UNNotificationAction(identifier: Feedback.opened.rawValue, title: "Done", options: [])
        let later = UNNotificationAction(identifier: Feedback.dismissed.rawValue, title: "Not now", options: [])
        let fewer = UNNotificationAction(identifier: Feedback.muted.rawValue, title: "Fewer tips like this", options: [.destructive])
        register(UNNotificationCategory(identifier: Self.nudgeCategory, actions: [done, later, fewer], intentIdentifiers: []))
    }

    func requestPermission() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
    }

    /// - Parameters:
    ///   - proposal: the open proposal the item is about, when known (for the yes label).
    ///   - showAmounts: the user's "Show amounts on the Lock Screen" setting.
    func show(_ item: InboxItem, proposal: Proposal?, showAmounts: Bool) async {
        let text = Redaction.notification(title: item.title, body: item.body, showAmounts: showAmounts)
        let content = UNMutableNotificationContent()
        content.title = text.title
        content.body = text.body
        content.sound = .default
        var info: [String: String] = ["item_id": item.id]
        if let pid = item.proposalId {
            info["proposal_id"] = pid
            content.categoryIdentifier = proposalCategory(approveLabel: DecisionCopy.label(.approve, proposal: proposal))
        } else {
            content.categoryIdentifier = Self.nudgeCategory
        }
        content.userInfo = info
        let req = UNNotificationRequest(identifier: item.id, content: content, trigger: nil)
        try? await UNUserNotificationCenter.current().add(req)
    }

    // MARK: Reminders (scheduled on the phone, so they fire even offline)

    /// Applies a sync plan against the phone's pending requests. Returns how many were scheduled.
    @discardableResult
    func syncReminders(_ server: [Reminder], showAmounts: Bool, now: Date = .now) async -> Int {
        let center = UNUserNotificationCenter.current()
        let pending = Set(await center.pendingNotificationRequests().map(\.identifier))
        let plan = ReminderSync.plan(server: server, pending: pending, now: now)
        if !plan.remove.isEmpty { center.removePendingNotificationRequests(withIdentifiers: plan.remove) }
        var added = 0
        for r in plan.add {
            guard let comps = ReminderSync.components(r) else { continue }
            let text = Redaction.notification(title: r.title, body: r.body, showAmounts: showAmounts)
            let content = UNMutableNotificationContent()
            content.title = text.title
            content.body = text.body
            content.sound = .default
            content.userInfo = ["reminder_id": r.id]
            let trigger = UNCalendarNotificationTrigger(dateMatching: comps, repeats: false)
            let req = UNNotificationRequest(identifier: ReminderSync.identifier(r.id), content: content, trigger: trigger)
            if (try? await center.add(req)) != nil { added += 1 }
        }
        return added
    }

    func removeReminder(_ id: String) {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [ReminderSync.identifier(id)])
    }

    /// Categories are fixed per label, so each distinct yes label gets its own category.
    private func proposalCategory(approveLabel: String) -> String {
        let id = Self.proposalCategoryPrefix + approveLabel
        if categories[id] == nil {
            let yes = UNNotificationAction(identifier: Decision.approve.rawValue, title: approveLabel, options: [])
            let later = UNNotificationAction(identifier: Decision.notNow.rawValue, title: DecisionCopy.label(.notNow, proposal: nil), options: [])
            let fewer = UNNotificationAction(
                identifier: Decision.never.rawValue, title: DecisionCopy.label(.never, proposal: nil), options: [.destructive]
            )
            register(UNNotificationCategory(identifier: id, actions: [yes, later, fewer], intentIdentifiers: []))
        }
        return id
    }

    private func register(_ category: UNNotificationCategory) {
        categories[category.identifier] = category
        UNUserNotificationCenter.current().setNotificationCategories(Set(categories.values))
    }

    // Show banners while the app is open too, so the nudge is visible during a demo.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .list]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        let info = response.notification.request.content.userInfo
        guard let itemId = info["item_id"] as? String else { return }
        let actionId = response.actionIdentifier
        let proposalId = info["proposal_id"] as? String
        await MainActor.run {
            if let proposalId {
                if let decision = Decision(rawValue: actionId) {
                    self.onDecision?(proposalId, itemId, decision)
                } else if actionId == UNNotificationDefaultActionIdentifier {
                    // Tapping the notification itself opens the card it is about.
                    self.onOpenProposal?(proposalId, itemId)
                }
            } else {
                self.onFeedback?(itemId, Feedback(rawValue: actionId) ?? .opened)
            }
        }
    }
}
