import CoreBluetooth
import SwiftUI

struct ChatMessage: Identifiable {
    let id = UUID()
    var mine: Bool
    var text: String
}

/// A running focus session or break.
struct Focus: Codable, Equatable {
    var kind: String   // "work" or "break"
    var end: Date
    var total: Int     // seconds
    var left: Int { max(0, Int(end.timeIntervalSinceNow.rounded())) }
}

/// Fetches from Luna and forwards compact JSON to the display over Bluetooth LE.
@MainActor
final class Bridge: NSObject, ObservableObject {
    /// Bluetooth starts only for people who have opened the Displays app, so nobody else is asked for it.
    static let shared = Bridge()
    static let enabledKey = "displaysOn"
    static var isEnabled: Bool { UserDefaults.standard.bool(forKey: enabledKey) || UserDefaults.standard.string(forKey: "displayID") != nil }
    /// Empty unless a build sets LUNA_SERVER; the server is chosen in the app.
    static let defaultServer = Bundle.main.object(forInfoDictionaryKey: "LunaServer") as? String ?? ""
    private let service = CBUUID(string: "6c756e61-0001-4d5a-9c1e-2f8a51d0c001")
    private let rxID = CBUUID(string: "6c756e61-0002-4d5a-9c1e-2f8a51d0c001")
    private let txID = CBUUID(string: "6c756e61-0003-4d5a-9c1e-2f8a51d0c001")
    private let savedKey = "displayID"

    @Published var link = "Starting Bluetooth"
    @Published var connected = false
    @Published var today: TodayPage?
    @Published var server: ServerStats?
    @Published var messages: [ChatMessage] = []
    @Published var tasks: [TaskItem] = []
    private var question = ""
    private var reply = "" {
        didSet { if let i = messages.indices.last, !messages[i].mine { messages[i].text = reply } }
    }
    @Published var asking = false
    @Published var away: AwayPage?
    @Published var switchingAway = false
    @Published var lunaError: String?
    @Published var lastSent: Date?
    @Published var alert: Alert?
    @Published var job: Job?
    @Published var cards: [PluginCard] = []
    private(set) var layout = DisplayLayout.saved.checked()
    @Published var focus: Focus?
    @Published var workNote = ""
    private var focusEnd: Task<Void, Never>?
    let phoneCalendar = PhoneCalendar()
    private let rules = AlertRules()
    private var openTasks: [LunaTask] = []

    private var central: CBCentralManager!
    private var display: CBPeripheral?
    private var rx: CBCharacteristic?
    private var packets: [Data] = []
    private var writing = false
    private var refreshing = false
    private var timer: Timer?
    private var conversation: Int?
    private var asked = Int(Date().timeIntervalSince1970) % 1_000_000
    private var completing: Set<Int> = []

