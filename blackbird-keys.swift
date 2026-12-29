// blackbird-keys: the system-wide shortcut that turns blackbird --voice's listening on and off.
//
// Either one modifier key tapped twice (--twice fn): macOS has no hotkey for that, so this looks
// at that key's state 40 times a second (see Taps; no permission needed, and it never learns which other
// key was pressed, only that one was). Or a usual hotkey (--key v --mods ctrl,alt), registered with
// macOS (Carbon's RegisterEventHotKey: works whichever app is in front, and needs no Accessibility
// permission). Prints one line per event on stdout:
//   ready                      the shortcut works
//   error <why>                it is not (unknown key, or another app already uses it); then exits
//   down / up                  the shortcut was pressed / released
//   window                     the window's key was tapped twice (--window right-shift)
// Exits when stdin closes, so it never outlives blackbird.
//
// --agent: the background helper started at login (a LaunchAgent). It owns the shortcut and sends
// each press ("down" / "up") to the running blackbird through live/talk.sock; when no blackbird is
// running, a press opens one (Blackbird.app; without it blackbird-popup.command in Terminal).
//
// Usage: blackbird-keys --twice fn [--window right-shift] [--agent]
//        blackbird-keys --key v --mods ctrl,alt [--window right-shift] [--agent]
//        blackbird-keys --twice fn --replay   (for the tests: "seconds held others mods" per line on
//                                            stdin, instead of the keyboard)
// Build: swiftc -O -swift-version 5 -parse-as-library -o blackbird-keys blackbird-keys.swift

import Carbon.HIToolbox
import Cocoa

let KEYS: [String: Int] = {
    var keys: [String: Int] = [
        "space": kVK_Space, "return": kVK_Return, "enter": kVK_Return, "tab": kVK_Tab,
        "escape": kVK_Escape, "esc": kVK_Escape, "delete": kVK_Delete, "backspace": kVK_Delete,
        "`": kVK_ANSI_Grave, "grave": kVK_ANSI_Grave, "-": kVK_ANSI_Minus, "=": kVK_ANSI_Equal,
        "[": kVK_ANSI_LeftBracket, "]": kVK_ANSI_RightBracket, ";": kVK_ANSI_Semicolon,
        "'": kVK_ANSI_Quote, ",": kVK_ANSI_Comma, ".": kVK_ANSI_Period, "/": kVK_ANSI_Slash,
        "\\": kVK_ANSI_Backslash,
        "f1": kVK_F1, "f2": kVK_F2, "f3": kVK_F3, "f4": kVK_F4, "f5": kVK_F5, "f6": kVK_F6,
        "f7": kVK_F7, "f8": kVK_F8, "f9": kVK_F9, "f10": kVK_F10, "f11": kVK_F11, "f12": kVK_F12,
        "f13": kVK_F13, "f14": kVK_F14, "f15": kVK_F15, "f16": kVK_F16, "f17": kVK_F17,
        "f18": kVK_F18, "f19": kVK_F19,
    ]
    let letters: [(String, Int)] = [
        ("a", kVK_ANSI_A), ("b", kVK_ANSI_B), ("c", kVK_ANSI_C), ("d", kVK_ANSI_D), ("e", kVK_ANSI_E),
        ("f", kVK_ANSI_F), ("g", kVK_ANSI_G), ("h", kVK_ANSI_H), ("i", kVK_ANSI_I), ("j", kVK_ANSI_J),
        ("k", kVK_ANSI_K), ("l", kVK_ANSI_L), ("m", kVK_ANSI_M), ("n", kVK_ANSI_N), ("o", kVK_ANSI_O),
        ("p", kVK_ANSI_P), ("q", kVK_ANSI_Q), ("r", kVK_ANSI_R), ("s", kVK_ANSI_S), ("t", kVK_ANSI_T),
        ("u", kVK_ANSI_U), ("v", kVK_ANSI_V), ("w", kVK_ANSI_W), ("x", kVK_ANSI_X), ("y", kVK_ANSI_Y),
        ("z", kVK_ANSI_Z), ("0", kVK_ANSI_0), ("1", kVK_ANSI_1), ("2", kVK_ANSI_2), ("3", kVK_ANSI_3),
        ("4", kVK_ANSI_4), ("5", kVK_ANSI_5), ("6", kVK_ANSI_6), ("7", kVK_ANSI_7), ("8", kVK_ANSI_8),
        ("9", kVK_ANSI_9),
    ]
    for (name, code) in letters { keys[name] = code }
    return keys
}()

