// blackbird-watch: keeps watching the screen for blackbird, cheaply, while blackbird waits for you.
//
// Two sources, both pushed by macOS (nothing is polled):
//  - Accessibility notifications from the app in front (and any app blackbird asks to watch):
//    windows and titles changing, controls appearing or going, values changing, pages loading.
//  - ScreenCaptureKit: the main display at about 4 frames a second, 1280 px wide. macOS sends a
//    frame only when something on screen changed, with the rectangles that changed, so a still
//    screen costs nothing. The newest frame stays in memory, so a screenshot takes no capture.
//
// Writes (in --dir, default ~/.local/share/blackbird/live):
//   state.json   front app, last changes (per app in "apps"), frame size; rewritten on changes
//                (at most 20 times a second) and once a second
//   frame.jpg + frame.json   the newest frame, written when someone creates want-shot there
// Prints one JSON object per line for the blackbird that started it:
//   {"e":"status","ax":true,"screen":true}
//   {"e":"front","app":"Safari","pid":123}
//   {"e":"ax","pid":123,"n":["AXTitleChanged",…],"title":"…","t":…}   (at most ~7 a second per app)
//   {"e":"frame","area":0.031,"rects":[[x,y,w,h],…],"t":…}           (points; only real changes)
//   {"e":"error","what":"screen","message":"…"}
// Reads commands on standard input: "watch <pid>", "unwatch <pid>", and "ground <x> <y> <width> <height>" (points; nothing: no longer):
// how light the screen is there comes back as {"e":"ground","light":0.93}, whenever it changes. Stops when stdin closes.
//
// Build: swiftc -O -swift-version 5 -parse-as-library -o blackbird-watch blackbird-watch.swift

import AppKit
import ApplicationServices
import CoreImage
import CoreMedia
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

func emit(_ object: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: object),
          let line = String(data: data, encoding: .utf8) else { return }
    Watch.output.sync {
        print(line)
        fflush(stdout)
    }
}

func argument(_ name: String) -> String? {
    let args = CommandLine.arguments
    guard let index = args.firstIndex(of: name), index + 1 < args.count else { return nil }
    return args[index + 1]
}

func epoch() -> Double { Date().timeIntervalSince1970 }

func round3(_ x: Double) -> Double { (x * 1000).rounded() / 1000 }

/// Notifications that mean the window's content changed shape (not just a value ticking).
let STRUCTURAL: Set<String> = [
    kAXCreatedNotification, kAXUIElementDestroyedNotification, kAXWindowCreatedNotification,
    kAXSheetCreatedNotification, kAXDrawerCreatedNotification, kAXLayoutChangedNotification,
    kAXRowCountChangedNotification, kAXFocusedWindowChangedNotification,
    kAXMainWindowChangedNotification, kAXTitleChangedNotification, "AXLoadComplete",
    "AXLayoutComplete", kAXMenuOpenedNotification, kAXMenuClosedNotification,
]

let NOTIFICATIONS: [String] = Array(STRUCTURAL) + [
    kAXValueChangedNotification, kAXFocusedUIElementChangedNotification,
    kAXSelectedChildrenChangedNotification, kAXSelectedTextChangedNotification,
    kAXWindowMovedNotification, kAXWindowResizedNotification, kAXWindowMiniaturizedNotification,
]

final class Watch: NSObject, SCStreamOutput, SCStreamDelegate {
    static let output = DispatchQueue(label: "blackbird.watch.output")
    static let shared = Watch()

    let dir: URL
    let fps: Int32
    let longest: Int
    var state: [String: Any] = ["ax": false, "screen": false]
    var stateDirty = true

    // Accessibility
    var observers: [pid_t: AXObserver] = [:]
    var windowsObserved: [pid_t: AXUIElement] = [:]  // the focused window, also registered directly
    var watched: Set<pid_t> = []
    var front: pid_t = 0
    var pending: [pid_t: (names: Set<String>, title: String?)] = [:]
    var lastSent: [pid_t: Double] = [:]
    var apps: [String: [String: Any]] = [:]  // pid -> last change times, for each app observed

