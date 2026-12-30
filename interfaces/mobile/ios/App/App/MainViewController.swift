import Capacitor
import UIKit

/// Luna's page, plus the parts only the iPhone can do.
class MainViewController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(DisplaysPlugin())
    }
}

/// Behind the Displays app in Luna's Apps page (renderer/apps/displays): the page draws, this talks to the display.
@objc(DisplaysPlugin)
final class DisplaysPlugin: CAPPlugin, CAPBridgedPlugin {
    let identifier = "DisplaysPlugin"
    let jsName = "Displays"
    let pluginMethods: [CAPPluginMethod] = ["state", "configure", "start", "get", "set", "act"].map { CAPPluginMethod(name: $0, returnType: CAPPluginReturnPromise) }
    private static let switches = ["alertMeetings", "alertServer", "alertJobs", "alertMorning", "alertEvening"]
    private static let numbers = ["morningAt": 0...1439, "eveningAt": 0...1439, "focusMinutes": 5...120]

    /// The server this phone already knows, so nobody types it twice.
    @objc func state(_ call: CAPPluginCall) {
        call.resolve(["server": UserDefaults.standard.string(forKey: "server") ?? Bridge.defaultServer])
    }

    /// The page tells the display code which server to use.
    @objc func configure(_ call: CAPPluginCall) {
        guard let server = call.getString("server"), !server.isEmpty else { return call.reject("No server") }
        UserDefaults.standard.set(server, forKey: "server")
        Secret.set("lunaToken", call.getString("token") ?? "")
        call.resolve()
    }

    /// Turns Bluetooth on, which asks for permission the first time. From then on it connects by itself.
    @objc func start(_ call: CAPPluginCall) {
        UserDefaults.standard.set(true, forKey: Bridge.enabledKey)
        Task { @MainActor in _ = Bridge.shared; call.resolve(self.snapshot()) }
    }

    @objc func get(_ call: CAPPluginCall) {
        Task { @MainActor in call.resolve(self.snapshot()) }
    }

    @objc func set(_ call: CAPPluginCall) {
        let d = UserDefaults.standard
        for k in Self.switches { if let v = call.getBool(k) { d.set(v, forKey: k) } }
        for (k, range) in Self.numbers { if let v = call.getInt(k), range.contains(v) { d.set(v, forKey: k) } }
        Task { @MainActor in
            if let l = call.getObject("layout"), let data = try? JSONSerialization.data(withJSONObject: l) {
                guard let layout = try? JSONDecoder().decode(DisplayLayout.self, from: data) else { return call.reject("That layout can't be used") }
                if Bridge.isEnabled { Bridge.shared.setLayout(layout) } else { layout.checked().save() }
            }
            call.resolve(self.snapshot())
        }
    }

    @objc func act(_ call: CAPPluginCall) {
        let action = call.getString("action") ?? "", value = call.getString("value") ?? ""
        Task { @MainActor in
            guard Bridge.isEnabled else { return call.reject("No display yet") }
            let b = Bridge.shared
            switch action {
            case "refresh": await b.refresh()
            case "work" where ["start", "timer", "more", "stop"].contains(value): await b.work(value)
            case "away" where ["out", "sleep", "back"].contains(value): await b.changeAway(value)
            case "alert": if let a = b.alert { await b.answerAlert(a.id, yes: value == "yes") }
            case "forget": b.forgetDisplay()
            case "calendar":
                if b.phoneCalendar.undecided { await b.phoneCalendar.request(); await b.refresh() }
                else if let url = URL(string: UIApplication.openSettingsURLString) { await UIApplication.shared.open(url) }
            default: return call.reject("Unknown action")
            }
            call.resolve(self.snapshot())
        }
    }

    @MainActor private func snapshot() -> [String: Any] {
        let d = UserDefaults.standard
        guard Bridge.isEnabled else { return ["enabled": false] }
        let b = Bridge.shared
        var out: [String: Any] = ["enabled": true, "connected": b.connected, "link": b.link, "error": b.lunaError ?? "", "note": b.workNote,
                                  "calendar": b.phoneCalendar.allowed ? "allowed" : b.phoneCalendar.undecided ? "ask" : "denied",
                                  "tasks": b.tasks.prefix(5).map(\.s), "job": b.job?.name ?? "", "jobPercent": b.job?.percent ?? -1]
        if let sent = b.lastSent { out["lastSent"] = sent.timeIntervalSince1970 * 1000 }
        if let data = try? JSONEncoder().encode(b.layout), let l = try? JSONSerialization.jsonObject(with: data) { out["layout"] = l }
        var options: [String: Any] = [:]
        for k in Self.switches { options[k] = d.bool(forKey: k) }
        for k in Self.numbers.keys { options[k] = d.integer(forKey: k) }
        out["options"] = options
        out["today"] = ["date": b.today?.date ?? "", "temp": b.today?.temp.map { "\($0)\u{B0}" } ?? "", "next": b.today?.next ?? ""]
        if let f = b.focus { out["focus"] = ["kind": f.kind, "left": f.left, "of": f.total] as [String: Any] }
        if let a = b.away { out["away"] = ["mode": a.mode, "pc": a.pc, "secs": a.secs, "say": a.say, "busy": b.switchingAway] as [String: Any] }
        if let a = b.alert { out["alert"] = ["title": a.s, "text": a.b, "no": a.x, "yes": a.y ?? "", "warn": a.k == "warn"] as [String: Any] }
        out["cards"] = b.cards.map { c in
            ["id": c.id, "name": c.name, "connected": c.connected, "error": c.error, "title": c.message.s, "rows": c.message.rows.map { ["s": $0.s, "v": $0.v, "p": $0.p ?? -1] as [String: Any] }] as [String: Any]
        }
        return out
    }
}