/// The keys that can be tapped twice.
let TWICE: [String: Int] = [
    "fn": kVK_Function, "left-shift": kVK_Shift, "right-shift": kVK_RightShift, "left-option": kVK_Option, "right-option": kVK_RightOption,
    "left-cmd": kVK_Command, "right-cmd": kVK_RightCommand, "left-ctrl": kVK_Control, "right-ctrl": kVK_RightControl,
]

/// Tells a key tapped twice from the same key used for typing. Two short taps close together, with no other
/// key, click or modifier in between: "down" and "up" (down as you let go, so that fn for an arrow key or Shift
/// for a capital letter is not taken for it). The second one held: "down" after SURE, "up" when you let go. A third tap is the first of the next two:
/// it does nothing by itself (until 2026-12-28 it opened the window, and turned listening off again on the way there).
struct Taps {
    let GAP = 0.4    // from one press to the next, at most
    let TAP = 0.3    // a press longer than this is no tap
    let SURE = 0.2   // the second press, held this long with nothing typed, is meant
    var held = false, spoiled = false, sent = false
    var count = 0, others: UInt64 = 0, mods = 0, at = -1e9
    var before: UInt64?  // others at the last look: a key that came together with this one is typing too

    /// One look at the keyboard. others: how many keys and clicks there were so far; mods: the other modifiers held.
    /// Only one that comes in addition counts: after a ⌃← that a program pressed, macOS goes on saying ⌃ is held, for minutes.
    mutating func look(_ now: Double, _ down: Bool, _ others: UInt64, _ mods: Int) -> [Bool] {
        var events: [Bool] = []
        defer { before = others }
        if down && !held {
            count = count > 0 && now - at <= GAP && others == self.others && mods & ~self.mods == 0 ? count + 1 : 1
            (held, spoiled, sent, at, self.others, self.mods) = (true, others != before ?? others, false, now, others, mods)
        }
        guard held else { return [] }
        if !sent && (others != self.others || mods & ~self.mods != 0) { spoiled = true }
        if down {
            if !sent && !spoiled && count == 2 && now - at >= SURE {
                sent = true
                events = [true]
            }
            return events
        }
        held = false
        let tap = !spoiled && now - at <= TAP
        if sent { events = [false] } else if tap && count == 2 { events = [true, false] }
        if !tap || count == 2 { count = 0 }
        return events
    }
}

func say(_ line: String) {
    print(line)
    fflush(stdout)
}

let HOME = FileManager.default.homeDirectoryForCurrentUser.path
let DIR = HOME + "/.local/share/blackbird"
let SOCKET = DIR + "/live/talk.sock"
var agent = false
var launchedAt = Date.distantPast