    // Screen
    var stream: SCStream?
    let frames = DispatchQueue(label: "blackbird.watch.frames")
    var latest: CVPixelBuffer?   // only touched on `frames`
    var latestAt = 0.0
    var ground: CGRect?, lightThere = -1.0, trouble = ""  // also only on `frames`
    var scale = 1.0              // frame pixels per point
    var displayBox = CGRect.zero // points
    var pixelScale = 2.0         // the display's own pixels per point
    // Which space the dirty rectangles come in is not settled (frame pixels, points or display
    // pixels), so start with the smallest and move up for good once a rectangle reaches past it.
    var spaces: [(name: String, w: Double, h: Double, perPoint: Double)] = []
    var space = 0
    var spaceReported = false    // only touched on `frames`
    let context = CIContext(options: [.useSoftwareRenderer: false])

    override init() {
        let home = FileManager.default.homeDirectoryForCurrentUser
        dir = URL(fileURLWithPath: argument("--dir") ?? home.appendingPathComponent(".local/share/blackbird/live").path)
        fps = Int32(argument("--fps") ?? "4") ?? 4
        longest = Int(argument("--width") ?? "1280") ?? 1280
        super.init()
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        state["helper_pid"] = Int(getpid())
    }

    // MARK: state file

    func update(_ changes: [String: Any]) {
        DispatchQueue.main.async {
            for (key, value) in changes { self.state[key] = value }
            self.stateDirty = true
        }
    }

    func writeState(force: Bool = false) {
        guard stateDirty || force else { return }
        stateDirty = false
        state["t"] = round3(epoch())
        guard let data = try? JSONSerialization.data(withJSONObject: state) else { return }
        let tmp = dir.appendingPathComponent("state.json.tmp")
        if (try? data.write(to: tmp)) != nil {
            _ = try? FileManager.default.replaceItemAt(dir.appendingPathComponent("state.json"), withItemAt: tmp)
        }
    }

    // MARK: Accessibility

    func startAccessibility() {
        let trusted = AXIsProcessTrusted()
        state["ax"] = trusted
        let center = NSWorkspace.shared.notificationCenter
        center.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { note in
            if let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication {
                self.frontChanged(app)
            }
        }
        if let app = NSWorkspace.shared.frontmostApplication { frontChanged(app) }
    }

    func frontChanged(_ app: NSRunningApplication) {
        let pid = app.processIdentifier
        guard pid != front else { return }
        let old = front
        front = pid
        let name = app.localizedName ?? ""
        let now = epoch()
        emit(["e": "front", "app": name, "pid": Int(pid), "t": round3(now)])
        state["front_app"] = name
        state["front_pid"] = Int(pid)
        state["front_t"] = round3(now)
        state["ax_t"] = round3(now)
        state["ax_struct_t"] = round3(now)
        stateDirty = true
        observe(pid)
        if old != 0 && !watched.contains(old) { forget(old) }
    }

