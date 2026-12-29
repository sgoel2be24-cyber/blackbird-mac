// blackbird-pen: what blackbird writes and draws on top of the screen when you ask for it (a label, an arrow, a list with ticks).
//
// It only draws. blackbird-pen.py keeps the drawing in live/pen/items.json (points, from the top left of the main screen):
//   [{"id":"text1","kind":"text","text":"Yes","x":735,"y":90,"anchor":"top","size":26,"color":"#ff3b30","bubble":false}, ...]
// kinds: text, list (title, items [{"text","done"}]), circle, box, line, arrow, path, hand (a clock's; text hour|minute|second). It redraws whenever that file is replaced.
// Every click goes through it, it takes no keyboard and needs no permission.
//   blackbird-pen FOLDER PID        the folder with items.json; ends with that program (blackbird)
//   blackbird-pen --picture FILE WIDTH HEIGHT < items.json      draws into a picture instead (to look at it without a screen)
//
// Build: swiftc -O -swift-version 5 -parse-as-library -o blackbird-pen blackbird-pen.swift

import Cocoa

struct Entry: Decodable { var text: String; var done: Bool? }
struct Item: Decodable {
    var id: String, kind: String
    var text: String?, title: String?, items: [Entry]?
    var x: Double?, y: Double?, w: Double?, h: Double?, r: Double?
    var points: [[Double]]?
    var anchor: String?, place: String?, color: String?, font: String?
    var size: Double?, width: Double?
    var bubble: Bool?, fill: Bool?, underline: Bool?
}

