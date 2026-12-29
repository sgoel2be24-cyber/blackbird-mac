// blackbird-app: blackbird's own window, a small Mac app (Blackbird.app) in the menu bar.
//
// It shows the page in window/ (HTML, so that a new look needs no new app, and macOS keeps the permissions you gave this one),
// starts blackbird.py --app and passes lines of JSON between the two. Its panel floats over every app without becoming the
// front app, so the app you were in stays in front, and blackbird works in it:
//   - "yield" on live/window.sock: give the keyboard back to that app, before blackbird types.
//   - "pass": let clicks through for a moment, before blackbird clicks on something under the panel.
//   - live/window.json says where the panel is, whether it has the keyboard, and whether clicks go through.
// The talk key comes from the login helper (blackbird-keys --agent) on live/talk.sock; without the helper this app registers it.
//
// Built and signed by: blackbird --install-app. A changed binary has to be allowed again in System Settings, so keep this file small
// and put everything that is not about macOS in window/ or blackbird-window.py.

import ApplicationServices
import AVFoundation
import Carbon.HIToolbox
import Cocoa
import ServiceManagement
import WebKit

let ENV = ProcessInfo.processInfo.environment
let HOME = FileManager.default.homeDirectoryForCurrentUser.path
let DIR = ENV["BLACKBIRD_DIR"] ?? HOME + "/.local/share/blackbird"
let LIVE = DIR + "/live"
let PYTHON = HOME + "/.local/share/uv/tools/localdive/bin/python"

func json(_ value: Any) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed]) else { return "null" }
    return String(decoding: data, as: UTF8.self)
}

final class Panel: NSPanel {
    var mayTakeKeys = true
    override var canBecomeKey: Bool { mayTakeKeys }
    override var canBecomeMain: Bool { false }
    override func cancelOperation(_ sender: Any?) {}  // the page decides what Esc does

    /// macOS gives the menu's shortcuts only to the front app, which this one never is: so they are here too.
    static let edits: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)),
                                            "a": #selector(NSText.selectAll(_:)), "z": Selector(("undo:")), "Z": Selector(("redo:"))]
    static let actions: [String: Selector] = [",": #selector(Blackbird.openSettings), "n": #selector(Blackbird.newTalk),
                                              "w": #selector(Blackbird.hidePanel), "q": #selector(Blackbird.quit)]
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .option, .control])
        guard event.type == .keyDown, held == .command, let key = event.charactersIgnoringModifiers else { return super.performKeyEquivalent(with: event) }
        if let edit = Panel.edits[key] { return firstResponder?.tryToPerform(edit, with: self) ?? false }
        if let action = Panel.actions[key], let app = NSApp.delegate as? Blackbird { app.perform(action); return true }
        return super.performKeyEquivalent(with: event)
    }
}

/// Without the Siri button that macOS 27 lays over every empty text field (here it covers the microphone).
/// writingToolsBehavior = .none does not stop it.
final class Page: WKWebView {
    @objc(allowsWritingToolsAffordance) func noWritingButton() -> Bool { false }
}

/// Serves window/ to the page as sky://app/…, and nothing else.
final class Files: NSObject, WKURLSchemeHandler {
    let types = ["html": "text/html", "js": "text/javascript", "css": "text/css", "svg": "image/svg+xml"]
    func webView(_ view: WKWebView, start task: WKURLSchemeTask) {
        let name = task.request.url?.lastPathComponent ?? ""
        let file = URL(fileURLWithPath: DIR + "/window/" + name)
        guard let type = types[file.pathExtension], let data = try? Data(contentsOf: file), let url = task.request.url,
              let answer = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: [
                  "Content-Type": type + "; charset=utf-8", "Cache-Control": "no-store"]) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        task.didReceive(answer)
        task.didReceive(data)
        task.didFinish()
    }
    func webView(_ view: WKWebView, stop task: WKURLSchemeTask) {}
}