    func observe(_ pid: pid_t) {
        guard observers[pid] == nil, AXIsProcessTrusted() else { return }
        var observer: AXObserver?
        let callback: AXObserverCallback = { _, element, notification, refcon in
            guard let refcon else { return }
            let watch = Unmanaged<Watch>.fromOpaque(refcon).takeUnretainedValue()
            var pid: pid_t = 0
            AXUIElementGetPid(element, &pid)
            watch.axEvent(pid: pid, name: notification as String, element: element)
        }
        guard AXObserverCreate(pid, callback, &observer) == .success, let observer else { return }
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .defaultMode)
        observers[pid] = observer
        let now = round3(epoch())  // nothing known before now: count it as a change
        apps[String(pid)] = ["ax_t": now, "struct_t": now, "since": now]
        register(pid, attempt: 0)
    }

    /// An app that has only just opened refuses notifications for a moment (Calculator, 2026-12-20:
    /// 0 accepted), so keep trying for a few seconds; "already registered" counts as accepted.
    func register(_ pid: pid_t, attempt: Int) {
        guard let observer = observers[pid] else { return }
        let app = AXUIElementCreateApplication(pid)
        let refcon = Unmanaged.passUnretained(self).toOpaque()
        var added = 0
        var refused: AXError = .success
        for name in NOTIFICATIONS {
            let err = AXObserverAddNotification(observer, app, name as CFString, refcon)
            if err == .success || err == .notificationAlreadyRegistered { added += 1 } else { refused = err }
        }
        apps[String(pid)]?["app_notes"] = added
        apps[String(pid)]?["app_err"] = added == 0 ? Int(refused.rawValue) : nil
        apps[String(pid)]?["tries"] = attempt + 1
        state["apps"] = apps
        stateDirty = true
        observeWindow(pid)
        if (added == 0 || windowsObserved[pid] == nil) && attempt < 12 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.register(pid, attempt: attempt + 1) }
        }
    }

    /// Some apps report changes only to observers registered on the window itself, not on the app.
    func observeWindow(_ pid: pid_t) {
        guard let observer = observers[pid] else { return }
        var value: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(AXUIElementCreateApplication(pid),
                                                kAXFocusedWindowAttribute as CFString, &value)
        guard err == .success, let value, CFGetTypeID(value) == AXUIElementGetTypeID() else {
            apps[String(pid)]?["window_err"] = Int(err.rawValue)
            return
        }
        let window = value as! AXUIElement
        if let old = windowsObserved[pid] {
            if CFEqual(old, window) { return }
            for name in NOTIFICATIONS { AXObserverRemoveNotification(observer, old, name as CFString) }
        }
        let refcon = Unmanaged.passUnretained(self).toOpaque()
        var added = 0
        for name in NOTIFICATIONS {
            let err = AXObserverAddNotification(observer, window, name as CFString, refcon)
            if err == .success || err == .notificationAlreadyRegistered { added += 1 }
        }
        windowsObserved[pid] = window
        apps[String(pid)]?["window_notes"] = added
        apps[String(pid)]?["window_err"] = nil
        state["apps"] = apps
        stateDirty = true
    }

    func forget(_ pid: pid_t) {
        guard let observer = observers.removeValue(forKey: pid) else { return }
        CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .defaultMode)
        windowsObserved.removeValue(forKey: pid)
        apps.removeValue(forKey: String(pid))
        state["apps"] = apps
        stateDirty = true
    }

    func axEvent(pid: pid_t, name: String, element: AXUIElement) {
        var entry = pending[pid] ?? (names: [], title: nil)
        let first = entry.names.isEmpty
        entry.names.insert(name)
        if name == kAXTitleChangedNotification as String || name == kAXFocusedWindowChangedNotification as String
            || name == kAXMainWindowChangedNotification as String {
            if let title = windowTitle(pid: pid) { entry.title = title }
            if name != kAXTitleChangedNotification as String { observeWindow(pid) }
        }
        pending[pid] = entry
        let now = epoch()
        var times = apps[String(pid)] ?? [:]
        times["ax_t"] = round3(now)
        times["events"] = ((times["events"] as? Int) ?? 0) + 1
        if STRUCTURAL.contains(name) { times["struct_t"] = round3(now) }
        if let title = entry.title { times["title"] = title }
        apps[String(pid)] = times
        state["apps"] = apps
        stateDirty = true
        if pid == front {
            state["ax_t"] = round3(now)
            if STRUCTURAL.contains(name) { state["ax_struct_t"] = round3(now) }
            if let title = entry.title { state["front_title"] = title }
            stateDirty = true
        }
        if first {  // send what gathered, at most ~7 times a second per app
            let wait = max(0.03, 0.15 - (now - (lastSent[pid] ?? 0)))
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) { self.flush(pid) }
        }
    }

    func flush(_ pid: pid_t) {
        guard let entry = pending.removeValue(forKey: pid), !entry.names.isEmpty else { return }
        lastSent[pid] = epoch()
        var event: [String: Any] = ["e": "ax", "pid": Int(pid), "n": Array(entry.names).sorted(), "t": round3(epoch())]
        if let title = entry.title { event["title"] = title }
        emit(event)
    }

    func windowTitle(pid: pid_t) -> String? {
        let app = AXUIElementCreateApplication(pid)
        var window: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute as CFString, &window) == .success,
              let window else { return nil }
        var title: CFTypeRef?
        guard AXUIElementCopyAttributeValue(window as! AXUIElement, kAXTitleAttribute as CFString, &title) == .success
        else { return nil }
        return title as? String
    }

    // MARK: screen

    /// The display sleeps, or is another one now: there is no picture until it wakes. (2026-12-28: tried once more, still dark, and
    /// then never again: blackbird saw no changes for the rest of the day.) Without the permission, asking again would only nag.
    func startAgain() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.startScreen() }
    }

    func startScreen() {
        Task {
            do {
                let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
                guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
                        ?? content.displays.first else {
                    throw NSError(domain: "blackbird", code: 1, userInfo: [NSLocalizedDescriptionKey: "no display"])
                }
                let points = CGSize(width: display.width, height: display.height)
                let factor = Double(longest) / Double(max(points.width, points.height))
                let config = SCStreamConfiguration()
                config.width = Int((Double(points.width) * factor).rounded())
                config.height = Int((Double(points.height) * factor).rounded())
                config.minimumFrameInterval = CMTime(value: 1, timescale: fps)
                config.pixelFormat = kCVPixelFormatType_32BGRA
                config.queueDepth = 4
                config.showsCursor = false
                config.capturesAudio = false
                // blackbird's own window is not part of the picture: neither a change to look at nor in the way of what is under it
                var own: [SCRunningApplication] = []
                let bar = pid_t(argument("--bar") ?? "") ?? 0  // its small bar, a program of its own
                if bar > 0 || !NSRunningApplication.runningApplications(withBundleIdentifier: "local.blackbird.app").isEmpty {
                    own = (try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false))?.applications
                        .filter { $0.bundleIdentifier == "local.blackbird.app" || $0.processID == bar } ?? []
                }
                let filter = SCContentFilter(display: display, excludingApplications: own, exceptingWindows: [])
                let stream = SCStream(filter: filter, configuration: config, delegate: self)
                try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: frames)
                try await stream.startCapture()
                self.stream = stream
                let box = CGDisplayBounds(display.displayID)
                let mode = CGDisplayCopyDisplayMode(display.displayID)
                let pixelScale = mode.map { Double($0.pixelWidth) / Double(max(1, $0.width)) } ?? 2.0
                frames.sync {
                    self.scale = Double(config.width) / Double(points.width)
                    self.displayBox = box
                    self.pixelScale = pixelScale
                    let pw = Double(points.width), ph = Double(points.height)
                    self.spaces = [("frame", Double(config.width), Double(config.height), self.scale),
                                   ("points", pw, ph, 1.0),
                                   ("pixels", pw * pixelScale, ph * pixelScale, pixelScale)]
                        .sorted { $0.1 < $1.1 }
                    self.space = 0
                    self.spaceReported = false
                    self.trouble = ""
                }
                update(["screen": true, "screen_error": "", "frame_w": config.width, "frame_h": config.height,
                        "frame_scale": round3(Double(config.width) / Double(points.width)),
                        "display": [box.origin.x, box.origin.y, box.width, box.height]])
                emit(["e": "status", "ax": AXIsProcessTrusted(), "screen": true])
            } catch {
                let why = error.localizedDescription
                let told = frames.sync { () -> Bool in defer { trouble = why }; return trouble == why }
                if !told {
                    update(["screen": false, "screen_error": why])
                    emit(["e": "error", "what": "screen", "message": why])
                    emit(["e": "status", "ax": AXIsProcessTrusted(), "screen": false])
                }
                if frames.sync(execute: { latest != nil }) || CGPreflightScreenCaptureAccess() { startAgain() }
            }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen,
              let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]],
              let info = attachments.first,
              let raw = info[.status] as? Int, SCFrameStatus(rawValue: raw) == .complete,
              let pixels = sample.imageBuffer else { return }
        let now = epoch()
        latest = pixels
        latestAt = now
        lookAtGround()
        let width = Double(CVPixelBufferGetWidth(pixels)), height = Double(CVPixelBufferGetHeight(pixels))
        let dirty = (info[.dirtyRects] as? [NSDictionary] ?? []).compactMap { CGRect(dictionaryRepresentation: $0) }
        if spaces.isEmpty { spaces = [("frame", width, height, scale)] }
        let reachX = dirty.map { Double($0.maxX) }.max() ?? 0, reachY = dirty.map { Double($0.maxY) }.max() ?? 0
        let before = space
        while space < spaces.count - 1 && (reachX > spaces[space].w + 2 || reachY > spaces[space].h + 2) {
            space += 1
        }
        let room = spaces[space]
        var area = 0.0
        for rect in dirty { area += Double(rect.width * rect.height) }
        area = min(1.0, area / max(1.0, room.w * room.h))
        var rects: [[Double]] = dirty.sorted { $0.width * $0.height > $1.width * $1.height }.prefix(6).map {
            [(Double($0.minX) / room.perPoint + displayBox.minX).rounded(),
             (Double($0.minY) / room.perPoint + displayBox.minY).rounded(),
             (Double($0.width) / room.perPoint).rounded(), (Double($0.height) / room.perPoint).rounded()]
        }
        if dirty.isEmpty {  // no rectangles given: treat as a whole new picture
            area = 1.0
            rects = [[displayBox.minX, displayBox.minY, displayBox.width, displayBox.height]]
        }
        guard area > 0.0005 else { return }  // a blinking caret or a ticking clock
        var changes: [String: Any] = ["frame_t": round3(now), "frame_area": round3(area)]
        if space != before || !spaceReported {
            spaceReported = true
            changes["rect_space"] = room.name
            changes["rect_reach"] = [reachX.rounded(), reachY.rounded()]
        }
        if area > 0.05 { changes["big_frame_t"] = round3(now) }
        update(changes)
        emit(["e": "frame", "area": round3(area), "rects": rects, "t": round3(now)])
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        update(["screen": false, "screen_error": error.localizedDescription])
        emit(["e": "error", "what": "screen", "message": error.localizedDescription])
        startAgain()
    }

    /// How light it is where blackbird's animation floats (which is not in these pictures), so that it can be seen on anything.
    func lookAtGround() {
        guard let ground, let pixels = latest, CVPixelBufferLockBaseAddress(pixels, .readOnly) == kCVReturnSuccess else { return }
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        let box = CGRect(x: (ground.minX - displayBox.minX) * scale, y: (ground.minY - displayBox.minY) * scale, width: ground.width * scale, height: ground.height * scale)
            .intersection(CGRect(x: 0, y: 0, width: CVPixelBufferGetWidth(pixels), height: CVPixelBufferGetHeight(pixels)))
        guard !box.isNull, box.width >= 8, box.height >= 8, let base = CVPixelBufferGetBaseAddress(pixels) else { return }  // on another screen
        let row = CVPixelBufferGetBytesPerRow(pixels), bytes = base.assumingMemoryBound(to: UInt8.self)
        var sum = 0, count = 0
        for y in stride(from: Int(box.minY), to: Int(box.maxY), by: 3) {
            for x in stride(from: Int(box.minX), to: Int(box.maxX), by: 3) {
                let at = y * row + x * 4  // blue, green, red
                sum += 11 * Int(bytes[at]) + 59 * Int(bytes[at + 1]) + 30 * Int(bytes[at + 2])
                count += 100
            }
        }
        let light = Double(sum) / Double(max(1, count)) / 255
        guard abs(light - lightThere) > 0.03 else { return }
        lightThere = light
        emit(["e": "ground", "light": round3(light)])
    }

    /// Someone created want-shot: write the newest frame as frame.jpg, then frame.json with their token.
    func serveShot() {
        let want = dir.appendingPathComponent("want-shot")
        guard let token = try? String(contentsOf: want, encoding: .utf8) else { return }
        try? FileManager.default.removeItem(at: want)
        frames.async {
            var reply: [String: Any] = ["token": token.trimmingCharacters(in: .whitespacesAndNewlines)]
            if let pixels = self.latest {
                let image = CIImage(cvPixelBuffer: pixels)
                let jpeg = self.dir.appendingPathComponent("frame.jpg.tmp")
                if let cg = self.context.createCGImage(image, from: image.extent),
                   let out = CGImageDestinationCreateWithURL(jpeg as CFURL, UTType.jpeg.identifier as CFString, 1, nil) {
                    CGImageDestinationAddImage(out, cg, [kCGImageDestinationLossyCompressionQuality: 0.8] as CFDictionary)
                    if CGImageDestinationFinalize(out) {
                        _ = try? FileManager.default.replaceItemAt(self.dir.appendingPathComponent("frame.jpg"), withItemAt: jpeg)
                        reply["ok"] = true
                        reply["w"] = cg.width
                        reply["h"] = cg.height
                        reply["scale"] = round3(self.scale)
                        reply["origin"] = [self.displayBox.minX, self.displayBox.minY]
                        reply["frame_t"] = round3(self.latestAt)
                    }
                }
            }
            if reply["ok"] == nil { reply["ok"] = false; reply["error"] = "no frame yet (Screen Recording off?)" }
            if let data = try? JSONSerialization.data(withJSONObject: reply) {
                let tmp = self.dir.appendingPathComponent("frame.json.tmp")
                if (try? data.write(to: tmp)) != nil {
                    _ = try? FileManager.default.replaceItemAt(self.dir.appendingPathComponent("frame.json"), withItemAt: tmp)
                }
            }
        }
    }

    // MARK: commands

    func readCommands() {
        Thread.detachNewThread {
            while let line = readLine() {
                let parts = line.split(separator: " ")
                if parts.first == "ground" {
                    let at = parts.dropFirst().compactMap { Double($0) }
                    self.frames.async {
                        self.ground = at.count == 4 ? CGRect(x: at[0], y: at[1], width: at[2], height: at[3]) : nil
                        self.lightThere = -1
                        self.lookAtGround()
                    }
                    continue
                }
                guard parts.count == 2, let pid = pid_t(parts[1]) else { continue }
                DispatchQueue.main.async {
                    if parts[0] == "watch" {
                        self.watched.insert(pid)
                        self.observe(pid)
                    } else if parts[0] == "unwatch" {
                        self.watched.remove(pid)
                        if pid != self.front { self.forget(pid) }
                    }
                }
            }
            try? FileManager.default.removeItem(at: self.dir.appendingPathComponent("state.json"))
            exit(0)  // blackbird closed our input: it has gone
        }
    }

    func run() {
        startAccessibility()
        startScreen()
        readCommands()
        if !AXIsProcessTrusted() { emit(["e": "status", "ax": false, "screen": false]) }
        Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { _ in
            self.serveShot()
            self.writeState()
        }
        Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { _ in
            self.writeState(force: true)  // heartbeat: blackbird knows the watcher is alive
            // safety net in case an activation notification was missed
            if let app = NSWorkspace.shared.frontmostApplication { self.frontChanged(app) }
        }
        RunLoop.main.run()
    }
}

@main
struct Main {
    static func main() {
        signal(SIGPIPE, SIG_IGN)
        Watch.shared.run()
    }
}
