// blackbird-bar: the small bar under the menu bar while blackbird listens or works, instead of its window.
//
// It only draws. blackbird-window.py (Bar) decides what it says and sends it as lines of JSON on stdin; each line holds only what changed:
//   {"shown":true,"text":"Open YouTube","lamp":"instant","soft":false,"level":0.2,"buttons":["Yes","No"],"through":true}
// lamp: listening, instant, Haiku, Opus, good, bad or "" (none). through: clicks go to what is under the bar.
// It also draws the animation that floats over your windows while blackbird listens and works (Glow), in the same program, so that the
// screen watcher leaves both out of its pictures:
//   {"glow":"work","shape":"veil","color":"mist","spot":"corner","dark":true}
// With {"plain":true} what there is to read stands next to it, in its color and with no box (Word); the bar is only for who wants to see every step.
// glow: listen, work or "" (it dissolves). dark: what is under it is dark. It prints {"at":[x,y,width,height]} where it is, and {"at":[]} once it has gone.
// --picture FILE draws what comes in into one picture instead (to look at it without a screen); --glow FILE does that with the animation.
// It prints {"press":"Yes"} for a button and {"press":""} for a click on the bar. Exits when stdin closes.
// It needs no permission, takes no keyboard, and is a program of its own so that changing it never costs Blackbird.app its permissions.
//
// Build: swiftc -O -swift-version 5 -parse-as-library -o blackbird-bar blackbird-bar.swift

import Cocoa
import Metal
import QuartzCore

let ORANGE = NSColor(red: 1, green: 0.54, blue: 0.3, alpha: 1)
let LAMPS: [String: NSColor] = ["listening": ORANGE, "instant": ORANGE, "Haiku": NSColor(white: 0.82, alpha: 1), "Opus": NSColor(red: 0.72, green: 0.65, blue: 1, alpha: 1),
                                "good": NSColor(red: 0.44, green: 0.83, blue: 0.62, alpha: 1), "bad": NSColor(red: 1, green: 0.56, blue: 0.52, alpha: 1)]
let FONT = NSFont.systemFont(ofSize: 12.5, weight: .medium), WIDEST: CGFloat = 420, LOWEST: CGFloat = 26, SIDE: CGFloat = 12

final class Bar: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class Face: NSView {
    var text = "", lamp = "", soft = false, level: CGFloat = 0, buttons: [String] = []
    var heights: [CGFloat] = [0.15, 0.15, 0.15, 0.15]
    var spots: [(NSRect, String)] = []
    var dragged = false
    override var isFlipped: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    var words: NSAttributedString {
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byWordWrapping
        return NSAttributedString(string: text, attributes: [.font: FONT, .foregroundColor: NSColor(white: 1, alpha: soft ? 0.62 : 0.96), .paragraphStyle: style])
    }
    var lampWidth: CGFloat { lamp == "listening" ? 19 : lamp.isEmpty ? 0 : 8 }
    func width(of button: String) -> CGFloat { ceil((button as NSString).size(withAttributes: [.font: FONT]).width) + 20 }

    /// How big it has to be, and where the words go.
    func measure() -> (size: NSSize, words: NSRect) {
        let left = SIDE + lampWidth + (lamp.isEmpty || text.isEmpty ? 0 : 8), right = buttons.reduce(CGFloat(0)) { $0 + width(of: $1) + 6 }
        guard !text.isEmpty else { return (NSSize(width: left + right + SIDE, height: LOWEST), .zero) }
        let room = WIDEST - left - right - SIDE
        var box = words.boundingRect(with: NSSize(width: room, height: 1000), options: [.usesLineFragmentOrigin, .usesFontLeading]).size
        box = NSSize(width: min(room, ceil(box.width) + 1), height: min(ceil(box.height), 64))  // four lines; the rest is in the window
        let height = max(LOWEST, box.height + 11)
        return (NSSize(width: left + box.width + right + SIDE, height: height), NSRect(x: left, y: (height - box.height) / 2, width: box.width, height: box.height))
    }

    override func draw(_ dirty: NSRect) {
        let place = measure().words, middle = bounds.midY
        NSColor(red: 0.09, green: 0.095, blue: 0.11, alpha: 0.95).setFill()
        let round = min(bounds.height / 2, 13)
        NSBezierPath(roundedRect: bounds, xRadius: round, yRadius: round).fill()
        NSColor(white: 1, alpha: 0.16).setStroke()
        NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: round, yRadius: round).stroke()
        (LAMPS[lamp] ?? .clear).setFill()
        if lamp == "listening" {  // four strokes that follow your voice
            for (i, height) in heights.enumerated() {
                let tall = 3 + height * 11
                NSBezierPath(roundedRect: NSRect(x: SIDE + CGFloat(i) * 5, y: middle - tall / 2, width: 3, height: tall), xRadius: 1.5, yRadius: 1.5).fill()
            }
        } else if !lamp.isEmpty {
            let dot = NSRect(x: SIDE, y: (text.isEmpty ? middle : min(middle, place.minY + 8)) - 4, width: 8, height: 8)
            (lamp == "Opus" ? NSBezierPath(roundedRect: dot, xRadius: 2, yRadius: 2) : NSBezierPath(ovalIn: dot)).fill()
        }
        words.draw(with: place, options: [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine])
        spots = []
        var x = bounds.maxX - 6
        for (i, name) in buttons.enumerated().reversed() {
            let wide = width(of: name), box = NSRect(x: x - wide, y: middle - 9.5, width: wide, height: 19)
            (i == 0 ? ORANGE : NSColor(white: 1, alpha: 0.16)).setFill()
            NSBezierPath(roundedRect: box, xRadius: 9.5, yRadius: 9.5).fill()
            let label = NSAttributedString(string: name, attributes: [.font: FONT, .foregroundColor: i == 0 ? NSColor(red: 0.15, green: 0.07, blue: 0.04, alpha: 1) : .white])
            label.draw(at: NSPoint(x: box.midX - label.size().width / 2, y: box.midY - label.size().height / 2))
            spots.append((box, name))
            x -= wide + 6
        }
    }

    override func mouseDown(with event: NSEvent) {
        dragged = false
        let from = window?.frame.origin
        window?.performDrag(with: event)
        DispatchQueue.main.async { [self] in  // performDrag comes back when the button is up
            guard let now = window?.frame.origin, let from else { return }
            if abs(now.x - from.x) + abs(now.y - from.y) > 3 { (NSApp.delegate as? Keeper)?.moved(); return }
            let at = convert(event.locationInWindow, from: nil)
            press(spots.first { $0.0.insetBy(dx: -3, dy: -5).contains(at) }?.1 ?? "")
        }
    }

}

