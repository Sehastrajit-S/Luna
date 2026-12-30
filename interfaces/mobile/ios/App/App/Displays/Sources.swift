import EventKit
import Foundation
import Security

/// The iPhone's own calendars. Nothing is changed in them, and nothing leaves the phone except the alert text sent to the display.
final class PhoneCalendar {
    private let store = EKEventStore()
    var allowed: Bool { EKEventStore.authorizationStatus(for: .event) == .fullAccess }
    var undecided: Bool { EKEventStore.authorizationStatus(for: .event) == .notDetermined }
    func request() async { _ = try? await store.requestFullAccessToEvents() }

    /// Timed events from now to the end of tomorrow, or nil without permission.
    func meetings(now: Date = Date()) -> [Meeting]? {
        guard allowed else { return nil }
        let end = Calendar.current.date(byAdding: .day, value: 2, to: Calendar.current.startOfDay(for: now))!
        return store.events(matching: store.predicateForEvents(withStart: now, end: end, calendars: nil))
            .filter { e in !e.isAllDay && e.status != .canceled && e.startDate > now.addingTimeInterval(-60)
                && e.attendees?.first(where: \.isCurrentUser)?.participantStatus != .declined }
            .map { Meeting(id: $0.eventIdentifier ?? $0.title ?? "", title: LunaClient.ascii($0.title ?? "Event", 60), start: $0.startDate,
                           place: LunaClient.ascii($0.location?.components(separatedBy: .newlines).first ?? "", 40)) }
            .sorted { $0.start < $1.start }
    }
}

/// Luna's access token, kept in this iPhone's Keychain. Readable after the first unlock, so alerts work while locked.
enum Secret {
    private static func query(_ name: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword, kSecAttrService: "LunaDisplay", kSecAttrAccount: name]
    }
    static func get(_ name: String) -> String {
        var q = query(name), out: CFTypeRef?
        q[kSecReturnData] = true
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return "" }
        return String(decoding: d, as: UTF8.self)
    }
    static func set(_ name: String, _ value: String) {
        SecItemDelete(query(name) as CFDictionary)
        guard !value.isEmpty else { return }
        var q = query(name)
        q[kSecValueData] = Data(value.utf8)
        q[kSecAttrAccessible] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }
}
