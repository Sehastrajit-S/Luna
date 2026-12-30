import Foundation

/// One alert, in the form the display expects. `y` is the optional second button.
struct Alert: Codable, Equatable {
    var t = "alert"
    var id: String
    var k = ""
    var s: String
    var b: String
    var x = "OK"
    var y: String?
    var urgent = false          // may interrupt a call or a full-screen app
    var expires = Date.distantFuture

    enum CodingKeys: String, CodingKey { case t, id, k, s, b, x, y }  // what goes to the display
    init(id: String, warn: Bool = false, title: String, lines: [String], x: String = "OK", y: String? = nil,
         urgent: Bool = false, expires: Date) {
        self.id = id; k = warn ? "warn" : ""; s = title; b = lines.joined(separator: "\n")
        self.x = x; self.y = y; self.urgent = urgent; self.expires = expires
    }
}

struct Meeting { var id: String, title: String, start: Date, place = "" }
struct LunaTask { var id: Int, title: String, due: Date? }
struct Job: Equatable { var id: String, name: String, status: String, percent: Int?, minutes: Int? }

/// Everything the rules look at. nil means "couldn't be read", which never counts as a change.
struct Snapshot {
    var now = Date()
    var mode = ""                      // Luna's away mode
    var busy = false                   // on a call or in a full-screen app
    var meetings: [Meeting]?
    var disk: Double?
    var apps: [String: Bool]?          // server app name -> healthy
    var jobs: [Job]?
    var tasks: [LunaTask]?
    var doneToday = 0
    var weather = ""
}

struct AlertOptions {
    var meetings = true, server = true, jobs = true, morning = true, evening = true
    var morningAt = 8 * 60, eveningAt = 21 * 60   // minutes after midnight
}

/// Decides what deserves an alert and when to show it. Shows one at a time.
final class AlertRules {
    private(set) var active: Alert?
    private(set) var waiting: [Alert] = []
    private let store: UserDefaults
    private var calendar = Calendar.current
    private var suspects: [String: Date] = [:]
    private var lastMode: String?

    init(store: UserDefaults = .standard) { self.store = store }

    func update(_ c: Snapshot, _ o: AlertOptions) {
        if o.meetings { meetings(c) }
        if o.server { server(c) }
        if o.jobs { jobs(c) }
        routine(c, o)
        waiting.removeAll { $0.expires <= c.now }
        if let a = active, a.expires <= c.now { active = nil }
        if active == nil, c.mode.isEmpty, let i = waiting.firstIndex(where: { $0.urgent || !c.busy }) { active = waiting.remove(at: i) }
        lastMode = c.mode
    }

    /// Adds an alert that something other than the rules raised, such as the focus timer.
    func post(_ a: Alert) {
        add(a)
        if active == nil { active = waiting.removeFirst() }
    }

    /// Returns the alert that was answered, or nil if it's no longer the one showing.
    func answer(_ id: String, yes: Bool, now: Date = Date()) -> Alert? {
        guard let a = active, a.id == id else { return nil }
        active = nil
        if yes, id.hasPrefix("meet:") { forget(id); store.set(now.addingTimeInterval(300), forKey: "snooze:" + id) }
        return a
    }

    // MARK: Rules

    private func meetings(_ c: Snapshot) {
        for m in c.meetings ?? [] {
            let left = m.start.timeIntervalSince(c.now)
            let id = "meet:\(m.id):\(Int(m.start.timeIntervalSince1970))"
            guard left > -60, left <= 600, (store.object(forKey: "snooze:" + id) as? Date ?? .distantPast) <= c.now, once(id, c.now) else { continue }
            let mins = Int((left / 60).rounded(.up))
            add(Alert(id: id, title: mins <= 0 ? "Starting now" : "In \(mins) minute\(mins == 1 ? "" : "s")",
                      lines: [m.title, m.start.formatted(date: .omitted, time: .shortened) + (m.place.isEmpty ? "" : ", " + m.place)],
                      x: "Got it", y: left > 330 ? "Snooze" : nil, urgent: true, expires: m.start.addingTimeInterval(300)))
        }
    }

    private func server(_ c: Snapshot) {
        if let d = c.disk {
            if d >= 90, once("disk", c.now) {
                add(Alert(id: "disk", warn: true, title: "Server disk \(Int(d))% full", lines: ["Free some space on the server soon."], expires: c.now + 43200))
            } else if d < 85 { forget("disk"); withdraw("disk") }
        }
        guard let apps = c.apps else { return }
        var healthy = Set(store.stringArray(forKey: "healthyApps") ?? [])
        for (name, up) in apps {
            let id = "down:" + name
            if up { healthy.insert(name); suspects[name] = nil; withdraw(id) }
            else if healthy.contains(name) {
                // Only something that was working, and has been down for a minute: restarts don't count.
                let since = suspects[name] ?? c.now
                suspects[name] = since
                if c.now.timeIntervalSince(since) >= 60 {
                    healthy.remove(name); suspects[name] = nil
                    add(Alert(id: id, warn: true, title: "App is down", lines: ["\(name) stopped working on the server."], expires: c.now + 43200))
                }
            }
        }
        store.set(healthy.sorted(), forKey: "healthyApps")
    }