// MARK: the animation

/// Fine dots in the shape of a shell, a ring or a ball, all moved on the graphics chip: the program only counts the time.
/// window/glow.js draws the same three in the settings; change both together.
let DOTS = """
#include <metal_stdlib>
using namespace metal;
struct Look { float4 light, shade; float t, voice, work, gone, px, strength, drift, lively, fit; int shape; float4 past[8]; };
struct Dot { float4 at [[position]]; float size [[point_size]]; float a; float h; };
static float4 m289(float4 x) { return x - floor(x / 289.) * 289.; }
static float3 m289(float3 x) { return x - floor(x / 289.) * 289.; }
static float4 pm(float4 x) { return m289((x * 34. + 1.) * x); }
static float sn(float3 v) {
  const float2 C = float2(1. / 6., 1. / 3.); const float4 D = float4(0., .5, 1., 2.);
  float3 i = floor(v + dot(v, C.yyy)), x0 = v - i + dot(i, C.xxx), g = step(x0.yzx, x0.xyz), l = 1. - g, i1 = min(g.xyz, l.zxy), i2 = max(g.xyz, l.zxy);
  float3 x1 = x0 - i1 + C.xxx, x2 = x0 - i2 + 2. * C.xxx, x3 = x0 - 1. + 3. * C.xxx; i = m289(i);
  float4 p = pm(pm(pm(i.z + float4(0., i1.z, i2.z, 1.)) + i.y + float4(0., i1.y, i2.y, 1.)) + i.x + float4(0., i1.x, i2.x, 1.));
  float3 ns = (1. / 7.) * D.wyz - D.xzx; float4 j = p - 49. * floor(p * ns.z * ns.z), x_ = floor(j * ns.z), y_ = floor(j - 7. * x_), x = x_ * ns.x + ns.yyyy, y = y_ * ns.x + ns.yyyy, h = 1. - abs(x) - abs(y);
  float4 b0 = float4(x.xy, y.xy), b1 = float4(x.zw, y.zw), s0 = floor(b0) * 2. + 1., s1 = floor(b1) * 2. + 1., sh = -step(h, float4(0.));
  float4 a0 = b0.xzyw + s0.xzyw * sh.xxyy, a1 = b1.xzyw + s1.xzyw * sh.zzww;
  float3 p0 = float3(a0.xy, h.x), p1 = float3(a0.zw, h.y), p2 = float3(a1.xy, h.z), p3 = float3(a1.zw, h.w);
  float4 n = 1.79284291400159 - .85373472095314 * float4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)); p0 *= n.x; p1 *= n.y; p2 *= n.z; p3 *= n.w;
  float4 m = max(.6 - float4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.); m *= m;
  return 42. * dot(m * m, float4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}
static float3 vn(float3 p) { return float3(sn(p), sn(p + float3(17.3, 4.1, 9.2)), sn(p + float3(-8.7, 31.4, 2.6))); }
static float3x3 ry(float a) { float c = cos(a), s = sin(a); return float3x3(float3(c, 0., -s), float3(0., 1., 0.), float3(s, 0., c)); }
static float3x3 rx(float a) { float c = cos(a), s = sin(a); return float3x3(float3(1., 0., 0.), float3(0., c, s), float3(0., -s, c)); }
// What of your voice is at this place: all of the shape swells at once, and every syllable runs through it as a wave, from one end (0) to the other (1) in 0.6 s.
static float heard(float ago, constant Look &k) {
  float x = clamp(ago, 0., 1.) * 18.; int i = int(x);
  return .4 * k.voice + .75 * mix(k.past[i / 4][i % 4], k.past[(i + 1) / 4][(i + 1) % 4], smoothstep(0., 1., x - float(i)));
}
static float3 fold(float3 p, float t, float wave, constant Look &k) {
  float3 w = vn(p * .55 + float3(0., t * .5, 0.)), d = vn(p * .74 + w * .24 + float3(t * .4, 0., -t * .3));
  return p * (1. + wave * (.09 * (.5 + .5 * k.lively) + .08 * k.lively * sn(p * 1.15 + k.t * .9))) + d * (.17 + .05 * k.work + .05 * k.lively * k.voice);
}
static float3 dune(float3 p, float t, constant Look &k) {
  float n = sn(p * .72 + vn(p * .5 + t * .3) * .40 + float3(0., t * .35, t * .2)), wave = heard(p.y * .42 + .5, k);
  return p * (1. - (.40 - .06 * k.voice) * smoothstep(-.25, .85, n) + wave * (.06 * (.5 + .5 * k.lively) + .09 * k.lively * sn(p * 1.1 + k.t * .9)));
}
vertex Dot dots(uint id [[vertex_id]], constant float4 *all [[buffer(0)]], constant Look &k [[buffer(1)]]) {
  float4 q = all[id]; float t = k.t, rnd = q.w, a, h; float3 p; Dot out;
  float more = max(k.work, k.voice) + k.voice * (.5 * k.work + .6 * (k.lively - 1.));  // you talk while it works: that shows on top
  if (k.shape == 0) {  // veil: a shell whose rim is bright because you look along it there
    float3x3 m = ry(t * .09) * rx(.35); float3 n = m * q.xyz; float wave = heard(q.y * .5 + .5, k); p = m * fold(q.xyz, t * .34, wave, k);
    float rim = pow(max(0., 1. - abs(n.z)), 1.35); a = (.05 + .46 * rim * (.75 + .25 * k.work)) * (1. + .75 * wave); h = rim * .75 + .3 * rnd + .25 * wave; p *= .655 + .045 * more + .01 * k.voice;
  } else if (k.shape == 1) {  // drift: veils around a ring, one part of it bright
    float th = q.x * 6.2831853, v = q.y * 2. - 1., tt = t * .3; float3 c = float3(cos(th), sin(th), 0.), o = float3(c.xy * 1.05, v * .62), w = vn(o + float3(0., 0., tt));
    float wave = heard(abs(atan2(c.x, -c.y)) / 3.1415927, k);  // from the bottom, up both sides
    float r = .65 + .03 * more + .075 * v * (1. + .7 * wave) + (.15 - .04 * wave) * w.x + .03 * sn(o * 1.9 - tt * 1.3) + wave * (.045 * (.5 + .5 * k.lively) + .055 * k.lively * sn(float3(c.xy * 1.1, t * .9)));
    p = c * r; p.z = .2 * w.y + .1 * v; p.xy += .03 * vn(o * 1.6 + tt).xy; p = rx(-.18) * p;
    float run = max(0., .5 + .5 * cos(th - t * (.22 + .16 * k.work) + .7 * sin(t * .13))), grain = .4 + .6 * rnd;
    a = mix(mix(.045, .40, pow(run, 1.8)) * grain, .26 * grain, .55 * k.voice) * (1. + .8 * wave); h = run * .75 + .3 * rnd + .25 * wave;
  } else {  // dune: a ball of sand under a slow light
    float3 s = q.xyz; float3x3 m = ry(t * .07) * rx(.25); float tt = t * .42, e = .035; float3 o = dune(s, tt, k);
    float3 u = normalize(cross(s, abs(s.y) < .9 ? float3(0., 1., 0.) : float3(1., 0., 0.))), v = cross(s, u);
    float3 n = normalize(cross(dune(normalize(s + u * e), tt, k) - o, dune(normalize(s + v * e), tt, k) - o)); if (dot(n, s) < 0.) n = -n;
    p = m * o; n = m * n; float lit = max(dot(n, normalize(float3(-.55 + .35 * sin(t * .16), .62, .55))), 0.), rim = pow(1. - max(n.z, 0.), 3.);
    a = smoothstep(-.06, .22, n.z) * (.07 + .62 * lit * lit + .16 * rim) * (.35 + .65 * rnd) * (1. + .8 * heard(s.y * .42 + .5, k)); h = lit * .85 + .2 * rnd; p *= .755 + .045 * more;
  }
  float go = smoothstep(rnd * .45, 1., k.gone); p += k.drift * go * go * (vn(p * 1.7 + 3.) * .55 + normalize(p + 1e-4) * .35); a *= 1. - smoothstep(.1, .95, go);
  float z = 1. + p.z * .16; out.at = float4(p.xy * z * .98 * k.fit, 0., 1.);
  out.size = max(k.px * (k.shape == 2 ? .0040 : .0038) * (.75 + .5 * rnd) * z, 1.1) + .6; out.a = a * k.strength; out.h = clamp(h, 0., 1.); return out;
}
fragment float4 dye(Dot in [[stage_in]], float2 c [[point_coord]], constant Look &k [[buffer(1)]]) {
  float m = in.a * (1. - smoothstep(.55, 1., length(c - .5) * 2.)); float4 tone = mix(k.shade, k.light, in.h); return float4(tone.rgb * m, m * tone.a);
}
"""