func ink(_ hex: String?, _ other: NSColor) -> NSColor {
    guard let hex, hex.hasPrefix("#"), hex.count == 7, let v = UInt32(hex.dropFirst(), radix: 16) else { return other }
    return NSColor(srgbRed: CGFloat(v >> 16 & 255) / 255, green: CGFloat(v >> 8 & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1)
}

final class Sheet: NSView {
    var items: [Item] = []
    override var isFlipped: Bool { true }

    private func words(_ item: Item, _ text: String, size: CGFloat, color: NSColor, bold: Bool = true) -> NSAttributedString {
        let font = item.font.flatMap { NSFont(name: $0, size: size) } ?? NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .medium)
        let style = NSMutableParagraphStyle()
        style.alignment = item.kind == "list" ? .left : .center
        var looks: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color, .paragraphStyle: style]
        if item.underline == true { looks[.underlineStyle] = NSUnderlineStyle.single.rawValue }
        if item.bubble != true && item.kind == "text" {  // on its own over anything: a soft edge keeps it readable
            let shade = NSShadow()
            shade.shadowColor = (color.brightnessOnDark > 0.55 ? NSColor.black : NSColor.white).withAlphaComponent(0.75)
            shade.shadowBlurRadius = max(3, size / 10)
            looks[.shadow] = shade
        }
        return NSAttributedString(string: text, attributes: looks)
    }

    /// Where a block of this size goes: about its point, one below the other when they share a place, and always on the screen.
    private var taken: [String: CGFloat] = [:]
    private func spot(_ item: Item, _ size: NSSize) -> NSRect {
        let x = CGFloat(item.x ?? Double(bounds.midX)), y = CGFloat(item.y ?? 90)
        var box: NSRect
        switch item.anchor ?? "center" {
        case "top": box = NSRect(x: x - size.width / 2, y: y, width: size.width, height: size.height)
        case "above": box = NSRect(x: x - size.width / 2, y: y - size.height, width: size.width, height: size.height)
        case "left": box = NSRect(x: x, y: y - size.height / 2, width: size.width, height: size.height)
        case "right": box = NSRect(x: x - size.width, y: y - size.height / 2, width: size.width, height: size.height)
        case "corner": box = NSRect(x: x, y: y, width: size.width, height: size.height)
        default: box = NSRect(x: x - size.width / 2, y: y - size.height / 2, width: size.width, height: size.height)
        }
        if let place = item.place {
            if let below = taken[place], box.minY < below { box.origin.y = below }
            taken[place] = box.maxY + 10
        }
        box.origin.x = min(max(box.minX, 8), max(8, bounds.width - size.width - 8))
        box.origin.y = min(max(box.minY, 34), max(34, bounds.height - size.height - 8))
        return box
    }

    private func paper(_ box: NSRect, round: CGFloat) {
        NSColor(srgbRed: 0.09, green: 0.095, blue: 0.11, alpha: 0.94).setFill()
        NSBezierPath(roundedRect: box, xRadius: round, yRadius: round).fill()
        NSColor(white: 1, alpha: 0.14).setStroke()
        NSBezierPath(roundedRect: box.insetBy(dx: 0.5, dy: 0.5), xRadius: round, yRadius: round).stroke()
    }

    private func write(_ item: Item) {
        let size = CGFloat(item.size ?? 24), bubble = item.bubble == true
        let text = words(item, item.text ?? "", size: size, color: ink(item.color, .white))
        let room = NSSize(width: bounds.width * (size > 60 ? 0.94 : 0.6), height: bounds.height)
        var need = text.boundingRect(with: room, options: [.usesLineFragmentOrigin, .usesFontLeading]).size
        need = NSSize(width: ceil(need.width) + 2, height: ceil(need.height))
        let side: CGFloat = bubble ? max(12, size * 0.6) : 4, top: CGFloat = bubble ? max(7, size * 0.32) : 2
        let box = spot(item, NSSize(width: need.width + 2 * side, height: need.height + 2 * top))
        if bubble { paper(box, round: min(box.height / 2, 16)) }
        text.draw(with: box.insetBy(dx: side, dy: top), options: [.usesLineFragmentOrigin, .usesFontLeading])
    }

    private func list(_ item: Item) {
        let size = CGFloat(item.size ?? 16), tick = size * 1.15, gap = size * 0.55, side = size * 1.1
        let widest = min(bounds.width * 0.36, size * 26)
        let title = item.title.flatMap { $0.isEmpty ? nil : words(item, $0, size: size * 1.15, color: .white) }
        let rows = (item.items ?? []).map { ($0, words(item, $0.text, size: size, color: $0.done == true ? NSColor(white: 1, alpha: 0.6) : .white, bold: false)) }
        func need(_ text: NSAttributedString, _ width: CGFloat) -> NSSize {
            let box = text.boundingRect(with: NSSize(width: width, height: 2000), options: [.usesLineFragmentOrigin, .usesFontLeading]).size
            return NSSize(width: ceil(box.width) + 2, height: ceil(box.height))
        }
        let head = title.map { need($0, widest) } ?? .zero, sizes = rows.map { need($0.1, widest - tick - gap) }
        let wide = max(head.width, (sizes.map(\.width).max() ?? 0) + tick + gap) + 2 * side
        let high = head.height + (title == nil ? 0 : gap * 1.4) + sizes.map(\.height).reduce(0, +) + gap * CGFloat(max(0, rows.count - 1)) + 2 * size * 0.9
        let box = spot(item, NSSize(width: wide, height: high))
        paper(box, round: 14)
        var y = box.minY + size * 0.9
        if let title { title.draw(with: NSRect(x: box.minX + side, y: y, width: head.width, height: head.height), options: [.usesLineFragmentOrigin, .usesFontLeading]); y += head.height + gap * 1.4 }
        for (i, row) in rows.enumerated() {
            let ring = NSRect(x: box.minX + side, y: y + 1, width: tick, height: tick)
            if row.0.done == true {
                NSColor(srgbRed: 0.27, green: 0.78, blue: 0.5, alpha: 1).setFill()
                NSBezierPath(ovalIn: ring).fill()
                let mark = NSBezierPath()
                mark.move(to: NSPoint(x: ring.minX + tick * 0.27, y: ring.minY + tick * 0.52))
                mark.line(to: NSPoint(x: ring.minX + tick * 0.44, y: ring.minY + tick * 0.69))
                mark.line(to: NSPoint(x: ring.minX + tick * 0.74, y: ring.minY + tick * 0.34))
                mark.lineWidth = tick * 0.12
                mark.lineCapStyle = .round
                mark.lineJoinStyle = .round
                NSColor.white.setStroke()
                mark.stroke()
            } else {
                NSColor(white: 1, alpha: 0.45).setStroke()
                let circle = NSBezierPath(ovalIn: ring.insetBy(dx: 1, dy: 1))
                circle.lineWidth = 1.6
                circle.stroke()
            }
            row.1.draw(with: NSRect(x: ring.maxX + gap, y: y, width: sizes[i].width, height: sizes[i].height), options: [.usesLineFragmentOrigin, .usesFontLeading])
            y += sizes[i].height + gap
        }
    }

    private func stroke(_ item: Item) {
        let color = ink(item.color, NSColor(srgbRed: 1, green: 0.27, blue: 0.23, alpha: 1)), wide = CGFloat(item.width ?? 4)
        let path = NSBezierPath()
        path.lineWidth = wide
        path.lineCapStyle = .round
        path.lineJoinStyle = .round
        let points = (item.points ?? []).filter { $0.count >= 2 }.map { NSPoint(x: $0[0], y: $0[1]) }
        switch item.kind {
        case "circle":
            let r = item.r ?? 40
            path.appendOval(in: NSRect(x: (item.x ?? 0) - r, y: (item.y ?? 0) - (item.h.map { $0 / 2 } ?? r), width: 2 * r, height: item.h ?? 2 * r))
        case "box":
            path.appendRoundedRect(NSRect(x: item.x ?? 0, y: item.y ?? 0, width: item.w ?? 80, height: item.h ?? 50), xRadius: 7, yRadius: 7)
        default:
            guard let first = points.first, points.count > 1 else { return }
            if item.kind == "hand" {  // a clock's: where it is now
                let now = Calendar.current.dateComponents([.hour, .minute, .second], from: Date())
                let h = Double(now.hour ?? 0), m = Double(now.minute ?? 0), s = Double(now.second ?? 0)
                let turn = 2 * Double.pi * (item.text == "second" ? s / 60 : item.text == "minute" ? (m + s / 60) / 60 : (h.truncatingRemainder(dividingBy: 12) + m / 60) / 12)
                let long = hypot(points[1].x - first.x, points[1].y - first.y)
                path.move(to: first)
                path.line(to: NSPoint(x: first.x + sin(turn) * long, y: first.y - cos(turn) * long))
                break
            }
            path.move(to: first)
            points.dropFirst().forEach { path.line(to: $0) }
            if item.kind == "arrow", let tip = points.last {
                let from = points[points.count - 2], angle = atan2(tip.y - from.y, tip.x - from.x), long = max(13, wide * 3.6)
                for side in [CGFloat.pi * 0.84, -CGFloat.pi * 0.84] {
                    path.move(to: tip)
                    path.line(to: NSPoint(x: tip.x + cos(angle + side) * long, y: tip.y + sin(angle + side) * long))
                }
            }
        }
        if item.fill == true { color.withAlphaComponent(item.kind == "box" || item.kind == "circle" ? 1 : 0).setFill(); path.fill() }
        NSGraphicsContext.current?.saveGraphicsState()
        let shade = NSShadow()
        shade.shadowColor = NSColor.black.withAlphaComponent(0.35)
        shade.shadowBlurRadius = 3
        shade.set()
        color.setStroke()
        path.stroke()
        NSGraphicsContext.current?.restoreGraphicsState()
        if let text = item.text, !text.isEmpty, item.kind == "box" || item.kind == "circle" {
            let r = item.r ?? 0, box = item.kind == "box" ? NSRect(x: item.x ?? 0, y: item.y ?? 0, width: item.w ?? 80, height: item.h ?? 50)
                : NSRect(x: (item.x ?? 0) - r, y: (item.y ?? 0) - r, width: 2 * r, height: 2 * r)
            let inside = item.fill == true ? (color.brightnessOnDark > 0.6 ? NSColor.black : .white) : color
            let label = words(item, text, size: CGFloat(item.size ?? 18), color: inside), need = label.boundingRect(with: NSSize(width: box.width - 10, height: 1000), options: [.usesLineFragmentOrigin, .usesFontLeading])
            label.draw(with: NSRect(x: box.minX + 5, y: box.midY - need.height / 2, width: box.width - 10, height: need.height), options: [.usesLineFragmentOrigin, .usesFontLeading])
        }
    }

    override func draw(_ dirty: NSRect) {
        taken = [:]
        for item in items where !["text", "list"].contains(item.kind) { stroke(item) }  // words lie on top
        for item in items { item.kind == "text" ? write(item) : item.kind == "list" ? list(item) : () }
    }
}

