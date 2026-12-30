import Foundation

/// What the display shows and how it looks. The Displays page edits it, and the display keeps a copy.
struct DisplayLayout: Codable, Equatable {
    var pages = ["tasks", "home", "work", "luna", "away"]   // left to right; "card:<plugin>" for a plugin's page
    var home = ["focus", "job", "event", "tasks"]           // what Home's card prefers, in order
    var accent = 0xC4B5FD
    var bright = 100
    var clock = "dots"       // or "plain"
    var hours = "auto"       // "12", "24"
    var date = true
    var weather = true

    static let builtIn = ["tasks", "home", "work", "luna", "away"]
    static let homeItems = ["focus", "job", "event", "tasks"]
    private static let key = "displayLayout"

    static var saved: DisplayLayout {
        UserDefaults.standard.data(forKey: key).flatMap { try? JSONDecoder().decode(DisplayLayout.self, from: $0) } ?? DisplayLayout()
    }

    func save() { UserDefaults.standard.set(try? JSONEncoder().encode(self), forKey: Self.key) }

    /// Only known pages, once each, at most three plugin pages (the display has room for three), and always Home.
    func checked() -> DisplayLayout {
        var l = self, seen = Set<String>(), cards = 0
        l.pages = pages.filter { id in
            guard seen.insert(id).inserted else { return false }
            if Self.builtIn.contains(id) { return true }
            guard id.range(of: "^card:[a-z][a-z0-9-]{0,30}$", options: .regularExpression) != nil, cards < 3 else { return false }
            cards += 1
            return true
        }
        if !l.pages.contains("home") { l.pages.insert("home", at: 0) }
        seen = []
        l.home = home.filter { Self.homeItems.contains($0) && seen.insert($0).inserted }
        l.accent = min(max(accent, 0), 0xFFFFFF)
        l.bright = min(max(bright, 5), 100)
        if clock != "plain" { l.clock = "dots" }
        if !["12", "24"].contains(hours) { l.hours = "auto" }
        return l
    }

    var message: LayoutMessage { LayoutMessage(pages: pages, home: home, accent: accent, bright: bright, clock: clock) }
}

struct LayoutMessage: Encodable {
    let t = "layout"
    let pages: [String], home: [String], accent: Int, bright: Int, clock: String
}

/// A live list from any Luna plugin that offers one (`Plugin.card` on the server).
struct PluginCard: Equatable {
    var id: String, name: String, connected: Bool
    var title = ""
    var items: [Job] = []
    var error = ""

    /// The page as the display shows it.
    var message: CardMessage {
        CardMessage(id: id, s: LunaClient.ascii(title.isEmpty ? name : title, 30), rows: items.prefix(8).map { j in
            let took = j.minutes.map(AlertRules.span)
            let value: String
            switch j.status {
            case "in_progress": value = j.percent.map { "\($0)%" } ?? took ?? "Running"
            case "queued": value = "Queued"
            case "completed": value = "Done" + (took.map { ", " + $0 } ?? "")
            case "failed": value = "Failed"
            case "stopped": value = "Stopped"
            default: value = ""
            }
            return .init(s: LunaClient.ascii(j.name, 48), v: value, p: j.status == "in_progress" ? j.percent : nil)
        })
    }
}

struct CardMessage: Encodable {
    struct Row: Encodable { let s: String, v: String, p: Int? }
    let t = "card"
    let id: String, s: String, rows: [Row]
}