struct Look {
    var light = SIMD4<Float>(), shade = SIMD4<Float>()
    var t: Float = 0, voice: Float = 0, work: Float = 0, gone: Float = 1, px: Float = 0, strength: Float = 1, drift: Float = 1, lively: Float = 1, fit: Float = 1
    var shape: Int32 = 0
    var past: (SIMD4<Float>, SIMD4<Float>, SIMD4<Float>, SIMD4<Float>, SIMD4<Float>, SIMD4<Float>, SIMD4<Float>, SIMD4<Float>) = (.zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero)
}

func ease(_ was: Float, _ goal: Float, _ dt: Float, _ seconds: Float) -> Float { was + (goal - was) * (1 - exp(-dt / seconds)) }

/// How strongly it follows your voice: how much further each wave goes, how far up it lifts quiet words, and how much more it gives when you begin again.
let MOTIONS: [String: (more: Float, lift: Float, again: Float)] = ["gentle": (1, 1, 0), "lively": (1.7, 0.75, 0.35), "strong": (2.5, 0.6, 0.6)]

/// How it moves: with your syllables (quickly up, gently down), and as a whole faster while you talk than while you say nothing. The same
/// while it works: you go on talking then.
struct Moves {
    var look = Look(), swell: Float = 0, clock: Float = 0, motion = MOTIONS["lively"]!
    var silent: Float = 9, again: Float = 0  // for how long you said nothing, and how fresh the beginning after that is
    var trail = [Float](repeating: 0, count: 66)  // how loud you were, 60 times a second, the newest first

    mutating func step(_ dt: Float, state: String, loud: Float, still: Bool) {
        let said = pow(loud, motion.lift)
        if loud > 0.2 && silent > 0.45 { again = 1 }
        silent = loud > 0.2 ? 0 : silent + dt
        again = ease(again, 0, dt, 0.5)
        let voice = state.isEmpty ? 0 : still ? min(loud, 0.25) : said * (1 + motion.again * again)
        look.lively = ease(look.lively, still ? 1 : motion.more, dt, 0.3)
        look.voice = ease(look.voice, voice, dt, voice > look.voice ? 0.06 : 0.24)
        swell = ease(swell, voice, dt, voice > swell ? 0.35 : 0.9)
        look.work = ease(look.work, state == "work" ? 1 : 0, dt, 1.0)
        look.t += dt * (still ? 0.15 : max(0.55 + (0.95 + 0.4 * motion.more) * swell, 0.55 + 0.45 * look.work))
        look.drift = still ? 0 : 1
        clock += dt * 60
        while clock >= 1 { trail.insert(still ? 0 : look.voice, at: 0); trail.removeLast(); clock -= 1 }
        withUnsafeMutableBytes(of: &look.past) { room in
            let past = room.bindMemory(to: Float.self)
            for i in 0..<32 {
                let at = Float(i) * 2 + clock, n = Int(at)
                past[i] = trail[n] + (trail[n + 1] - trail[n]) * (at - Float(n))
            }
        }
    }
}

let SHAPES = ["veil", "drift", "dune"]
/// Two tones for something dark underneath, and two for something light.
let TONES: [String: [Int]] = ["moon": [0xF4F5F7, 0x8D949F, 0x2A2D33, 0x7D838D], "mist": [0xCFE0EE, 0x6D8BA6, 0x2F4A63, 0x86A0B6], "sage": [0xD3E4D6, 0x759A83, 0x2F5040, 0x87A694],
                              "dawn": [0xF6DCCB, 0xC08F7C, 0x7A4636, 0xC49A88], "lilac": [0xDDD6F0, 0x8D81B8, 0x4B3F78, 0x9D93C0], "lagoon": [0xC4E6E4, 0x5B999F, 0x1F565C, 0x7DB0B4]]

