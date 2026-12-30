import Foundation

struct TodayPage: Codable {
    var t = "today"
    var now = 0  // seconds since local midnight; the display keeps its own clock from here
    var h24 = false
    var greeting = ""
    var date = ""
    var temp: Int?
    var cond = ""
    var next: String?
    var mail = 0
}

/// Shown in the app only.
struct ServerStats {
    var cpu: Double?, mem: Double?, disk: Double?, temp: Double?
    var healthy: [String: Bool]?  // each app on the server
    var net: String?, apps: String?, ts: String?, pc: String?
}

struct TaskItem: Codable, Identifiable {
    var i: Int, s: String
    var id: Int { i }
}

/// The running job. An empty name means there isn't one.
struct JobPage: Codable {
    var t = "job"
    var s = ""
    var p = -1
    var from = ""   // the plugin it came from
}

/// The timer. An empty kind means it's off.
struct FocusPage: Codable {
    var t = "focus"
    var k = ""      // "work" or "break"
    var left = 0    // seconds
    var of = 0
    var mins = 25   // length of the next focus session
}

struct TasksPage: Codable {
    var t = "tasks"
    var n = 0
    var items: [TaskItem] = []
}

/// `n` identifies the question, `a` is the reply so far.
struct LunaPage: Codable {
    var t = "luna"
    var n: Int
    var q: String
    var a: String
}

struct AwayPage: Codable {
    var t = "away"
    var mode = ""  // "", "out" or "sleep"
    var pc = false
    var secs = 0
    var say = ""
}

enum ChatEvent { case conversation(Int), delta(String), full(String), needsApproval, failed(String) }

/// Reads the HUD, tasks and away state, completes tasks, and sends chat messages (away mode is one). Nothing else.
struct LunaClient {
    let base: URL
    typealias JSON = [String: Any]

    private static func request(_ url: URL) -> URLRequest {
        var r = URLRequest(url: url)
        let token = Secret.get("lunaToken")
        if !token.isEmpty { r.setValue(token, forHTTPHeaderField: "X-Luna-Token") }
        return r
    }

    private func get(_ path: String) async throws -> JSON {
        var request = Self.request( base.appendingPathComponent(path))
        request.timeoutInterval = 12
        request.cachePolicy = .reloadIgnoringLocalCacheData
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200,
              let json = try JSONSerialization.jsonObject(with: data) as? JSON
        else { throw URLError(.badServerResponse) }
        return json
    }

    /// Every plugin that offers a card, with what it shows now for the ones that are connected.
    func cards() async throws -> [PluginCard] {
        let (data, response) = try await URLSession.shared.data(for: Self.request(base.appendingPathComponent("api/plugins")))
        guard (response as? HTTPURLResponse)?.statusCode == 200, let all = try JSONSerialization.jsonObject(with: data) as? [JSON] else { throw URLError(.badServerResponse) }
        var cards: [PluginCard] = []
        for p in all where p["card"] as? Bool == true {
            guard let id = p["id"] as? String else { continue }
            var card = PluginCard(id: id, name: p["name"] as? String ?? id, connected: p["connected"] as? Bool ?? false)
            if card.connected {
                do {
                    let j = try await get("api/plugins/\(id)/card")
                    card.title = j["title"] as? String ?? ""
                    card.items = (j["items"] as? [JSON] ?? []).compactMap { Self.item($0, from: id) }
                } catch { card.error = "Couldn't load \(card.name)" }
            }
            cards.append(card)
        }
        return cards
    }

    private static func item(_ j: JSON, from plugin: String) -> Job? {
        guard let id = j["id"] as? String else { return nil }
        let status = j["status"] as? String ?? ""
        return Job(id: plugin + ":" + id, name: ascii(j["title"] as? String ?? "", 50), status: ["running": "in_progress", "done": "completed"][status] ?? status,
                   percent: num(j["percent"]).map { Int($0) }, minutes: num(j["minutes"]).map { Int($0) })
    }