/// One datagram to the running blackbird; false when none is listening.
func tell(_ message: String) -> Bool {
    let fd = socket(AF_UNIX, SOCK_DGRAM, 0)
    guard fd >= 0 else { return false }
    defer { close(fd) }
    var addr = sockaddr_un()
    addr.sun_family = sa_family_t(AF_UNIX)
    let path = Array(SOCKET.utf8CString)
    guard path.count <= MemoryLayout.size(ofValue: addr.sun_path) else { return false }
    withUnsafeMutableBytes(of: &addr.sun_path) { buffer in
        for (i, byte) in path.enumerated() { buffer[i] = UInt8(bitPattern: byte) }
    }
    addr.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
    let sent = message.withCString { text in
        withUnsafePointer(to: &addr) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                sendto(fd, text, strlen(text), 0, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
    }
    return sent >= 0
}

func pressed(_ down: Bool) { pass(on: down ? "down" : "up", opens: down, with: ["--args", "--talk"]) }

/// The window's own key: the running blackbird shows its window or puts it away; else Blackbird.app opens with it.
func window(_ down: Bool) { if down { pass(on: "window", opens: true, with: []) } }

func pass(on event: String, opens: Bool, with arguments: [String]) {
    say(event)
    guard agent else { return }
    if tell(event) || !opens { return }
    if Date().timeIntervalSince(launchedAt) < 15 { return }  // still starting
    launchedAt = Date()
    let open = Process(), app = HOME + "/Applications/Blackbird.app"
    open.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    open.arguments = FileManager.default.fileExists(atPath: app) ? [app] + arguments
        : ["-a", "Terminal", DIR + "/blackbird-popup.command"]  // blackbird's window, else blackbird in Terminal
    try? open.run()
    say("launched")
}

func argument(_ name: String) -> String? {
    let args = CommandLine.arguments
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return args[i + 1]
}

/// The keyboard's state is the same for everybody, so: is this your session, and not the lock screen?
func atTheMac() -> Bool {
    guard let session = CGSessionCopyCurrentDictionary() as? [String: Any] else { return true }
    return session["CGSSessionScreenIsLocked"] as? Bool != true && session[kCGSessionOnConsoleKey as String] as? Bool != false
}

/// A modifier key to look at, and what two taps of it do.
struct Watched {
    let key: CGKeyCode, mine: CGEventFlags, counted: [Int], others: [CGKeyCode], act: (Bool) -> Void
    var taps = Taps()

    init(_ code: Int, _ act: @escaping (Bool) -> Void) {
        key = CGKeyCode(code)
        mine = code == kVK_Function ? .maskSecondaryFn
            : [kVK_Shift, kVK_RightShift].contains(code) ? .maskShift
            : [kVK_Option, kVK_RightOption].contains(code) ? .maskAlternate
            : [kVK_Command, kVK_RightCommand].contains(code) ? .maskCommand : .maskControl
        counted = code == kVK_Function ? [0] : [0, 1, 2]
        others = TWICE.values.filter { $0 != code }.map { CGKeyCode($0) }
        self.act = act
    }
}

/// One look at all of them. typed: keys, clicks and right clicks so far; held: is this key down?
func lookAt(_ keys: inout [Watched], _ now: Double, _ flags: CGEventFlags, _ typed: [UInt64], held: (CGKeyCode) -> Bool) {
    for i in keys.indices {
        let others = keys[i].counted.reduce(UInt64(0)) { $0 + typed[$1] }
        guard keys[i].taps.held || flags.contains(keys[i].mine) else { keys[i].taps.before = others; continue }  // (nearly always: this costs next to nothing)
        let mods = keys[i].others.filter(held).reduce(0) { $0 | 1 << (Int($1) - 50) }
        for down in keys[i].taps.look(now, held(keys[i].key), others, mods) where !down || atTheMac() { keys[i].act(down) }
    }
}

/// Looks at these modifier keys for as long as this runs. hidSystemState: what the keyboard sends, not the keys blackbird types
/// into an app, and without macOS's own "Globe" key event after each tap of fn. Clicks count only for the other keys (⇧ click):
/// blackbird's own are in there, and would hide a tap while it works.
func watchTaps(_ keys: [Watched]) {
    var keys = keys
    let state = CGEventSourceStateID.hidSystemState, kinds: [CGEventType] = [.keyDown, .leftMouseDown, .rightMouseDown]
    let timer = DispatchSource.makeTimerSource(flags: .strict, queue: .main)
    timer.schedule(deadline: .now(), repeating: .milliseconds(24), leeway: .milliseconds(4))
    timer.setEventHandler {
        let flags = CGEventSource.flagsState(state)
        // (the fn flag alone says little: macOS sets it for the arrow keys and F1 to F12 too. The key's own state counts.)
        let typed = kinds.map { UInt64(CGEventSource.counterForEventType(state, eventType: $0)) }
        lookAt(&keys, Double(DispatchTime.now().uptimeNanoseconds) / 1e9, flags, typed) { CGEventSource.keyState(state, key: $0) }
    }
    timer.resume()
    watching = timer
}
var watching: DispatchSourceTimer?

/// The same with looks written down beforehand: prints when each event comes. With several keys, "seconds keys clicks code code …"
/// (the codes of the modifiers held): prints the events only.
func replay(_ keys: [Watched]) {
    var taps = Taps(), keys = keys
    while keys.count > 1, let line = readLine() {
        let look = line.split(separator: " ").compactMap { Double($0) }, held = look.dropFirst(3).map { CGKeyCode($0) }
        var flags = CGEventFlags()
        for code in held { flags.formUnion(Watched(Int(code)) { _ in }.mine) }
        lookAt(&keys, look[0], flags, [UInt64(look[1]), UInt64(look[2]), 0]) { held.contains($0) }
    }
    while let line = readLine() {
        let look = line.split(separator: " ").compactMap { Double($0) }
        guard look.count == 4 else { continue }
        for down in taps.look(look[0], look[1] != 0, UInt64(look[2]), Int(look[3])) { say("\(down ? "down" : "up") \(look[0])") }
    }
}

@main
struct BlackbirdKeys {
    static func main() {
        var watched: [Watched] = []
        if let name = argument("--window")?.lowercased() {
            guard let code = TWICE[name] else {
                say("error unknown key \(name)")
                exit(2)
            }
            watched.append(Watched(code, window))
        }
        if let name = argument("--twice")?.lowercased() {
            guard let code = TWICE[name] else {
                say("error unknown key \(name)")
                exit(2)
            }
            if CommandLine.arguments.contains("--replay") { return replay(watched + [Watched(code, pressed)]) }
            NSApplication.shared.setActivationPolicy(.prohibited)  // no Dock icon, never takes the focus
            agent = CommandLine.arguments.contains("--agent")
            watchTaps(watched + [Watched(code, pressed)])
            run()
        }
        let keyName = (argument("--key") ?? "space").lowercased()
        guard let code = KEYS[keyName] else {
            say("error unknown key \(keyName)")
            exit(2)
        }
        var modifiers: UInt32 = 0
        for name in (argument("--mods") ?? "ctrl,alt").lowercased().split(separator: ",") {
            switch name {
            case "ctrl", "control": modifiers |= UInt32(controlKey)
            case "alt", "option", "opt": modifiers |= UInt32(optionKey)
            case "cmd", "command": modifiers |= UInt32(cmdKey)
            case "shift": modifiers |= UInt32(shiftKey)
            default:
                say("error unknown modifier \(name)")
                exit(2)
            }
        }

        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)  // no Dock icon, never takes the focus

        var kinds = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        agent = CommandLine.arguments.contains("--agent")
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
            pressed(GetEventKind(event) == UInt32(kEventHotKeyPressed))
            return noErr
        }, 2, &kinds, nil, nil)

        var hotKey: EventHotKeyRef?
        let id = EventHotKeyID(signature: OSType(0x736B_7964), id: 1)  // 'skyd'
        let status = RegisterEventHotKey(UInt32(code), modifiers, id, GetApplicationEventTarget(), 0, &hotKey)
        if status != noErr {
            say(status == OSStatus(eventHotKeyExistsErr)
                ? "error another app already uses this shortcut"
                : "error macOS refused the shortcut (\(status))")
            exit(3)
        }
        if !watched.isEmpty { watchTaps(watched) }
        run()
    }

    static func run() -> Never {
        say("ready")
        if agent {
            try? "\(getpid())".write(toFile: DIR + "/live/hotkey-agent.pid", atomically: true, encoding: .utf8)
        } else {
            Thread {
                while readLine() != nil {}
                exit(0)  // blackbird is gone
            }.start()
        }
        NSApplication.shared.run()
        exit(0)
    }
}