/// Draws one picture of it, on the screen or into memory.
final class Painter {
    let device: MTLDevice, queue: MTLCommandQueue, pipe: MTLRenderPipelineState
    var meshes: [MTLBuffer] = []
    static let MOST = [14000, 14000, 26000]

    init?() {
        guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue(), let library = try? device.makeLibrary(source: DOTS, options: nil) else { return nil }
        let plan = MTLRenderPipelineDescriptor()
        plan.vertexFunction = library.makeFunction(name: "dots")
        plan.fragmentFunction = library.makeFunction(name: "dye")
        let into = plan.colorAttachments[0]!
        into.pixelFormat = .bgra8Unorm
        into.isBlendingEnabled = true
        (into.sourceRGBBlendFactor, into.sourceAlphaBlendFactor) = (.one, .one)
        (into.destinationRGBBlendFactor, into.destinationAlphaBlendFactor) = (.oneMinusSourceAlpha, .oneMinusSourceAlpha)
        guard let pipe = try? device.makeRenderPipelineState(descriptor: plan) else { return nil }
        (self.device, self.queue, self.pipe) = (device, queue, pipe)
        var seed = SystemRandomNumberGenerator()
        for (shape, count) in Painter.MOST.enumerated() {
            var dots = (0..<count).map { i -> SIMD4<Float> in
                let rnd = Float.random(in: 0...1, using: &seed)
                if shape == 1 { return SIMD4(Float.random(in: 0...1, using: &seed), Float.random(in: 0...1, using: &seed), 0, rnd) }
                // the shell has them evenly, the sand has not
                let y = shape == 0 ? 1 - 2 * (Float(i) + 0.5) / Float(count) : Float.random(in: -1...1, using: &seed)
                let round = shape == 0 ? Float((Double(i) * 2.399963229728653).truncatingRemainder(dividingBy: 2 * .pi)) : Float.random(in: 0...(2 * .pi), using: &seed)
                let wide = max(0, 1 - y * y).squareRoot()
                return SIMD4(cos(round) * wide, y, sin(round) * wide, rnd)
            }
            dots.shuffle(using: &seed)  // so that the first few thousand already show the whole shape
            guard let mesh = device.makeBuffer(bytes: dots, length: dots.count * 16, options: .storageModeShared) else { return nil }
            meshes.append(mesh)
        }
    }

    func paint(_ look: Look, color: String, dark: Float, onto texture: MTLTexture, then show: MTLDrawable? = nil, wait: Bool = false) {
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = texture
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        guard let orders = queue.makeCommandBuffer(), let brush = orders.makeRenderCommandEncoder(descriptor: pass) else { return }
        var look = look
        let tones = (TONES[color] ?? TONES["mist"]!).map { SIMD3<Float>(Float($0 >> 16 & 255), Float($0 >> 8 & 255), Float($0 & 255)) / 255 }
        let cover = 1 - 0.28 * dark  // on something dark the dots add a little light where they meet
        look.light = SIMD4(tones[2] + (tones[0] - tones[2]) * dark, cover)
        look.shade = SIMD4(tones[3] + (tones[1] - tones[3]) * dark, cover)
        look.px = Float(texture.width) * look.fit
        let few = min(1, pow(look.px / 560, 1.15))
        look.strength = min(1.25, 0.82 + 0.4 * (1 - few))
        let shape = Int(look.shape), count = min(Painter.MOST[shape], Int(Float([30000, 30000, 60000][shape]) * few))
        brush.setRenderPipelineState(pipe)
        brush.setVertexBuffer(meshes[shape], offset: 0, index: 0)
        brush.setVertexBytes(&look, length: MemoryLayout<Look>.stride, index: 1)
        brush.setFragmentBytes(&look, length: MemoryLayout<Look>.stride, index: 1)
        brush.drawPrimitives(type: .point, vertexStart: 0, vertexCount: count)
        brush.endEncoding()
        if let show { orders.present(show) }
        orders.commit()
        if wait { orders.waitUntilCompleted() }
    }
}

/// What blackbird says, in the color of the animation, right above or below it. No box around it: a faint glow keeps it readable on anything.
final class Word: NSView {
    static let ROOM: CGFloat = 13, WIDE: CGFloat = 300, LINES = 4, TIMES = (comes: 0.35, goes: 0.7)
    var text = "", color = "mist", dark = true, weight = NSFont.Weight.regular
    override var isFlipped: Bool { true }

    var words: NSAttributedString {
        func tone(_ n: Int) -> NSColor {
            let rgb = (TONES[color] ?? TONES["mist"]!)[n]
            return NSColor(srgbRed: CGFloat(rgb >> 16 & 255) / 255, green: CGFloat(rgb >> 8 & 255) / 255, blue: CGFloat(rgb & 255) / 255, alpha: 1)
        }
        let halo = NSShadow(), style = NSMutableParagraphStyle()
        halo.shadowBlurRadius = 7
        halo.shadowOffset = .zero
        halo.shadowColor = dark ? NSColor(white: 0, alpha: 0.75) : NSColor(white: 1, alpha: 0.95)
        style.alignment = .center
        style.lineSpacing = 2
        return NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: 15, weight: weight), .kern: 0.5, .foregroundColor: tone(dark ? 0 : 2), .shadow: halo, .paragraphStyle: style])
    }

    static let HOW: NSString.DrawingOptions = [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine]

    var size: NSSize {
        let box = words.boundingRect(with: NSSize(width: Word.WIDE, height: 1000), options: [.usesLineFragmentOrigin, .usesFontLeading]).size
        return NSSize(width: ceil(box.width) + 1 + Word.ROOM * 2, height: min(ceil(box.height), CGFloat(Word.LINES) * 20) + Word.ROOM * 2)
    }

    override func draw(_ dirty: NSRect) { words.draw(with: bounds.insetBy(dx: Word.ROOM, dy: Word.ROOM), options: Word.HOW) }
}

/// The answers to a question, as words too: the only part of it that a click does not go through.
final class Choices: NSView {
    static let GAP: CGFloat = 8
    var names: [Word] = []
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    func offer(_ buttons: [String], color: String, dark: Bool) {
        names = buttons.map { name in
            let word = Word()
            (word.text, word.color, word.dark, word.weight) = (name, color, dark, .semibold)
            word.setAccessibilityElement(true)
            word.setAccessibilityRole(.button)
            word.setAccessibilityLabel(name)
            return word
        }
        subviews = names
        var x: CGFloat = 0
        for word in names { word.frame = NSRect(origin: NSPoint(x: x, y: 0), size: word.size); x += word.size.width + Choices.GAP }
    }