    override init() {
        super.init()
        UserDefaults.standard.register(defaults: ["alertMeetings": true, "alertServer": true, "alertJobs": true, "alertMorning": true,
                                                  "alertEvening": true, "morningAt": 480, "eveningAt": 1260, "focusMinutes": 25])
        focus = UserDefaults.standard.data(forKey: "focus").flatMap { try? JSONDecoder().decode(Focus.self, from: $0) }
        #if targetEnvironment(simulator)
        loadDemo()
        return
        #else
        central = CBCentralManager(delegate: self, queue: .main)
        timer = Timer.scheduledTimer(withTimeInterval: 20, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.refresh() }
        }
        #endif
    }

    #if targetEnvironment(simulator)
    /// The simulator has no Bluetooth, so it shows sample data for checking the layout.
    private func loadDemo() {
        connected = true
        link = "Connected"
        lastSent = Date()
        today = TodayPage(greeting: "Good afternoon", temp: 68, cond: "Partly cloudy", next: "Design review at 2:30", mail: 12)
        server = ServerStats(cpu: 21, mem: 78, disk: 93, temp: 57, net: "online", apps: "17 of 20", ts: "3 of 5", pc: "online")
        tasks = ["Reply to the landlord", "Finish the assignment page and send it for review", "Buy coffee"]
            .enumerated().map { TaskItem(i: $0.offset, s: $0.element) }
        alert = Alert(id: "demo", title: "In 10 minutes", lines: ["Design review", "2:30 PM, Room 4"], x: "Got it", y: "Snooze", expires: .distantFuture)
        focus = Focus(kind: "work", end: Date() + 1100, total: 1500)
        job = Job(id: "clearml:1", name: "resnet50 fine-tune", status: "in_progress", percent: 64, minutes: 42)
        cards = [PluginCard(id: "clearml", name: "ClearML", connected: true, title: "Training jobs", items: [job!, Job(id: "clearml:2", name: "tokenizer sweep", status: "queued", percent: nil, minutes: nil)])]
        away = AwayPage(mode: UserDefaults.standard.string(forKey: "demoAway") ?? "", pc: true, secs: 7500)
        messages = [ChatMessage(mine: true, text: "Why is the sky blue?"),
                    ChatMessage(mine: false, text: "Air scatters shorter wavelengths of light more than longer ones, so **blue** reaches your eyes from every direction."),
                    ChatMessage(mine: true, text: "And at sunset?"), ChatMessage(mine: false, text: "")]
    }
    #endif

    func refresh() async {
        #if targetEnvironment(simulator)
        return
        #else
        guard !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        // Keeps iOS from suspending the app halfway through a background update.
        let task = UIApplication.shared.beginBackgroundTask(withName: "refresh")
        defer { UIApplication.shared.endBackgroundTask(task) }
        guard let luna = client() else { return }
        var seen = Snapshot(mode: away?.mode ?? "", meetings: phoneCalendar.meetings())
        async let c = try? luna.cards()
        do {
            async let t = luna.today()
            async let s = luna.server()
            async let k = luna.tasks()
            async let w = try? luna.away()
            var (newToday, newServer, newTasks) = try await (t, s, k)
            if let m = seen.meetings?.first(where: { $0.start > Date() }) {
                let day = Calendar.current.isDateInToday(m.start) ? "" : "tomorrow "
                newToday.next = "\(m.title), \(day)\(m.start.formatted(date: .omitted, time: .shortened))".ascii
            }
            openTasks = newTasks.open.filter { !completing.contains($0.id) }
            tasks = openTasks.map { TaskItem(i: $0.id, s: $0.title) }
            seen.tasks = openTasks
            seen.doneToday = newTasks.doneToday
            seen.disk = newServer.disk
            seen.apps = newServer.healthy
            if let temp = newToday.temp { seen.weather = "\(temp) degrees" + (newToday.cond.isEmpty ? "" : ", " + newToday.cond.lowercased()) }
            if layout.hours != "auto" { newToday.h24 = layout.hours == "24" }
            if !layout.date { newToday.date = "" }
            if !layout.weather { newToday.temp = nil }
            today = newToday
            server = newServer
            lunaError = nil
            send(newToday)
            sendTasks()
            if let state = await w {
                seen.busy = state.busy
                if !switchingAway { setAway(state.mode, pc: state.pc); seen.mode = state.mode }
            }
        } catch {
            lunaError = error.localizedDescription
            send(["t": "error", "msg": "Can't reach Luna"])
        }
        if let f = focus {
            if f.left == 0 { finishFocus() } else if f.kind == "work" { seen.busy = true }   // only meetings interrupt focus
        }
        sendFocus()
        if let new = await c {     // unreachable keeps the last known cards, and never counts as a change
            cards = new
            let working = new.filter { $0.connected && $0.error.isEmpty }
            if !working.isEmpty { seen.jobs = working.flatMap(\.items) }
        }
        for card in cards where layout.pages.contains("card:" + card.id) && card.connected { send(card.message) }
        job = cards.flatMap(\.items).first { $0.status == "in_progress" }
        send(JobPage(s: job?.name ?? "", p: job?.percent ?? -1, from: job.map { String($0.id.prefix { $0 != ":" }) } ?? ""))
        seen.now = Date()
        rules.update(seen, options)
        showAlert()
        #endif
    }

    private var options: AlertOptions {
        let d = UserDefaults.standard
        return AlertOptions(meetings: d.bool(forKey: "alertMeetings"), server: d.bool(forKey: "alertServer"), jobs: d.bool(forKey: "alertJobs"),
                            morning: d.bool(forKey: "alertMorning"), evening: d.bool(forKey: "alertEvening"),
                            morningAt: d.integer(forKey: "morningAt"), eveningAt: d.integer(forKey: "eveningAt"))
    }

    /// Shows the current alert on the display, or clears it once it's answered or out of date.
    private func showAlert(resend: Bool = false) {
        guard resend || rules.active != alert else { return }
        alert = rules.active
        if let alert { send(alert) } else { send(["t": "alert", "id": ""]) }
    }

    // MARK: Work setup and focus

    /// "start" opens the setup and starts the timer, "timer" only starts it, "more" adds 5 minutes, "stop", or "end" when it runs out.
    func work(_ action: String) async {
        switch action {
        case "start":
            workNote = ""
            startTimer("work", minutes: UserDefaults.standard.integer(forKey: "focusMinutes"))
            guard let luna = client() else { return }
            let task = UIApplication.shared.beginBackgroundTask(withName: "work")
            defer { UIApplication.shared.endBackgroundTask(task) }
            do { workNote = try await luna.openWorkSetup() ?? "" } catch { workNote = "Couldn't reach Luna" }
            if !workNote.isEmpty { send(["t": "error", "msg": workNote]) }
        case "timer": workNote = ""; startTimer("work", minutes: UserDefaults.standard.integer(forKey: "focusMinutes"))
        case "more": if var f = focus { f.end += 300; f.total += 300; setFocus(f) }
        case "stop": workNote = ""; setFocus(nil)
        case "end": if let f = focus, f.left <= 2 { finishFocus() } else { sendFocus() }
        default: break
        }
    }

    private func startTimer(_ kind: String, minutes: Int) {
        let m = min(max(minutes, 1), 180)
        setFocus(Focus(kind: kind, end: Date().addingTimeInterval(Double(m * 60)), total: m * 60))
    }

    private func setFocus(_ f: Focus?) {
        focus = f
        UserDefaults.standard.set(f.flatMap { try? JSONEncoder().encode($0) }, forKey: "focus")
        focusEnd?.cancel()
        if let f {
            focusEnd = Task { [weak self] in   // covers the app being open without the display
                try? await Task.sleep(for: .seconds(f.left))
                if !Task.isCancelled { self?.finishFocus() }
            }
        }
        sendFocus()
    }

    private func sendFocus() {
        send(FocusPage(k: focus?.kind ?? "", left: focus?.left ?? 0, of: focus?.total ?? 0, mins: UserDefaults.standard.integer(forKey: "focusMinutes")))
    }

    private func finishFocus() {
        guard let f = focus else { return }
        setFocus(nil)
        guard away?.mode ?? "" == "" else { return }
        let done = f.kind == "work"
        rules.post(Alert(id: done ? "focus" : "break", title: done ? "Time for a break" : "Break's over",
                         lines: [done ? "You focused for \(AlertRules.span(f.total / 60))." : "Ready for another session?"],
                         x: "Done", y: done ? "5 min break" : "Focus again", urgent: true, expires: Date() + 1800))
        showAlert()
    }

    func answerAlert(_ id: String, yes: Bool) async {
        guard let answered = rules.answer(id, yes: yes) else { return }
        showAlert()
        if yes, id == "focus" { startTimer("break", minutes: 5) }
        if yes, id == "break" { await work("timer") }
        guard yes, id.hasPrefix("evening:"), answered.y != nil, let luna = client() else { return }
        let task = UIApplication.shared.beginBackgroundTask(withName: "move")
        defer { UIApplication.shared.endBackgroundTask(task) }
        let cal = Calendar.current
        let morning = cal.date(bySettingHour: 9, minute: 0, second: 0, of: cal.date(byAdding: .day, value: 1, to: Date())!)!
        do {
            for t in AlertRules.movable(openTasks, now: Date()) { try await luna.move(task: t.id, to: morning) }
            await refresh()
        } catch {
            lunaError = "Couldn't move every task: \(error.localizedDescription)"
            send(["t": "error", "msg": "Couldn't move every task"])
        }
    }

    private func client() -> LunaClient? {
        let text = UserDefaults.standard.string(forKey: "server") ?? Self.defaultServer
        guard let url = URL(string: text), url.scheme == "https" || url.scheme == "http" else {
            lunaError = "Choose your server in Luna's settings"
            return nil
        }
        return LunaClient(base: url)
    }

    private func sendTasks() { send(TasksPage(n: tasks.count, items: Array(tasks.prefix(12)))) }

    func complete(_ id: Int) async {
        // Only tasks currently listed can be completed, whatever the display sends.
        guard tasks.contains(where: { $0.i == id }), !completing.contains(id), let luna = client() else { return }
        completing.insert(id)
        defer { completing.remove(id) }
        let task = UIApplication.shared.beginBackgroundTask(withName: "complete")
        defer { UIApplication.shared.endBackgroundTask(task) }
        do {
            try await luna.complete(task: id)
            tasks.removeAll { $0.i == id }
            openTasks.removeAll { $0.id == id }
            sendTasks()
        } catch {
            lunaError = "Couldn't complete the task: \(error.localizedDescription)"
            send(["t": "error", "msg": "Couldn't complete task"])
        }
    }

    func ask(_ text: String) async {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !asking, let luna = client() else { return }
        asking = true
        defer { asking = false }
        let task = UIApplication.shared.beginBackgroundTask(withName: "ask")
        defer { UIApplication.shared.endBackgroundTask(task) }
        question = text
        messages += [ChatMessage(mine: true, text: text), ChatMessage(mine: false, text: "")]
        reply = ""
        asked += 1
        var lastPush = Date()
        var note = ""
        pushReply()
        do {
            try await luna.ask(text, conversation: conversation) { event in
                switch event {
                case .conversation(let id): self.conversation = id
                case .delta(let s): self.reply += s
                case .full(let s): if self.reply.isEmpty { self.reply = s }
                case .needsApproval: note = "Luna needs your approval. Open Luna to continue."
                case .failed(let s): note = s
                }
                if self.packets.isEmpty, Date().timeIntervalSince(lastPush) > 1 { lastPush = Date(); self.pushReply() }
            }
        } catch { note = "Couldn't reach Luna: \(error.localizedDescription)" }
        if reply.isEmpty && note.isEmpty { note = "Luna sent no reply." }
        if !note.isEmpty { reply += (reply.isEmpty ? "" : "\n\n") + note }
        pushReply()
    }

    /// Records the mode, keeping the start time across launches. `say` is Luna's reply to a change.
    private func setAway(_ mode: String, pc: Bool, say: String? = nil) {
        let store = UserDefaults.standard
        if mode != away?.mode ?? store.string(forKey: "awayMode") ?? "" || store.object(forKey: "awaySince") == nil {
            store.set(mode, forKey: "awayMode")
            store.set(Date().timeIntervalSince1970, forKey: "awaySince")
        }
        let secs = mode.isEmpty ? 0 : Int(Date().timeIntervalSince1970 - store.double(forKey: "awaySince"))
        let kept = mode == away?.mode ? away?.say ?? "" : ""
        let page = AwayPage(mode: mode, pc: pc, secs: secs, say: say.map { LunaClient.ascii($0, 160) } ?? kept)
        away = page
        send(page)
    }

    /// "out", "sleep", or "back" to end whichever is on.
    func changeAway(_ action: String) async {
        guard !switchingAway, let luna = client() else { return }
        switchingAway = true
        defer { switchingAway = false }
        let task = UIApplication.shared.beginBackgroundTask(withName: "away")
        defer { UIApplication.shared.endBackgroundTask(task) }
        do {
            let before = try await luna.away()
            let phrase: String
            switch (action, before.mode) {
            case ("out", ""): phrase = "I'm leaving"
            case ("sleep", ""): phrase = "good night"
            case ("back", "out"): phrase = "I'm back"
            case ("back", "sleep"): phrase = "good morning"
            default: setAway(before.mode, pc: before.pc); return  // already in that state
            }
            let reply = try await luna.say(phrase)
            let after = try await luna.away()
            setAway(after.mode, pc: after.pc, say: reply)
            if after.mode == before.mode { send(["t": "error", "msg": "Away mode didn't change"]) }
        } catch {
            lunaError = "Couldn't change away mode: \(error.localizedDescription)"
            send(["t": "error", "msg": "Couldn't change away mode"])
        }
    }

    func newConversation() { conversation = nil; messages = [] }

    private func pushReply() {
        let flat = reply.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "**", with: "").ascii
        let short = flat.count > 1300 ? String(flat.prefix(1300)) + "... (more on iPhone)" : flat
        send(LunaPage(n: asked, q: LunaClient.ascii(question, 80), a: short))
    }

    func setLayout(_ new: DisplayLayout) {
        let new = new.checked()
        guard new != layout else { return }
        let look = new.message.pages != layout.pages || new.home != layout.home || new.accent != layout.accent || new.bright != layout.bright || new.clock != layout.clock
        layout = new
        new.save()
        if look { send(new.message) } else { Task { await refresh() } }
    }

    func forgetDisplay() {
        UserDefaults.standard.removeObject(forKey: savedKey)
        if let display { central.cancelPeripheralConnection(display) } else { connect() }
    }

    private func connect() {
        guard central.state == .poweredOn else { return }
        if let id = UserDefaults.standard.string(forKey: savedKey).flatMap(UUID.init),
           let known = central.retrievePeripherals(withIdentifiers: [id]).first {
            attach(known)
        } else {
            link = "Looking for the display"
            central.scanForPeripherals(withServices: [service])
        }
    }

    private func attach(_ p: CBPeripheral) {
        display = p
        p.delegate = self
        link = "Connecting"
        central.connect(p)  // no timeout: iOS connects whenever the display is in range
    }

    private func send<T: Encodable>(_ value: T) {
        guard rx != nil, packets.count < 60, let json = try? JSONEncoder().encode(value), let display else { return }
        let size = max(19, min(display.maximumWriteValueLength(for: .withoutResponse), 200) - 1)
        var i = 0
        while i < json.count {
            let end = min(i + size, json.count)
            packets.append(Data([(i == 0 ? 1 : 0) | (end == json.count ? 2 : 0)]) + json[i..<end])
            i = end
        }
        pump()
    }

    private func pump() {
        guard !writing, let display, let rx, let packet = packets.first else { return }
        writing = true
        display.writeValue(packet, for: rx, type: .withResponse)
    }

    private func reset() {
        connected = false
        rx = nil
        packets = []
        writing = false
        display = nil
    }
}