extension NSColor {
    var brightnessOnDark: CGFloat {
        guard let c = usingColorSpace(.sRGB) else { return 1 }
        return 0.3 * c.redComponent + 0.59 * c.greenComponent + 0.11 * c.blueComponent
    }
}

func read(_ data: Data?) -> [Item] {
    data.flatMap { try? JSONDecoder().decode([Item].self, from: $0) } ?? []
}

final class Pen: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

@main
enum Main {
    static func main() {
        let args = CommandLine.arguments
        if args.count >= 5, args[1] == "--picture", let w = Double(args[3]), let h = Double(args[4]) {
            let sheet = Sheet(frame: NSRect(x: 0, y: 0, width: w, height: h))
            sheet.items = read(FileHandle.standardInput.readDataToEndOfFile())
            guard let picture = sheet.bitmapImageRepForCachingDisplay(in: sheet.bounds) else { exit(1) }
            sheet.cacheDisplay(in: sheet.bounds, to: picture)
            guard let png = picture.representation(using: .png, properties: [:]) else { exit(1) }
            try? png.write(to: URL(fileURLWithPath: args[2]))
            exit(0)
        }
        guard args.count >= 3, let owner = pid_t(args[2]) else { exit(2) }
        let folder = args[1], file = URL(fileURLWithPath: folder).appendingPathComponent("items.json")
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let screen = NSScreen.screens.first?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let panel = Pen(contentRect: screen, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.level = .statusBar
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        let sheet = Sheet(frame: NSRect(origin: .zero, size: screen.size))
        panel.contentView = sheet

        func show() {
            sheet.items = read(try? Data(contentsOf: file))
            if sheet.items.isEmpty { panel.orderOut(nil); return }
            if let now = NSScreen.screens.first?.frame, now != panel.frame { panel.setFrame(now, display: false) }
            sheet.needsDisplay = true
            panel.orderFrontRegardless()
        }
        let clock = Timer(timeInterval: 0.5, repeats: true) { _ in
            if sheet.items.contains(where: { $0.kind == "hand" }) { sheet.needsDisplay = true }
        }
        RunLoop.main.add(clock, forMode: .common)
        let door = open(folder, O_EVTONLY)
        guard door >= 0 else { exit(2) }
        let changed = DispatchSource.makeFileSystemObjectSource(fileDescriptor: door, eventMask: .write, queue: .main)
        changed.setEventHandler(handler: show)
        changed.resume()
        let ended = DispatchSource.makeProcessSource(identifier: owner, eventMask: .exit, queue: .main)
        ended.setEventHandler { exit(0) }
        ended.resume()
        if kill(owner, 0) != 0 { exit(0) }
        show()
        app.run()
        _ = (changed, ended)
    }
}