    var size: NSSize { names.isEmpty ? .zero : NSSize(width: names.last!.frame.maxX, height: names[0].frame.height) }
    override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }

    override func mouseUp(with event: NSEvent) {
        let at = convert(event.locationInWindow, from: nil)
        if let word = names.first(where: { $0.frame.contains(at) }) { press(word.text) }
    }
}

func press(_ name: String) {
    guard let line = try? JSONSerialization.data(withJSONObject: ["press": name]) else { return }
    FileHandle.standardOutput.write(line + Data([10]))
}

/// Where the words and the answers go, when the shape is there: over it at the bottom of the screen, else under it. Never out of the room.
func beside(_ shape: NSRect, spot: String, in room: NSRect, words: NSSize, answers: NSSize) -> (words: NSPoint, answers: NSPoint) {
    func x(_ wide: CGFloat) -> CGFloat { max(room.minX, min(room.maxX - wide, shape.midX - wide / 2)).rounded() }
    let close = answers.height > 0 ? answers.height - 14 : 0  // (both have room around them for the glow)
    if spot == "bottom" { return (NSPoint(x: x(words.width), y: shape.maxY - 18 + close), NSPoint(x: x(answers.width), y: shape.maxY - 18)) }
    let top = shape.minY + 18 - words.height
    return (NSPoint(x: x(words.width), y: top), NSPoint(x: x(answers.width), y: top - close))
}