    private func jobs(_ c: Snapshot) {
        guard let jobs = c.jobs else { return }
        let before = store.dictionary(forKey: "jobStates") as? [String: String] ?? [:]
        for j in jobs where ["in_progress", "queued"].contains(before[j.id] ?? "") {
            let took = j.minutes.map { " after " + Self.span($0) } ?? ""
            switch j.status {
            case "completed", "published", "closed":
                add(Alert(id: "job:" + j.id, title: "Job finished", lines: [j.name, "Done" + took], expires: c.now + 43200))
            case "failed":
                add(Alert(id: "job:" + j.id, warn: true, title: "Job failed", lines: [j.name, "Stopped" + took], expires: c.now + 43200))
            default: break
            }
        }
        store.set(Dictionary(jobs.map { ($0.id, $0.status) }, uniquingKeysWith: { a, _ in a }), forKey: "jobStates")
    }

    private func routine(_ c: Snapshot, _ o: AlertOptions) {
        guard c.mode.isEmpty, let tasks = c.tasks else { return }
        let p = calendar.dateComponents([.hour, .minute], from: c.now), minute = p.hour! * 60 + p.minute!
        let day = c.now.formatted(.iso8601.year().month().day())
        let woke = lastMode == "sleep" && minute >= 240
        if o.morning, minute < 720, woke || minute >= o.morningAt, once("morning:" + day, c.now) {
            var lines = c.weather.isEmpty ? [] : [c.weather]
            if let m = first(c, on: c.now) { lines.append("First: \(m)") } else if c.meetings != nil { lines.append("Nothing on your calendar") }
            lines += tasks.isEmpty ? ["No open tasks"] : ["Top tasks:"] + top(tasks).map { "- " + $0.title }
            add(Alert(id: "morning:" + day, title: "Good morning", lines: lines, x: "Start the day", expires: c.now + 14400))
        }
        if o.evening, minute >= o.eveningAt, once("evening:" + day, c.now) {
            let tomorrow = calendar.date(byAdding: .day, value: 1, to: c.now)!
            let left = Self.movable(tasks, now: c.now, calendar)
            var lines = ["Done today: \(c.doneToday)", "Still open: \(left.count)"] + top(left).map { "- " + $0.title }
            if let m = first(c, on: tomorrow) { lines.append("Tomorrow: \(m)") }
            if !left.isEmpty { lines.append("Move open tasks to tomorrow?") }
            add(Alert(id: "evening:" + day, title: "Your evening", lines: lines, x: left.isEmpty ? "OK" : "Leave them",
                      y: left.isEmpty ? nil : "Move them", expires: calendar.startOfDay(for: tomorrow)))
        }
    }

    /// Open tasks due today or earlier, or with no date. Ones already planned for later stay where they are.
    static func movable(_ tasks: [LunaTask], now: Date, _ cal: Calendar = .current) -> [LunaTask] {
        let end = cal.date(byAdding: .day, value: 1, to: cal.startOfDay(for: now))!
        return tasks.filter { ($0.due ?? now) < end }
    }

    static func span(_ m: Int) -> String { m < 60 ? "\(m) min" : "\(m / 60)h \(m % 60)m" }

    // MARK: Helpers

    private func top(_ t: [LunaTask]) -> ArraySlice<LunaTask> {
        t.sorted { ($0.due ?? .distantFuture, $0.id) < ($1.due ?? .distantFuture, $1.id) }.prefix(3)
    }

    private func first(_ c: Snapshot, on day: Date) -> String? {
        c.meetings?.filter { calendar.isDate($0.start, inSameDayAs: day) && $0.start > c.now }.min { $0.start < $1.start }
            .map { $0.start.formatted(date: .omitted, time: .shortened) + " " + $0.title }
    }

    private func add(_ a: Alert) {
        waiting.removeAll { $0.id == a.id }
        a.urgent ? waiting.insert(a, at: 0) : waiting.append(a)
    }

    private func withdraw(_ id: String) {
        waiting.removeAll { $0.id == id }
        if active?.id == id { active = nil }
    }

    /// True the first time only. Remembered for a week, across launches.
    private func once(_ id: String, _ now: Date) -> Bool {
        var seen = (store.dictionary(forKey: "seenAlerts") as? [String: Date] ?? [:])
        if seen[id] != nil { return false }
        seen = seen.filter { now.timeIntervalSince($0.value) < 7 * 86400 || $0.key == "disk" }
        seen[id] = now
        store.set(seen, forKey: "seenAlerts")
        return true
    }

    private func forget(_ id: String) {
        guard var seen = store.dictionary(forKey: "seenAlerts") as? [String: Date], seen.removeValue(forKey: id) != nil else { return }
        store.set(seen, forKey: "seenAlerts")
    }
}