/// Datagrams on a Unix socket: each one is a word.
func listen(at path: String, _ heard: @escaping (String) -> Void) -> Int32 {
    unlink(path)
    let fd = socket(AF_UNIX, SOCK_DGRAM, 0)
    var addr = sockaddr_un()
    addr.sun_family = sa_family_t(AF_UNIX)
    let bytes = Array(path.utf8CString)
    guard fd >= 0, bytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { return -1 }
    withUnsafeMutableBytes(of: &addr.sun_path) { room in
        for (i, byte) in bytes.enumerated() { room[i] = UInt8(bitPattern: byte) }
    }
    addr.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
    let bound = withUnsafePointer(to: &addr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
    }
    guard bound == 0 else { close(fd); return -1 }
    chmod(path, 0o600)
    Thread {
        var room = [UInt8](repeating: 0, count: 256)
        while true {
            let count = recv(fd, &room, room.count, 0)
            if count <= 0 { return }
            let word = String(decoding: room[0..<count], as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { heard(word) }
        }
    }.start()
    return fd
}

final class Blackbird: NSObject, NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var panel: Panel!
    var web: WKWebView!
    var status: NSStatusItem!
    var pageReady = false
    var backlog: [String] = []

    var full = false
    var smallHeight: CGFloat = 120
    let smallWidth: CGFloat = 440
    var passing = false
    var wanted = 0  // counts who asked for the keyboard last
    var passTimer: Timer?
    var before: NSRunningApplication?  // the app in front before this one, if this one ever came in front
    var hotKey: EventHotKeyRef?
    var talkSocket: Int32 = -1

    var backend: Process?
    var toBackend: FileHandle?
    var startedAt = Date.distantPast
    var quickEnds = 0
    var quitting = false
    var allowed = false
    var makingRoom = false  // you are giving a permission: macOS's question and System Settings go in front
    var lastPermissions = ""
    var talkAtStart = false

    // MARK: start and end

    func applicationDidFinishLaunching(_ note: Notification) {
        try? FileManager.default.createDirectory(atPath: LIVE, withIntermediateDirectories: true)
        signal(SIGPIPE, SIG_IGN)
        makeMenu()
        makePanel()
        makeStatusItem()
        _ = listen(at: LIVE + "/window.sock") { [weak self] word in
            switch word {
            case "yield": self?.giveUpKeyboard()
            case "pass": self?.letClicksThrough()
            case "show": self?.show()
            default: break
            }
        }
        listenForTalkKey()
        if !helperRuns() { registerTalkKey() }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] note in
            let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
            if app?.processIdentifier != getpid() { self?.before = app }
        }
        before = NSWorkspace.shared.frontmostApplication
        allowed = AXIsProcessTrusted()
        Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] _ in
            self?.lookAtPermissions()
            if !FileManager.default.fileExists(atPath: LIVE + "/talk.sock") { self?.listenForTalkKey() }  // blackbird --voice had it, and has ended
        }
        startBackend()
        talkAtStart = CommandLine.arguments.contains("--talk")
        setFull(!talkAtStart, animate: false)
        show()
        if talkAtStart { toPython(["do": "key", "down": true, "shown": false]); toPython(["do": "key", "down": false]) }
    }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        setFull(true)
        show()
        return false
    }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        panel.orderOut(nil)
        try? toBackend?.close()  // blackbird.py ends when its input does
        backend?.waitUntilExit(upTo: 3)
        for name in ["/window.json", "/window.sock", "/talk.sock"] { unlink(LIVE + name) }
    }

    // MARK: the panel

    func makePanel() {
        panel = Panel(contentRect: NSRect(x: 0, y: 0, width: smallWidth, height: smallHeight),
                      styleMask: [.nonactivatingPanel, .titled, .fullSizeContentView, .resizable], backing: .buffered, defer: false)
        panel.title = "Blackbird"
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        for button in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] { panel.standardWindowButton(button)?.isHidden = true }
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.animationBehavior = .none  // (it leaves and comes back within a moment when it hands over the keyboard)
        panel.delegate = self

        let glass = NSVisualEffectView()
        glass.material = .popover
        glass.state = .active
        glass.blendingMode = .behindWindow

        let setup = WKWebViewConfiguration()
        setup.setURLSchemeHandler(Files(), forURLScheme: "sky")
        setup.userContentController.add(self, name: "sky")
        setup.preferences.inactiveSchedulingPolicy = .none  // steps keep coming while the panel is hidden
        setup.websiteDataStore = .nonPersistent()
        if #available(macOS 15.0, *) { setup.writingToolsBehavior = .none }
        web = Page(frame: .zero, configuration: setup)
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        web.underPageBackgroundColor = .clear
        web.autoresizingMask = [.width, .height]
        glass.addSubview(web)
        panel.contentView = glass
        web.frame = glass.bounds
        web.load(URLRequest(url: URL(string: "sky://app/index.html")!))
        setLevel()
    }

    /// Over every app, except while something is still to be allowed: macOS asks in an ordinary window, which would lie underneath.
    func setLevel() {
        let level: NSWindow.Level = AXIsProcessTrusted() && !makingRoom ? .floating : .normal
        if panel.level != level { panel.level = level }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.scheme == "sky" ? .allow : .cancel)
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) {
        pageReady = false
        view.reload()
    }

    var screen: NSRect { (panel.screen ?? NSScreen.main ?? NSScreen.screens[0]).visibleFrame }

    /// Small: a corner of the screen, as high as its content. Full: a window. Each remembers its place.
    func setFull(_ on: Bool, animate: Bool = true) {
        let had = full
        full = on
        if had != on || !panel.isVisible { place(animate: animate && panel.isVisible) }
        toPage(["kind": "mode", "full": on])
    }

    func place(animate: Bool) {
        let room = screen, store = UserDefaults.standard
        var frame: NSRect
        if full {
            frame = store.string(forKey: "fullFrame").map(NSRectFromString)
                ?? NSRect(x: room.midX - 430, y: room.midY - 290, width: 860, height: 580)
            panel.minSize = NSSize(width: 620, height: 400)
            panel.maxSize = NSSize(width: 4000, height: 4000)
        } else {
            let corner = store.string(forKey: "smallCorner").map(NSPointFromString) ?? NSPoint(x: room.midX - smallWidth / 2, y: room.minY + 16)
            frame = NSRect(x: corner.x, y: corner.y, width: smallWidth, height: smallHeight)
            panel.minSize = NSSize(width: smallWidth, height: 60)
            panel.maxSize = NSSize(width: smallWidth, height: 4000)
        }
        frame.origin.x = min(max(frame.minX, room.minX), max(room.minX, room.maxX - frame.width))
        frame.origin.y = min(max(frame.minY, room.minY), max(room.minY, room.maxY - frame.height))
        panel.setFrame(frame, display: true, animate: animate && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        publish()
    }

    /// The small panel is as high as what it shows. It grows away from the screen edge it is nearest to.
    func setHeight(_ height: CGFloat) {
        let height = min(max(height, 60), screen.height * 0.7)
        guard abs(height - smallHeight) > 0.5 else { return }
        smallHeight = height
        guard !full else { return }
        var frame = panel.frame
        if frame.midY > screen.midY { frame.origin.y = frame.maxY - height }
        frame.size.height = height
        panel.setFrame(frame, display: true)
        publish()
    }

    func show(keys: Bool = true) {
        if !panel.isVisible { place(animate: false) }
        wanted += 1
        makingRoom = false
        setLevel()
        if keys { takeKeyboard(wanted) } else { panel.orderFrontRegardless() }
        publish()
        toPage(["kind": "shown", "on": true, "keys": keys])
    }

    /// macOS may not grant the keyboard at once, just after the start: ask again, unless something else has happened since.
    func takeKeyboard(_ wish: Int, tries: Int = 8) {
        guard wish == wanted, !panel.isKeyWindow || tries == 8 else { return }
        panel.orderFrontRegardless()
        panel.makeKeyAndOrderFront(nil)
        panel.makeFirstResponder(web)
        if tries > 1 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in self?.takeKeyboard(wish, tries: tries - 1) } }
    }

    func hide() {
        giveUpKeyboard()
        panel.orderOut(nil)
        publish()
        toPage(["kind": "shown", "on": false])
    }

    /// Give the keyboard to the app you were in; the panel stays where it is.
    func giveUpKeyboard() {
        wanted += 1
        if NSApp.isActive, let app = before, !app.isTerminated {
            NSApp.yieldActivation(to: app)
            app.activate(from: .current, options: [])
        }
        if panel.isKeyWindow {
            panel.mayTakeKeys = false
            panel.orderOut(nil)
            panel.orderFrontRegardless()
            panel.mayTakeKeys = true
        }
        publish()
    }

    /// For a moment, clicks go to what is under the panel.
    func letClicksThrough() {
        panel.ignoresMouseEvents = true
        passing = true
        publish()
        passTimer?.invalidate()
        passTimer = Timer.scheduledTimer(withTimeInterval: 0.6, repeats: false) { [weak self] _ in
            self?.panel.ignoresMouseEvents = false
            self?.passing = false
            self?.publish()
        }
    }

    /// Where the panel is, for blackbird's processes (from the top left of the first screen, as the mouse counts).
    func publish() {
        let frame = panel.frame, top = (NSScreen.screens.first?.frame.maxY ?? 0) - frame.maxY
        let state: [String: Any] = ["pid": Int(getpid()), "shown": panel.isVisible, "key": panel.isKeyWindow || NSApp.isActive,
                                    "pass": passing, "box": [frame.minX, top, frame.width, frame.height].map { Int($0.rounded()) }]
        try? json(state).write(toFile: LIVE + "/window.json", atomically: true, encoding: .utf8)
    }

    func windowDidBecomeKey(_ note: Notification) { publish(); toPage(["kind": "keys", "on": true]) }
    func windowDidResignKey(_ note: Notification) { publish(); toPage(["kind": "keys", "on": false]) }
    func windowDidMove(_ note: Notification) { remember() }
    func windowDidEndLiveResize(_ note: Notification) { remember() }

    func remember() {
        publish()
        guard panel.isVisible, NSEvent.pressedMouseButtons != 0 || panel.inLiveResize else { return }
        if full { UserDefaults.standard.set(NSStringFromRect(panel.frame), forKey: "fullFrame") }
        else { UserDefaults.standard.set(NSStringFromPoint(panel.frame.origin), forKey: "smallCorner") }
    }

    // MARK: the talk key

    func listenForTalkKey() {
        if talkSocket >= 0 { close(talkSocket) }
        talkSocket = listen(at: LIVE + "/talk.sock") { [weak self] word in self?.talkKey(word == "down") }
    }

    func talkKey(_ down: Bool) {
        let shown = panel.isVisible
        if down && !shown { setFull(false, animate: false); show() }
        toPython(["do": "key", "down": down, "shown": shown])
    }

    func helperRuns() -> Bool {
        guard let text = try? String(contentsOfFile: LIVE + "/hotkey-agent.pid", encoding: .utf8),
              let pid = Int32(text.trimmingCharacters(in: .whitespacesAndNewlines)) else { return false }
        return kill(pid, 0) == 0
    }

    func registerTalkKey() {
        var kinds = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
                     EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
            let down = GetEventKind(event) == UInt32(kEventHotKeyPressed)
            (NSApp.delegate as? Blackbird)?.talkKey(down)
            return noErr
        }, 2, &kinds, nil, nil)
        RegisterEventHotKey(UInt32(kVK_ANSI_V), UInt32(controlKey | optionKey), EventHotKeyID(signature: OSType(0x736B_7964), id: 1),
                            GetApplicationEventTarget(), 0, &hotKey)
    }

    // MARK: blackbird.py

    func startBackend() {
        guard FileManager.default.isExecutableFile(atPath: PYTHON), FileManager.default.fileExists(atPath: DIR + "/blackbird.py") else {
            toPage(["kind": "backend", "up": false, "why": "blackbird is not installed in \(DIR)"])
            return
        }
        let process = Process(), input = Pipe(), output = Pipe()
        process.executableURL = URL(fileURLWithPath: PYTHON)
        process.arguments = ["-I", DIR + "/blackbird.py", "--app"] + (ENV["BLACKBIRD_APP_ARGS"] ?? "").split(separator: " ").map(String.init)
        var env = ENV
        env["PATH"] = [HOME + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
        process.environment = env
        process.currentDirectoryURL = URL(fileURLWithPath: HOME)
        process.standardInput = input
        process.standardOutput = output
        FileManager.default.createFile(atPath: LIVE + "/window-python.log", contents: nil)
        process.standardError = FileHandle(forWritingAtPath: LIVE + "/window-python.log")
        var rest = Data()
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            rest.append(data)
            guard let end = rest.lastIndex(of: 10) else { return }
            let lines = String(decoding: rest[rest.startIndex..<end], as: UTF8.self).split(separator: "\n").map(String.init)
            rest = Data(rest[(end + 1)...])
            DispatchQueue.main.async { lines.forEach { self?.fromPython($0) } }
        }
        process.terminationHandler = { [weak self] ended in
            DispatchQueue.main.async { self?.backendEnded(ended) }
        }
        startedAt = Date()
        do {
            try process.run()
            backend = process
            toBackend = input.fileHandleForWriting
            toPage(["kind": "backend", "up": true])
        } catch {
            toPage(["kind": "backend", "up": false, "why": error.localizedDescription])
        }
    }

    func backendEnded(_ ended: Process) {
        guard ended === backend, !quitting else { return }
        backend = nil
        toBackend = nil
        quickEnds = Date().timeIntervalSince(startedAt) < 20 ? quickEnds + 1 : 0
        if quickEnds < 2 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in if self?.backend == nil { self?.startBackend() } }
            return
        }
        let log = (try? String(contentsOfFile: LIVE + "/window-python.log", encoding: .utf8)) ?? ""
        toPage(["kind": "backend", "up": false, "why": log.split(separator: "\n").last.map(String.init) ?? "it ended by itself"])
    }

    func restartBackend() {
        quickEnds = 0
        guard let old = backend else { startBackend(); return }
        backend = nil
        try? toBackend?.close()
        toBackend = nil
        DispatchQueue.global().async {
            old.waitUntilExit(upTo: 4)
            DispatchQueue.main.async { [weak self] in if self?.backend == nil { self?.startBackend() } }
        }
    }

    func toPython(_ message: [String: Any]) {
        guard let handle = toBackend else { return }
        try? handle.write(contentsOf: Data((json(message) + "\n").utf8))
    }

    func fromPython(_ line: String) {
        guard line.hasPrefix("{") else { return }
        if let data = line.data(using: .utf8), let event = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            switch event["kind"] as? String {
            case "state": drawStatus(listening: event["listening"] as? Bool ?? false, busy: event["busy"] as? Bool ?? false)
            case "hide": hide(); return
            case "show": show(keys: event["keys"] as? Bool ?? false); return
            default: break
            }
        }
        run("sky.event(\(line))")
    }

    // MARK: the page

    func toPage(_ message: [String: Any]) { run("sky.event(\(json(message)))") }

    func run(_ script: String) {
        // (U+2028 and U+2029 are allowed in JSON and in JavaScript strings alike)
        if pageReady { web.evaluateJavaScript(script, completionHandler: nil) } else { backlog.append(script) }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any] else { return }
        guard let action = body["app"] as? String else {
            if body["do"] as? String == "ask" { makingRoom = false; setLevel() }
            toPython(body)
            return
        }
        switch action {
        case "ready":
            pageReady = true
            toPage(["kind": "mode", "full": full])
            lastPermissions = ""
            lookAtPermissions()
            let waiting = backlog
            backlog = []
            waiting.forEach(run)
        case "hide": hide()
        case "full": setFull(body["on"] as? Bool ?? true); show()
        case "height": setHeight(CGFloat(body["value"] as? Double ?? 0))
        case "drag": if let event = NSApp.currentEvent { panel.performDrag(with: event) }
        case "restart": restartBackend()
        case "allow": askFor(body["what"] as? String ?? "")
        case "login": setLogin(body["on"] as? Bool ?? false)
        case "claude": openInTerminal("claude-login.command")
        case "copy":
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(body["text"] as? String ?? "", forType: .string)
        case "quit": NSApp.terminate(nil)
        default: break
        }
    }

    // MARK: permissions

    func lookAtPermissions() {
        let now = AXIsProcessTrusted()
        let state: [String: Any] = [
            "kind": "permissions", "accessibility": now, "screen": CGPreflightScreenCaptureAccess(),
            "microphone": AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
            "login": SMAppService.mainApp.status == .enabled, "helper": helperRuns(),
        ]
        if now && !allowed { restartBackend() }  // a program finds out only when it starts
        allowed = now
        let text = json(state.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" })
        guard text != lastPermissions else { return }
        lastPermissions = text
        makingRoom = false
        setLevel()
        toPage(state)
    }

    func askFor(_ what: String) {
        makingRoom = true
        setLevel()
        let pane: String
        switch what {
        case "accessibility":
            _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
            pane = "Privacy_Accessibility"
        case "screen":
            _ = CGRequestScreenCaptureAccess()
            pane = "Privacy_ScreenCapture"
        case "microphone":
            if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined { AVCaptureDevice.requestAccess(for: .audio) { _ in }; return }
            pane = "Privacy_Microphone"
        default: return
        }
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?" + pane) { NSWorkspace.shared.open(url) }
    }

    func setLogin(_ on: Bool) {
        do { if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } }
        catch { toPage(["kind": "problem", "text": "macOS did not change that: \(error.localizedDescription)"]) }
        lastPermissions = ""
        lookAtPermissions()
    }

    func openInTerminal(_ name: String) {
        let open = Process()
        open.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        open.arguments = ["-a", "Terminal", DIR + "/bin/" + name]
        try? open.run()
    }

    // MARK: the menu bar

    func makeStatusItem() {
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        status.button?.toolTip = "Blackbird"
        status.button?.target = self
        status.button?.action = #selector(statusClicked)
        status.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        drawStatus(listening: false, busy: false)
    }

    func drawStatus(listening: Bool, busy: Bool) {
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { box in
            bird(in: box.insetBy(dx: 1, dy: 1), filled: listening || busy)
            return true
        }
        image.isTemplate = !listening
        image.accessibilityDescription = listening ? "Blackbird is listening" : busy ? "Blackbird is working" : "Blackbird"
        status.button?.image = image
    }

    @objc func statusClicked() {
        let event = NSApp.currentEvent
        guard event?.type == .rightMouseUp || event?.modifierFlags.contains(.control) == true else {
            if panel.isVisible { hide() } else { show() }
            return
        }
        let menu = NSMenu()
        for (title, action) in [("Open Blackbird", #selector(openFull)), ("Stop what it is doing", #selector(stopWork)),
                                ("New conversation", #selector(newTalk))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Blackbird", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        status.menu = menu
        status.button?.performClick(nil)
        status.menu = nil
    }

    @objc func quit() { NSApp.terminate(nil) }
    @objc func openFull() { setFull(true); show() }
    @objc func stopWork() { toPython(["do": "stop"]) }
    @objc func newTalk() { toPython(["do": "new"]) }
    @objc func hidePanel() { hide() }
    @objc func openSettings() { setFull(true); show(); toPage(["kind": "view", "name": "settings"]) }

    /// Never seen, but it is what makes ⌘C, ⌘V and the others work in the panel.
    func makeMenu() {
        let main = NSMenu()
        func add(_ title: String, _ items: [(String, Selector, String)]) {
            let holder = NSMenuItem(), menu = NSMenu(title: title)
            for (name, action, key) in items { menu.addItem(withTitle: name, action: action, keyEquivalent: key) }
            holder.submenu = menu
            main.addItem(holder)
        }
        add("Blackbird", [("Settings…", #selector(openSettings), ","), ("New Conversation", #selector(newTalk), "n"),
                        ("Close", #selector(hidePanel), "w"), ("Quit Blackbird", #selector(NSApplication.terminate(_:)), "q")])
        add("Edit", [("Undo", Selector(("undo:")), "z"), ("Redo", Selector(("redo:")), "Z"), ("Cut", #selector(NSText.cut(_:)), "x"),
                     ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"),
                     ("Select All", #selector(NSText.selectAll(_:)), "a")])
        NSApp.mainMenu = main
    }
}

extension Process {
    func waitUntilExit(upTo seconds: Double) {
        let end = Date().addingTimeInterval(seconds)
        while isRunning && Date() < end { usleep(20_000) }
        if isRunning { terminate() }
    }
}

/// The mark: a bird in flight, seen from below. One shape, the same on both sides.
func bird(in box: NSRect, filled: Bool, color: NSColor = .controlAccentColor) {
    func at(_ x: CGFloat, _ y: CGFloat) -> NSPoint { NSPoint(x: box.minX + x * box.width, y: box.minY + y * box.height) }
    let half: [(CGFloat, CGFloat, CGFloat, CGFloat, CGFloat, CGFloat)] = [  // each curve: to, then its two handles; the right half, from the beak down to the tail
        (0.565, 0.755, 0.525, 0.90, 0.548, 0.83), (0.995, 0.335, 0.735, 0.745, 0.91, 0.60), (0.575, 0.475, 0.87, 0.475, 0.70, 0.53),
        (0.60, 0.085, 0.553, 0.33, 0.572, 0.20), (0.50, 0.175, 0.565, 0.115, 0.53, 0.145)]
    let shape = NSBezierPath()
    shape.move(to: at(0.5, 0.95))
    for c in half { shape.curve(to: at(c.0, c.1), controlPoint1: at(c.2, c.3), controlPoint2: at(c.4, c.5)) }
    for i in half.indices.reversed() {  // and back up on the left
        let to = i == 0 ? (0.5, 0.95) : (half[i - 1].0, half[i - 1].1)
        shape.curve(to: at(1 - to.0, to.1), controlPoint1: at(1 - half[i].4, half[i].5), controlPoint2: at(1 - half[i].2, half[i].3))
    }
    shape.close()
    shape.lineWidth = max(1, box.width * 0.05)
    shape.lineJoinStyle = .round
    color.set()
    if filled { shape.fill() }
    shape.stroke()
}

/// The picture for Finder: blackbird-app --icon <file.png>
func drawIcon(to path: String) {
    let side = 1024
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8, samplesPerPixel: 4,
                                        hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return }
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let plate = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 186, yRadius: 186)
    NSColor(srgbRed: 0.95, green: 0.94, blue: 0.92, alpha: 1).set()
    plate.fill()
    bird(in: NSRect(x: 232, y: 242, width: 560, height: 540), filled: true, color: NSColor(srgbRed: 0.09, green: 0.09, blue: 0.10, alpha: 1))
    try? bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
}

@main
struct Main {
    static func main() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--icon"), i + 1 < args.count { drawIcon(to: args[i + 1]); return }
        let app = NSApplication.shared, blackbird = Blackbird()
        app.delegate = blackbird
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(blackbird) { app.run() }
    }
}