/// The animation on the screen. Nothing runs while it is not there.
final class Glow: NSObject {
    static let SHAPE: CGFloat = 132, SIDE: CGFloat = 172  // the shape as it is usually, and all the room it has when you are loud
    let panel = Bar(contentRect: NSRect(x: 0, y: 0, width: SIDE, height: SIDE), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    let view = NSView(), layer = CAMetalLayer()
    weak var bar: NSPanel?
    var painter: Painter?, link: CADisplayLink?
    var state = "", shape = "veil", color = "mist", spot = "corner", under: Bool?, demo = false
    var moves = Moves(), drawn = "veil", tone: Float = 1, loud: Float = 0, heard = 0.0, last = 0.0

    let paper = Bar(contentRect: NSRect(x: 0, y: 0, width: 80, height: 44), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    let keys = Bar(contentRect: NSRect(x: 0, y: 0, width: 80, height: 44), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    let word = Word(), choices = Choices()
    var fades: Timer?  // the words are coming or going
    var says = "", asks: [String] = [], alone = false  // alone: the animation is switched off

    override init() {
        super.init()
        for panel in [panel, paper, keys] {
            panel.level = .statusBar
            panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
            panel.isOpaque = false
            panel.backgroundColor = .clear
            panel.hasShadow = false
            panel.hidesOnDeactivate = false
            panel.animationBehavior = .none
            panel.ignoresMouseEvents = true
        }
        panel.title = "blackbird-glow"
        paper.title = "blackbird-word"
        paper.contentView = word
        keys.title = "blackbird-word"
        keys.contentView = choices
        word.setAccessibilityElement(true)
        word.setAccessibilityRole(.staticText)
        layer.isOpaque = false
        layer.pixelFormat = .bgra8Unorm
        layer.framebufferOnly = true
        layer.maximumDrawableCount = 2
        view.layer = layer
        view.wantsLayer = true
        panel.contentView = view
        moves.look.t = Float.random(in: 0...400)
        moves.look.fit = Float(Glow.SHAPE / Glow.SIDE)
        DispatchQueue.global(qos: .utility).async {  // ready before it is needed
            let painter = Painter()
            DispatchQueue.main.async { self.painter = painter; self.layer.device = painter?.device; self.wake() }
        }
    }

    func take(_ what: [String: Any]) {
        if let voice = what["voice"] as? Double { loud = Float(min(1, max(0, voice))); if voice > 0 { heard = CACurrentMediaTime() } }
        if let color = what["color"] as? String { self.color = color }
        if let shape = what["shape"] as? String, SHAPES.contains(shape) { self.shape = shape }
        if let motion = MOTIONS[what["motion"] as? String ?? ""] { moves.motion = motion }
        if let demo = what["demo"] as? Bool { self.demo = demo }
        if what.keys.contains("dark") { under = what["dark"] as? Bool }
        let moved = what["spot"] as? String ?? spot
        if moved != spot { spot = moved; if link != nil { place() }; if !says.isEmpty { lay() } }
        if let state = what["glow"] as? String { self.state = state }
        wake()
        if !says.isEmpty && (word.color != color || word.dark != dark) { lay() }
    }

    /// These words, with these answers to choose from, until others come; "": they go. They come and go softly.
    func say(_ text: String, _ answers: [String], through: Bool) {
        keys.ignoresMouseEvents = through || text.isEmpty
        guard text != says || answers != asks else { return }
        (says, asks) = (text, answers)
        let from = paper.isVisible ? paper.alphaValue : 0, began = CACurrentMediaTime(), goes = text.isEmpty
        if goes && !paper.isVisible { return }
        if !goes { lay() }
        fades?.invalidate()
        let beat = Timer(timeInterval: 1.0 / 60, repeats: true) { [weak self] beat in
            guard let self else { beat.invalidate(); return }
            let part = min(1, (CACurrentMediaTime() - began) / (goes ? Word.TIMES.goes : Word.TIMES.comes)), soft = CGFloat(part * part * (3 - 2 * part))
            for panel in [self.paper, self.keys] { panel.alphaValue = goes ? from * (1 - soft) : from + (1 - from) * soft }
            guard part >= 1 else { return }
            beat.invalidate()
            self.fades = nil
            if goes { self.paper.orderOut(nil); self.keys.orderOut(nil) }
        }
        RunLoop.main.add(beat, forMode: .common)
        fades = beat
    }

    /// Writes the words and puts them in their place.
    func lay() {
        (word.text, word.color, word.dark) = (says, color, dark)
        word.setAccessibilityLabel(says)
        choices.offer(asks, color: color, dark: dark)
        let screen = link != nil ? panel.screen : paper.isVisible ? paper.screen : NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }
        guard let room = (screen ?? NSScreen.main ?? NSScreen.screens.first)?.visibleFrame else { return }
        let there = link != nil ? panel.frame.insetBy(dx: (Glow.SIDE - Glow.SHAPE) / 2, dy: (Glow.SIDE - Glow.SHAPE) / 2) : shapeFrame(room, side: alone ? 24 : Glow.SHAPE)
        let size = word.size, at = beside(there, spot: spot, in: room, words: size, answers: choices.size)
        if !paper.isVisible { paper.alphaValue = 0; keys.alphaValue = 0 }
        paper.setFrame(NSRect(origin: at.words, size: size), display: true)
        word.needsDisplay = true
        paper.orderFrontRegardless()
        if asks.isEmpty { keys.orderOut(nil); return }
        keys.setFrame(NSRect(origin: at.answers, size: choices.size), display: true)
        if !keys.isVisible { keys.alphaValue = paper.alphaValue }
        keys.orderFrontRegardless()
    }

    func wake() {
        guard link == nil, !state.isEmpty, painter != nil else { return }
        drawn = shape
        moves.look.gone = 1
        tone = dark ? 1 : 0
        place(NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) })
        panel.orderFrontRegardless()
        last = 0
        let beat = view.displayLink(target: self, selector: #selector(tick))
        calm = false
        heard = max(heard, CACurrentMediaTime() - Glow.REST + 1.5)  // it gathers from its dots first
        pace(beat)
        beat.add(to: .main, forMode: .common)
        link = beat
    }

    /// Thirty pictures a second when nobody has said anything for a moment: it moves so slowly then that nobody can tell, and it costs half
    /// (it stays there for as long as blackbird listens, for hours too). Sixty again with the first sound.
    static let REST = 4.0
    var calm = false
    func pace(_ beat: CADisplayLink) {
        beat.preferredFrameRateRange = calm || ProcessInfo.processInfo.isLowPowerModeEnabled ? CAFrameRateRange(minimum: 20, maximum: 30, preferred: 30) : CAFrameRateRange(minimum: 30, maximum: 60, preferred: 60)
    }

    /// Someone who says two short sentences, over and over: to show in the settings how strongly it moves.
    func pretended(_ now: Double) -> Float {
        let at = now.truncatingRemainder(dividingBy: 1.9)
        return at < 1.2 ? Float(max(0, sin(at * 15)) * (0.55 + 0.45 * sin(at * 4.1))) : 0
    }

    var dark: Bool { under ?? (NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua) }

    @objc func tick(_ beat: CADisplayLink) {
        let now = beat.targetTimestamp, dt = Float(last == 0 ? 1.0 / 60 : min(0.05, now - last)), still = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        last = now
        let quiet = state == "listen" && !demo && moves.look.gone == 0 && CACurrentMediaTime() - heard > Glow.REST
        if quiet != calm { calm = quiet; pace(beat) }
        moves.step(dt, state: state, loud: demo ? pretended(now) : CACurrentMediaTime() - heard < 0.6 ? loud : 0, still: still)
        tone = ease(tone, dark ? 1 : 0, dt, 0.25)
        let leaves = state.isEmpty || drawn != shape
        moves.look.gone = min(1, max(0, moves.look.gone + (leaves ? dt / 1.3 : -dt / 0.9)))
        if moves.look.gone >= 1 && leaves {
            if state.isEmpty {
                beat.invalidate()
                link = nil
                panel.orderOut(nil)
                tell([])
                return
            }
            drawn = shape
        }
        moves.look.shape = Int32(SHAPES.firstIndex(of: drawn) ?? 0)
        let px = Glow.SIDE * panel.backingScaleFactor
        if layer.drawableSize.width != px { layer.contentsScale = panel.backingScaleFactor; layer.drawableSize = CGSize(width: px, height: px) }
        guard let sheet = layer.nextDrawable() else { return }
        painter?.paint(moves.look, color: color, dark: tone, onto: sheet.texture, then: sheet)
    }

    /// In a corner (chats have their text field at the bottom), at the top in the middle below the bar, or at the bottom above the Dock.
    func place(_ screen: NSScreen? = nil) {
        guard let room = (screen ?? panel.screen ?? NSScreen.main ?? NSScreen.screens.first)?.visibleFrame else { return }
        let side = Glow.SHAPE, spare = (Glow.SIDE - side) / 2
        var at = shapeFrame(room).origin
        if spot == "top", let bar, bar.isVisible, bar.frame.intersects(NSRect(x: at.x, y: at.y, width: side, height: side)) { at.y = min(at.y, bar.frame.minY - side + 12) }
        panel.setFrameOrigin(NSPoint(x: at.x - spare, y: at.y - spare))  // the room around it may reach over the menu bar, the Dock or the edge
        tell([at.x, (NSScreen.screens.first?.frame.maxY ?? 0) - at.y - side, side, side].map { Int($0) })
    }

    func shapeFrame(_ room: NSRect, side: CGFloat = Glow.SHAPE) -> NSRect {
        let gap: CGFloat = 6
        return NSRect(x: spot == "corner" ? room.maxX - side - gap : (room.midX - side / 2).rounded(), y: spot == "bottom" ? room.minY + gap : room.maxY - side - gap, width: side, height: side)
    }

    func tell(_ at: [Int]) {
        guard let line = try? JSONSerialization.data(withJSONObject: ["at": at]) else { return }
        FileHandle.standardOutput.write(line + Data([10]))
    }
}

final class Keeper: NSObject, NSApplicationDelegate {
    let glow = Glow()
    let bar = Bar(contentRect: NSRect(x: 0, y: 0, width: 60, height: LOWEST), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    let face = Face()
    var wanted = false, plain = false, shown = false, beat: Timer?  // shown: the bar is, wanted: there is something to read

    func applicationDidFinishLaunching(_ note: Notification) {
        bar.level = .statusBar
        bar.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
        bar.isOpaque = false
        bar.backgroundColor = .clear
        bar.hasShadow = true
        bar.hidesOnDeactivate = false
        bar.animationBehavior = .none
        bar.ignoresMouseEvents = true
        bar.title = "blackbird-bar"
        glow.bar = bar
        bar.contentView = face
        face.setAccessibilityElement(true)
        face.setAccessibilityRole(.staticText)
        Thread { [self] in
            while let line = readLine() {
                guard let data = line.data(using: .utf8), let what = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                DispatchQueue.main.async { self.take(what) }
            }
            exit(0)
        }.start()
        print("{\"pid\":\(getpid())}")
        fflush(stdout)
    }

    func take(_ what: [String: Any]) {
        glow.take(what)
        if let level = what["level"] as? Double { face.level = CGFloat(min(1, max(0, level))) }
        if let text = what["text"] as? String { face.text = text; face.setAccessibilityLabel(text) }
        if let lamp = what["lamp"] as? String { face.lamp = lamp }
        if let soft = what["soft"] as? Bool { face.soft = soft }
        if let buttons = what["buttons"] as? [String] { face.buttons = buttons }
        if let through = what["through"] as? Bool { bar.ignoresMouseEvents = through }
        if let alone = what["alone"] as? Bool { glow.alone = alone }
        if let plain = what["plain"] as? Bool { self.plain = plain }
        if let on = what["shown"] as? Bool { wanted = on }
        glow.say(wanted && plain ? face.text : "", wanted && plain ? face.buttons : [], through: bar.ignoresMouseEvents)
        let on = wanted && !plain
        if on != shown {
            shown = on
            if on { place(); bar.orderFrontRegardless() } else { bar.orderOut(nil) }
            if glow.spot == "top" && glow.link != nil { glow.place() }
        }
        guard shown else { beat?.invalidate(); beat = nil; return }
        if what.keys.contains(where: { ["text", "lamp", "buttons"].contains($0) }) { place() }
        face.needsDisplay = true
        if face.lamp == "listening" && beat == nil {
            beat = Timer.scheduledTimer(withTimeInterval: 1.0 / 20, repeats: true) { [weak self] _ in self?.strokes() }
        } else if face.lamp != "listening" { beat?.invalidate(); beat = nil }
    }

    /// The strokes move only while you speak, so a quiet bar costs nothing.
    func strokes() {
        let still = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let next = face.heights.enumerated().map { i, was -> CGFloat in
            let goal = max(0.15, min(1, face.level * (still ? 1 : CGFloat.random(in: 0.55...1.15)) * [0.8, 1, 0.9, 0.7][i]))
            return was + (goal - was) * 0.5
        }
        face.level *= 0.9
        guard zip(next, face.heights).contains(where: { abs($0 - $1) > 0.01 }) else { return }
        face.heights = next
        face.needsDisplay = true
    }

    /// At the top of the screen the mouse is on, in the middle (text fields of chats are at the bottom), or where you dragged it.
    func place() {
        let size = face.measure().size
        let screen = NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) } ?? NSScreen.main ?? NSScreen.screens[0]
        let room = (shown && bar.isVisible ? bar.screen ?? screen : screen).visibleFrame
        let at = UserDefaults.standard.string(forKey: "place").map(NSPointFromString) ?? NSPoint(x: 0.5, y: 1)  // parts of the screen
        var frame = NSRect(x: room.minX + at.x * room.width - size.width / 2, y: room.minY + 6 + at.y * (room.height - 12), width: size.width, height: size.height)
        if at.y > 0.5 { frame.origin.y -= size.height }
        frame.origin.x = min(max(frame.minX, room.minX + 6), room.maxX - frame.width - 6).rounded()
        frame.origin.y = min(max(frame.minY, room.minY + 6), room.maxY - frame.height - 6).rounded()
        if bar.frame != frame { bar.setFrame(frame, display: true) }
        bar.invalidateShadow()
    }