extension Bridge: @preconcurrency CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ c: CBCentralManager) {
        switch c.state {
        case .poweredOn: connect()
        case .unauthorized: reset(); link = "Allow Bluetooth in Settings"
        case .poweredOff: reset(); link = "Bluetooth is off"
        default: reset(); link = "Bluetooth unavailable"
        }
    }

    func centralManager(_ c: CBCentralManager, didDiscover p: CBPeripheral, advertisementData: [String: Any], rssi: NSNumber) {
        c.stopScan()
        attach(p)
    }

    func centralManager(_ c: CBCentralManager, didConnect p: CBPeripheral) {
        link = "Pairing"
        p.discoverServices([service])
    }

    func centralManager(_ c: CBCentralManager, didFailToConnect p: CBPeripheral, error: Error?) {
        reset()
        link = error?.localizedDescription ?? "Couldn't connect"
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in self?.connect() }
    }

    func centralManager(_ c: CBCentralManager, didDisconnectPeripheral p: CBPeripheral, error: Error?) {
        reset()
        connect()
    }
}

extension Bridge: @preconcurrency CBPeripheralDelegate {
    func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        guard let s = p.services?.first(where: { $0.uuid == service }) else { link = "Display service not found"; return }
        p.discoverCharacteristics([rxID, txID], for: s)
    }

    func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor s: CBService, error: Error?) {
        rx = s.characteristics?.first { $0.uuid == rxID }
        if let tx = s.characteristics?.first(where: { $0.uuid == txID }) { p.setNotifyValue(true, for: tx) }
        // The first write makes iOS ask for the code shown on the display.
        send(layout.message)
        if let today { send(today) }
        if alert != nil { showAlert(resend: true) }
        sendFocus()
        Task { await refresh() }
    }

    func peripheral(_ p: CBPeripheral, didWriteValueFor c: CBCharacteristic, error: Error?) {
        writing = false
        if let error {
            packets = []
            connected = false
            link = "Send failed: \(error.localizedDescription)"
            return
        }
        if !packets.isEmpty { packets.removeFirst() }
        connected = true
        link = "Connected"
        UserDefaults.standard.set(p.identifier.uuidString, forKey: savedKey)
        if packets.isEmpty { lastSent = Date() }
        pump()
    }

    func peripheral(_ p: CBPeripheral, didUpdateValueFor c: CBCharacteristic, error: Error?) {
        guard c.uuid == txID, let data = c.value,
              let j = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
        if j["c"] as? String == "done", let id = (j["id"] as? NSNumber)?.intValue {
            Task { await complete(id) }
            return
        }
        if j["c"] as? String == "away", let m = j["m"] as? String, ["out", "sleep", "back"].contains(m) {
            Task { await changeAway(m) }
            return
        }
        if j["c"] as? String == "alert", let id = j["id"] as? String {
            Task { await answerAlert(id, yes: (j["a"] as? NSNumber)?.intValue == 1) }
            return
        }
        if j["c"] as? String == "work", let a = j["a"] as? String {
            Task { await work(a) }
            return
        }
        if j["all"] != nil {   // it rebuilt its pages for a new layout and starts empty
            Task { await refresh(); showAlert(resend: true) }
            return
        }
        // "refresh" (a tap) and "tick" (every 30 s) both mean: fetch and send again.
        Task { await refresh() }
    }
}