    func today() async throws -> TodayPage {
        let j = try await get("api/hud/glance")
        var p = TodayPage()
        let c = Calendar.current.dateComponents([.hour, .minute, .second], from: Date())
        p.now = (c.hour ?? 0) * 3600 + (c.minute ?? 0) * 60 + (c.second ?? 0)
        p.h24 = !(DateFormatter.dateFormat(fromTemplate: "j", options: 0, locale: .current) ?? "a").contains("a")
        p.date = Self.ascii(Date().formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day()), 20)
        p.greeting = Self.ascii(j["greeting"] as? String ?? "Hello", 40)
        if let w = j["weather"] as? JSON {
            p.temp = Self.num(w["temp_f"]).map { Int($0) }
            p.cond = Self.ascii(w["condition"] as? String ?? "", 40)
        }
        p.next = Self.label(j["next_event"])
        p.mail = Self.num((j["mail"] as? JSON)?["count"]).map(Int.init) ?? 0
        return p
    }

    func server() async throws -> ServerStats {
        let j = try await get("api/hud/systems")
        let s = j["server"] as? JSON ?? [:]
        func ratio(_ v: Any?) -> String? {
            guard let d = v as? JSON, let on = Self.num(d["online"]), let total = Self.num(d["total"]) else { return nil }
            return "\(Int(on)) of \(Int(total))"
        }
        let items = (s["containers"] as? JSON)?["items"] as? [JSON] ?? []
        let healthy = Dictionary(items.compactMap { c -> (String, Bool)? in
            guard let name = c["name"] as? String, let state = c["state"] as? String else { return nil }
            return (Self.ascii(name, 40), state == "running" && c["health"] as? String != "unhealthy")
        }, uniquingKeysWith: { $0 && $1 })
        return ServerStats(cpu: Self.num(s["cpu"]), mem: Self.num(s["mem"]),
                          disk: Self.num(s["disk"]), temp: Self.num(s["temp_c"]),
                          healthy: healthy.isEmpty ? nil : healthy,
                          net: (s["internet"] as? String).map { Self.ascii($0, 20) },
                          apps: ratio(s["apps"]), ts: ratio(s["tailscale"]),
                          pc: ((j["pc"] as? JSON)?["state"] as? String).map { Self.ascii($0, 30) })
    }

    func tasks() async throws -> (open: [LunaTask], doneToday: Int) {
        let all = try await get("api/tasks")["tasks"] as? [JSON] ?? []
        let open = all.compactMap { t -> LunaTask? in
            guard t["completed"] as? Bool != true, let id = Self.num(t["id"]), let title = t["title"] as? String else { return nil }
            return LunaTask(id: Int(id), title: Self.ascii(title, 60), due: Self.date(t["due_date"]))
        }
        return (open, all.filter { Self.date($0["completed_at"]).map(Calendar.current.isDateInToday) ?? false }.count)
    }

    /// Luna's away mode ("", "out", "sleep"), whether the PC is reporting, and whether it's on a call or full screen.
    func away() async throws -> (mode: String, pc: Bool, busy: Bool) {
        async let moment = get("api/vision/moment")
        async let pc = get("api/vision/pc")
        guard let facts = try await moment["facts"] as? JSON else { throw URLError(.cannotParseResponse) }
        let p = try await pc, on = p["reporting"] as? Bool ?? false
        return (facts["mode"] as? String ?? "", on, on && (p["call"] as? Bool == true || p["full_screen"] as? Bool == true))
    }

    /// Asks Luna Desk to open the setup saved on the PC. Returns nil when it started, or why it didn't.
    func openWorkSetup() async throws -> String? {
        var r = Self.request( base.appendingPathComponent("api/vision/pc/command"))
        r.httpMethod = "POST"
        r.timeoutInterval = 20
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = Data(#"{"text":"put work setup on the main screen"}"#.utf8)
        let (data, response) = try await URLSession.shared.data(for: r)
        guard (response as? HTTPURLResponse)?.statusCode == 200,
              let said = (try JSONSerialization.jsonObject(with: data) as? JSON)?["said"] as? String else { throw URLError(.badServerResponse) }
        if said.hasPrefix("I can't reach") { return "Your PC isn't connected" }
        if said.contains("no work setup") { return "Save a work setup on your PC first" }
        return said.hasPrefix("I couldn't") ? "Your PC couldn't open the setup" : nil
    }

    /// Away mode is driven by set phrases that Luna answers without the language model.
    func say(_ phrase: String) async throws -> String {
        var reply = ""
        try await ask(phrase, conversation: nil, temporary: true) { event in
            switch event {
            case .delta(let s): reply += s
            case .full(let s): if reply.isEmpty { reply = s }
            default: break
            }
        }
        return reply
    }

    func complete(task id: Int) async throws { try await patch(task: id, ["completed": true]) }
    func move(task id: Int, to date: Date) async throws { try await patch(task: id, ["due_date": date.formatted(.iso8601)]) }

    private func patch(task id: Int, _ body: JSON) async throws {
        var r = Self.request( base.appendingPathComponent("api/tasks/\(id)"))
        r.httpMethod = "PATCH"
        r.timeoutInterval = 12
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (_, response) = try await URLSession.shared.data(for: r)
        guard let code = (response as? HTTPURLResponse)?.statusCode, (200..<300).contains(code)
        else { throw URLError(.badServerResponse) }
    }

    func ask(_ message: String, conversation: Int?, temporary: Bool = false,
             onEvent: @MainActor (ChatEvent) -> Void) async throws {
        var body: JSON = ["message": message, "temporary": temporary]
        if let conversation { body["conversation_id"] = conversation }
        var r = Self.request( base.appendingPathComponent("api/chat/stream"))
        r.httpMethod = "POST"
        r.timeoutInterval = 120
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (bytes, response) = try await URLSession.shared.bytes(for: r)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        for try await line in bytes.lines {
            guard line.hasPrefix("data:"),
                  let j = try? JSONSerialization.jsonObject(with: Data(line.dropFirst(5).utf8)) as? JSON,
                  let type = j["type"] as? String else { continue }
            let content = j["content"] as? String ?? ""
            switch type {
            case "meta": if let id = Self.num(j["conversation_id"]) { await onEvent(.conversation(Int(id))) }
            case "message_delta": await onEvent(.delta(content))
            case "message_part": await onEvent(.full(content))
            case "error": await onEvent(.failed(content.isEmpty ? j["message"] as? String ?? "Luna had an error" : content))
            case "done": return
            default: if type.contains("confirm") { await onEvent(.needsApproval) }
            }
        }
    }

    /// Server times, with or without fractions of a second.
    static func date(_ v: Any?) -> Date? {
        guard let s = v as? String else { return nil }
        return try? Date(s.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression), strategy: .iso8601)
    }
    static func num(_ v: Any?) -> Double? { (v as? NSNumber)?.doubleValue }
    static func ascii(_ s: String, _ limit: Int) -> String { String(s.ascii.prefix(limit)) }
    static func label(_ v: Any?) -> String? {
        if let s = v as? String { return ascii(s, 60) }
        guard let d = v as? JSON else { return nil }
        let title = ["title", "summary", "name", "text"].lazy.compactMap { d[$0] as? String }.first
        return title.map { ascii($0, 60) }
    }
}

extension String {
    /// The display's built-in fonts only cover ASCII.
    var ascii: String {
        let latin = applyingTransform(.toLatin, reverse: false)?.applyingTransform(.stripDiacritics, reverse: false) ?? self
        let plain = latin.replacingOccurrences(of: "\u{202F}", with: " ").replacingOccurrences(of: "\u{2019}", with: "'")
        return String(String.UnicodeScalarView(plain.unicodeScalars.filter { (32...126).contains($0.value) }))
            .trimmingCharacters(in: .whitespaces)
    }
}