    func moved() {
        guard let room = bar.screen?.visibleFrame else { return }
        let y = (bar.frame.minY - room.minY - 6) / (room.height - 12)
        let top = (bar.frame.maxY - room.minY - 6) / (room.height - 12)
        UserDefaults.standard.set(NSStringFromPoint(NSPoint(x: (bar.frame.midX - room.minX) / room.width, y: y > 0.5 ? top : max(0, y))), forKey: "place")
    }
}

/// Every line of stdin as the bar would show it, one below the other, on something light and something dark.
func picture(_ path: String) {
    var faces: [Face] = []
    while let line = readLine() {
        guard let data = line.data(using: .utf8), let what = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
        let face = Face()
        face.text = what["text"] as? String ?? ""
        face.lamp = what["lamp"] as? String ?? ""
        face.soft = what["soft"] as? Bool ?? false
        face.buttons = what["buttons"] as? [String] ?? []
        if let heights = what["heights"] as? [Double] { face.heights = heights.map { CGFloat($0) } }
        face.frame = NSRect(origin: .zero, size: face.measure().size)
        faces.append(face)
    }
    let tall = faces.reduce(CGFloat(10)) { $0 + $1.frame.height + 10 }
    guard let page = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(WIDEST * 4 + 80), pixelsHigh: Int(tall * 2), bitsPerSample: 8, samplesPerPixel: 4,
                                      hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return }
    page.size = NSSize(width: WIDEST * 2 + 40, height: tall)
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: page)
    for (side, ground) in [NSColor(white: 0.94, alpha: 1), NSColor(white: 0.2, alpha: 1)].enumerated() {
        let left = CGFloat(side) * (WIDEST + 20)
        ground.setFill()
        NSRect(x: left, y: 0, width: WIDEST + 20, height: tall).fill()
        var y = tall - 10
        for face in faces {
            y -= face.frame.height
            guard let own = face.bitmapImageRepForCachingDisplay(in: face.bounds) else { continue }
            face.cacheDisplay(in: face.bounds, to: own)
            own.draw(in: NSRect(x: left + 10 + (WIDEST - face.frame.width) / 2, y: y, width: face.frame.width, height: face.frame.height),
                     from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
            y -= 10
        }
    }
    try? page.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
}

/// Every line of stdin as the animation would look then, six in a row: the keys of Glow, and t, voice, work, gone, side. With "says", how
/// loud you were 20 times a second ([0,0.8,0.6,…]), it is as it looks after that; with "whole", with all the room it has on the screen.
func glowPicture(_ path: String) {
    guard let painter = Painter() else { print("no graphics chip"); exit(1) }
    var pictures: [(CGImage, Bool)] = [], side = Int(Glow.SIDE * 2), slowest = 0.0, voice: Float = 0
    while let line = readLine() {
        guard let data = line.data(using: .utf8), let what = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
        side = what["side"] as? Int ?? side
        let plan = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: side, height: side, mipmapped: false)
        plan.usage = [.renderTarget]
        plan.storageMode = .shared
        guard let texture = painter.device.makeTexture(descriptor: plan) else { continue }
        func number(_ name: String, _ otherwise: Double) -> Float { Float(what[name] as? Double ?? otherwise) }
        var look = Look()
        (look.t, look.voice, look.work, look.gone) = (number("t", 40), number("voice", 0), number("work", 1), number("gone", 0))
        look.shape = Int32(SHAPES.firstIndex(of: what["shape"] as? String ?? "") ?? 0)
        if what["whole"] as? Bool ?? false { look.fit = Float(Glow.SHAPE / Glow.SIDE) }
        if let says = what["says"] as? [Double] {
            var moves = Moves()
            moves.look = look
            moves.motion = MOTIONS[what["motion"] as? String ?? "lively"] ?? moves.motion
            moves.look.lively = moves.motion.more
            for i in 0..<says.count * 3 { moves.step(1.0 / 60, state: what["glow"] as? String ?? "listen", loud: Float(says[i / 3]), still: what["still"] as? Bool ?? false) }
            look = moves.look
        }
        voice = look.voice
        let dark = what["dark"] as? Bool ?? true, began = CACurrentMediaTime()
        painter.paint(look, color: what["color"] as? String ?? "mist", dark: dark ? 1 : 0, onto: texture, wait: true)
        if !pictures.isEmpty { slowest = max(slowest, CACurrentMediaTime() - began) }
        var bytes = [UInt8](repeating: 0, count: side * side * 4)
        texture.getBytes(&bytes, bytesPerRow: side * 4, from: MTLRegionMake2D(0, 0, side, side), mipmapLevel: 0)
        let kind = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        guard let paper = CGContext(data: &bytes, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: kind.rawValue),
              let picture = paper.makeImage() else { continue }
        pictures.append((picture, dark))
    }
    let rows = (pictures.count + 5) / 6, across = min(6, pictures.count)
    guard rows > 0, let page = CGContext(data: nil, width: across * side, height: rows * side, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                         bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return }
    for (i, (picture, dark)) in pictures.enumerated() {
        let box = CGRect(x: i % 6 * side, y: (rows - 1 - i / 6) * side, width: side, height: side)
        page.setFillColor(CGColor(gray: dark ? 0.06 : 0.97, alpha: 1))
        page.fill(box)
        page.draw(picture, in: box)
    }
    guard let whole = page.makeImage() else { return }
    try? NSBitmapImageRep(cgImage: whole).representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    print("{\"pictures\":\(pictures.count),\"slowest_ms\":\((slowest * 10000).rounded() / 10),\"voice\":\(voice)}")
}

/// Every line of stdin as the animation with what it says: shape, color, spot, dark, text, buttons, t and ground (the gray under it, 0 to 1).
func wordPicture(_ path: String) {
    guard let painter = Painter() else { print("no graphics chip"); exit(1) }
    var lines: [[String: Any]] = []
    while let line = readLine() { if let what = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] { lines.append(what) } }
    let wide: CGFloat = 340, tall: CGFloat = 260, across = min(4, lines.count), rows = (lines.count + 3) / 4
    guard rows > 0, let page = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: across * Int(wide) * 2, pixelsHigh: rows * Int(tall) * 2, bitsPerSample: 8, samplesPerPixel: 4,
                                                hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return }
    page.size = NSSize(width: CGFloat(across) * wide, height: CGFloat(rows) * tall)
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: page)
    for (i, what) in lines.enumerated() {
        let box = NSRect(x: CGFloat(i % 4) * wide, y: CGFloat(rows - 1 - i / 4) * tall, width: wide, height: tall), dark = what["dark"] as? Bool ?? true, spot = what["spot"] as? String ?? "bottom"
        NSColor(white: what["ground"] as? Double ?? (dark ? 0.08 : 0.97), alpha: 1).setFill()
        box.fill()
        let shape = NSRect(x: box.midX - Glow.SHAPE / 2, y: spot == "bottom" ? box.minY + 14 : box.maxY - 14 - Glow.SHAPE, width: Glow.SHAPE, height: Glow.SHAPE)
        let side = Int(Glow.SIDE * 2), plan = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: side, height: side, mipmapped: false)
        plan.usage = [.renderTarget]
        plan.storageMode = .shared
        guard let texture = painter.device.makeTexture(descriptor: plan) else { continue }
        var look = Look()
        (look.t, look.voice, look.work, look.gone, look.fit) = (Float(what["t"] as? Double ?? 40), 0, 0, 0, Float(Glow.SHAPE / Glow.SIDE))
        look.shape = Int32(SHAPES.firstIndex(of: what["shape"] as? String ?? "") ?? 0)
        painter.paint(look, color: what["color"] as? String ?? "mist", dark: dark ? 1 : 0, onto: texture, wait: true)
        var bytes = [UInt8](repeating: 0, count: side * side * 4)
        texture.getBytes(&bytes, bytesPerRow: side * 4, from: MTLRegionMake2D(0, 0, side, side), mipmapLevel: 0)
        if let sheet = CGContext(data: &bytes, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                 bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)?.makeImage() {
            NSGraphicsContext.current?.cgContext.draw(sheet, in: shape.insetBy(dx: (Glow.SHAPE - Glow.SIDE) / 2, dy: (Glow.SHAPE - Glow.SIDE) / 2))
        }
        let word = Word(), choices = Choices()
        (word.text, word.color, word.dark) = (what["text"] as? String ?? "Hello", what["color"] as? String ?? "mist", dark)
        choices.offer(what["buttons"] as? [String] ?? [], color: word.color, dark: dark)
        let size = word.size, at = beside(shape, spot: spot, in: box, words: size, answers: choices.size), kept = NSGraphicsContext.current
        guard let paper = kept?.cgContext else { continue }
        func write(_ word: Word, at: NSPoint) {
            paper.saveGState()
            paper.translateBy(x: at.x, y: at.y + word.size.height)
            paper.scaleBy(x: 1, y: -1)
            NSGraphicsContext.current = NSGraphicsContext(cgContext: paper, flipped: true)
            word.words.draw(with: NSRect(origin: .zero, size: word.size).insetBy(dx: Word.ROOM, dy: Word.ROOM), options: Word.HOW)
            NSGraphicsContext.current = kept
            paper.restoreGState()
        }
        write(word, at: at.words)
        for name in choices.names { write(name, at: NSPoint(x: at.answers.x + name.frame.minX, y: at.answers.y)) }
    }
    try? page.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    print("{\"pictures\":\(lines.count)}")
}

@main
struct Main {
    static func main() {
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--picture" { picture(CommandLine.arguments[2]); return }
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--word" { wordPicture(CommandLine.arguments[2]); return }
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--glow" { glowPicture(CommandLine.arguments[2]); return }
        let app = NSApplication.shared, keeper = Keeper()
        app.setActivationPolicy(.accessory)
        app.delegate = keeper
        withExtendedLifetime(keeper) { app.run() }
    }
}
