// blackbird-echo: takes what the Mac itself plays (a video, music, a call, blackbird's own voice) out of what the microphone hears, so
// that only you are listened to. Part of blackbird-listen.
//
// macOS hands over a copy of everything the Mac plays (ScreenCaptureKit, with the same permission as the picture of the screen;
// nothing of it is kept). `Canceller` learns how that sounds in the microphone, by way of loudspeaker and room, takes it away, and
// silences what is left where nobody else speaks. `Echo` brings the two sounds together in time. While the Mac is quiet the
// microphone's sound goes through as it is.

import Accelerate
import AVFoundation
import CoreGraphics
import Foundation
import ScreenCaptureKit

/// The real Fourier transform of 2M samples, as M + 1 numbers.
final class Fourier {
    let n: Int, half: Int, log2n: vDSP_Length
    let setup: FFTSetup
    let re: UnsafeMutablePointer<Float>, im: UnsafeMutablePointer<Float>

    init(_ n: Int) {
        (self.n, half, log2n) = (n, n / 2, vDSP_Length(n.trailingZeroBitCount))
        setup = vDSP_create_fftsetup(log2n, FFTRadix(kFFTRadix2))!
        (re, im) = (.allocate(capacity: n / 2), .allocate(capacity: n / 2))
    }

    deinit { vDSP_destroy_fftsetup(setup); re.deallocate(); im.deallocate() }

    func forward(_ x: UnsafePointer<Float>, _ outRe: UnsafeMutablePointer<Float>, _ outIm: UnsafeMutablePointer<Float>) {
        var split = DSPSplitComplex(realp: re, imagp: im)
        x.withMemoryRebound(to: DSPComplex.self, capacity: half) { vDSP_ctoz($0, 2, &split, 1, vDSP_Length(half)) }
        vDSP_fft_zrip(setup, &split, 1, log2n, FFTDirection(FFT_FORWARD))
        for k in 1..<half { outRe[k] = re[k] * 0.5; outIm[k] = im[k] * 0.5 }
        outRe[0] = re[0] * 0.5; outIm[0] = 0; outRe[half] = im[0] * 0.5; outIm[half] = 0
    }

    func inverse(_ inRe: UnsafePointer<Float>, _ inIm: UnsafePointer<Float>, _ x: UnsafeMutablePointer<Float>) {
        for k in 1..<half { re[k] = inRe[k]; im[k] = inIm[k] }
        re[0] = inRe[0]; im[0] = inRe[half]
        var split = DSPSplitComplex(realp: re, imagp: im)
        vDSP_fft_zrip(setup, &split, 1, log2n, FFTDirection(FFT_INVERSE))
        x.withMemoryRebound(to: DSPComplex.self, capacity: half) { vDSP_ztoc(&split, 1, $0, 2, vDSP_Length(half)) }
        var scale = 1 / Float(n)
        vDSP_vsmul(x, 1, &scale, x, 1, vDSP_Length(n))
    }
}

/// Takes one sound out of another, 8 ms at a time. A Kalman filter in the frequency domain, in 64 parts of 8 ms each: half a second of room and
/// loudspeaker. It goes on learning while you talk over the video, and learns little from your voice, because what it cannot explain
/// counts as noise.
final class Canceller {
    static let block = 128, parts = 64
    let M = Canceller.block, N = Canceller.parts, F = Canceller.block + 1
    let fourier = Fourier(2 * Canceller.block)
    typealias Row = UnsafeMutablePointer<Float>
    let P: Row, Xr: Row, Xi: Row, X2: Row, Hr: Row, Hi: Row  // N rows of F: how unsure, the last 64 pieces played, the room
    var head = 0                                                      // the row of X with the newest piece
    let x: Row, e: Row, y: Row, t: Row, Er: Row, Ei: Row, Yr: Row, Yi: Row, e2: Row, m: Row, d: Row, unsure: Row
    let ew: Row, yw: Row, window: Row, tail: Row, sE: Row, sY: Row, sR: Row, lam: Row, G: Row, g: Row, p1: Row, p2: Row
    /// How much of this piece cannot be what the Mac plays: 0 to 1, smoothed over about 40 ms.
    private(set) var near: Float = 0
    /// Loudness of the last piece as it was heard, and with the room's answer taken away.
    private(set) var before: Float = 0, after: Float = 0

    init() {
        func row(_ n: Int, _ v: Float = 0) -> Row { let p = Row.allocate(capacity: n); p.initialize(repeating: v, count: n); return p }
        let (M, N, F) = (self.M, self.N, self.F)
        (P, Xr, Xi, X2, Hr, Hi) = (row(N * F), row(N * F), row(N * F), row(N * F), row(N * F), row(N * F))
        (x, e, y, t) = (row(2 * M), row(M), row(M), row(2 * M))
        (Er, Ei, Yr, Yi, e2, m, d, unsure) = (row(F), row(F), row(F), row(F), row(F), row(F), row(F), row(F))
        (ew, yw, window, tail) = (row(2 * M), row(2 * M), row(2 * M), row(M))
        (sE, sY, sR, lam, G, g, p1, p2) = (row(F), row(F), row(F), row(F, 0.3), row(F), row(F), row(F), row(F))
        for i in 0..<2 * M { window[i] = sin(Float.pi * (Float(i) + 0.5) / Float(2 * M)) }
        for p in 0..<N { let v = 0.3 * pow(Float(0.9), Float(p)); for k in 0..<F { P[p * F + k] = v } }
    }

    deinit { for p in [P, Xr, Xi, X2, Hr, Hi, x, e, y, t, Er, Ei, Yr, Yi, e2, m, d, unsure, ew, yw, window, tail, sE, sY, sR, lam, G, g, p1, p2] { p.deallocate() } }

    /// What the room makes of the last pieces played, into y.
    private func imagine() {
        for k in 0..<F { Yr[k] = 0; Yi[k] = 0 }
        for p in 0..<N {
            let hr = Hr + p * F, hi = Hi + p * F, q = (head + p) % N * F, xr = Xr + q, xi = Xi + q
            for k in 0..<F { Yr[k] += hr[k] * xr[k] - hi[k] * xi[k]; Yi[k] += hr[k] * xi[k] + hi[k] * xr[k] }
        }
        fourier.inverse(Yr, Yi, t)
    }

    /// played, heard: M samples each. clean: what is left of it, 8 ms later.
    func step(_ played: UnsafePointer<Float>, _ heard: UnsafePointer<Float>, _ clean: UnsafeMutablePointer<Float>) {
        let (M, N, F) = (self.M, self.N, self.F)
        x.update(from: x + M, count: M); (x + M).update(from: played, count: M)
        head = (head + N - 1) % N
        let xr = Xr + head * F, xi = Xi + head * F, x2 = X2 + head * F
        fourier.forward(x, xr, xi)
        for k in 0..<F { x2[k] = xr[k] * xr[k] + xi[k] * xi[k] }
        imagine()
        (before, after) = (0, 0)
        for i in 0..<M { y[i] = t[M + i]; e[i] = heard[i] - y[i]; before += heard[i] * heard[i]; after += e[i] * e[i] }
        let keep: Float = 0.9995 * 0.9995
        for i in 0..<N * F { P[i] = keep * P[i] + (1 - keep) * (Hr[i] * Hr[i] + Hi[i] * Hi[i]) }
        for turn in 0..<2 {
            if turn > 0 { imagine(); for i in 0..<M { t[i + M] = heard[i] - t[M + i] } } else { for i in 0..<M { t[i + M] = e[i] } }
            for i in 0..<M { t[i] = 0 }
            fourier.forward(t, Er, Ei)
            for k in 0..<F { e2[k] = Er[k] * Er[k] + Ei[k] * Ei[k]; d[k] = 0 }
            if turn == 0 { for k in 0..<F { m[k] = 0.5 * m[k] + 0.5 * e2[k] } }
            for p in 0..<N { let P = self.P + p * F, x2 = X2 + (head + p) % N * F; for k in 0..<F { d[k] += P[k] * x2[k] } }
            for k in 0..<F { d[k] = 1 / (0.5 * d[k] + max(m[k], e2[k]) + 1e-9) }
            for p in 0..<N {
                let q = (head + p) % N * F, xr = Xr + q, xi = Xi + q, x2 = X2 + q, P = self.P + p * F, hr = Hr + p * F, hi = Hi + p * F
                for k in 0..<F {
                    let mu = P[k] * d[k]
                    hr[k] += mu * (xr[k] * Er[k] + xi[k] * Ei[k])
                    hi[k] += mu * (xr[k] * Ei[k] - xi[k] * Er[k])
                    P[k] *= max(1 - 0.5 * mu * x2[k], 0)
                }
                fourier.inverse(hr, hi, t)
                for i in M..<2 * M { t[i] = 0 }
                fourier.forward(t, hr, hi)
            }
        }
        for k in 0..<F { unsure[k] = 0 }
        for p in 0..<N { let P = self.P + p * F, x2 = X2 + (head + p) % N * F; for k in 0..<F { unsure[k] += 0.5 * P[k] * x2[k] } }
        silence(clean)
    }

    private func smooth(_ v: Row, _ into: Row) {
        for k in 0..<F {
            into[k] = 0.1 * v[max(0, k - 2)] + 0.2 * v[max(0, k - 1)] + 0.4 * v[k] + 0.2 * v[min(F - 1, k + 1)] + 0.1 * v[min(F - 1, k + 2)]
        }
    }

    /// A loudspeaker is never quite what the filter learned. What may be left of the video is turned down, in each band for itself.
    private func silence(_ clean: UnsafeMutablePointer<Float>) {
        ew.update(from: ew + M, count: M); (ew + M).update(from: e, count: M)
        yw.update(from: yw + M, count: M); (yw + M).update(from: y, count: M)
        for i in 0..<2 * M { t[i] = yw[i] * window[i] }
        fourier.forward(t, Yr, Yi)
        for i in 0..<2 * M { t[i] = ew[i] * window[i] }
        fourier.forward(t, Er, Ei)
        for k in 0..<F { e2[k] = Er[k] * Er[k] + Ei[k] * Ei[k]; d[k] = Yr[k] * Yr[k] + Yi[k] * Yi[k] }
        smooth(e2, p1); smooth(d, p2)
        var yours: Float = 0, all: Float = 1e-9
        for k in 0..<F {
            sE[k] = 0.5 * sE[k] + 0.5 * p1[k]
            sY[k] = max(0.5 * sY[k] + 0.5 * p2[k], 0.85 * sY[k])
            if sY[k] > 1e-5 {  // the least that was ever left of it
                let ratio = sE[k] / (sY[k] + 1e-9)
                lam[k] = min(1, max(0.002, ratio < lam[k] ? 0.9 * lam[k] + 0.1 * ratio : lam[k] * 1.004))
            }
            let left = 2 * (3 * lam[k] * sY[k] + unsure[k]) + 2e-6
            g[k] = max(1 - left / (sE[k] + 1e-12), 0)
            if k >= 4 && k < 90 { yours += g[k] * sE[k]; all += sE[k] }
        }
        near = 0.8 * near + 0.2 * yours / all
        let least: Float = near > 0.35 ? 0.25 : 0.03
        for k in 0..<F {
            G[k] = g[k] > G[k] ? 0.3 * G[k] + 0.7 * g[k] : 0.6 * G[k] + 0.4 * g[k]
            let by = max(G[k], least)
            Er[k] *= by; Ei[k] *= by
        }
        fourier.inverse(Er, Ei, t)
        for i in 0..<M { clean[i] = tail[i] + t[i] * window[i]; tail[i] = t[M + i] * window[M + i] }
    }

    /// Where the room's answer is strongest, in seconds: loudspeaker, air and microphone together.
    var delay: Double {
        var best: Float = 0, at = 0
        for p in 0..<N {
            fourier.inverse(Hr + p * F, Hi + p * F, t)
            for i in 0..<M where abs(t[i]) > best { best = abs(t[i]); at = p * M + i }
        }
        return Double(at) / 16000
    }
}

func hostNow() -> Double { CMClockGetTime(CMClockGetHostTimeClock()).seconds }

/// Where the Mac's sound goes, and how loud it is turned up.
enum Output {
    static func code(_ text: String) -> UInt32 { text.utf8.reduce(0) { $0 << 8 | UInt32($1) } }

    static func numbers(_ object: AudioObjectID, _ what: String, output: Bool = false) -> [UInt32] {
        var address = AudioObjectPropertyAddress(mSelector: code(what), mScope: output ? kAudioObjectPropertyScopeOutput : kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr, size >= 4 else { return [] }
        var room = [UInt32](repeating: 0, count: Int(size) / 4)
        return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &room) == noErr ? Array(room.prefix(Int(size) / 4)) : []
    }

    static var device: AudioObjectID { numbers(AudioObjectID(kAudioObjectSystemObject), "dOut").first ?? 0 }

    /// Does it reach your ears only? (As in_your_ears in blackbird.py.) Then the microphone hears nothing of it.
    static func inYourEars(_ device: AudioObjectID, inside: Bool = false) -> Bool {
        let kind = numbers(device, "tran").first ?? 0
        if kind == code("grup"), !inside {
            let parts = numbers(device, "agrp").filter { !numbers($0, "stm#", output: true).isEmpty }
            return !parts.isEmpty && parts.allSatisfy { inYourEars($0, inside: true) }
        }
        if numbers(device, "ssrc", output: true).first == code("hdpn") { return true }
        if numbers(device, "stm#", output: true).contains(where: { [0x302, 0x402, code("hdph")].contains(numbers($0, "term").first ?? 0) }) { return true }
        return earphones(Mic.text(device, kAudioObjectPropertyName), wireless: kind == code("blue") || kind == code("blea"))
    }

    static func earphones(_ name: String, wireless: Bool) -> Bool {
        func has(_ pattern: String) -> Bool { name.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil }
        return has(#"head ?(?:phone|set)|ear ?(?:phone|bud|pod)|air ?pods|\bbuds\b"#) || wireless && !name.isEmpty
            && !has(#"speaker|sound ?(?:bar|link|core (?:motion|mini|boost))|sonos|home ?pod|\becho\b|boom|\b(?:flip|charge|pill|xtreme|clip|go|party ?box|tv|car|receiver|stanmore|acton|woburn|emberton)\b"#)
    }

    /// 1 at full volume, 0 when it is muted; 1 as well when the device does not tell.
    static func volume(_ device: AudioObjectID) -> Float {
        if numbers(device, "mute", output: true).first == 1 { return 0 }
        for element in [kAudioObjectPropertyElementMain, 1] {
            var address = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyVolumeDecibels, mScope: kAudioObjectPropertyScopeOutput, mElement: element)
            var size = UInt32(4), decibels: Float = 0
            if AudioObjectGetPropertyData(device, &address, 0, nil, &size, &decibels) == noErr { return pow(10, decibels / 20) }
        }
        return 1
    }
}

/// A copy of what the Mac plays, found by the time it was played. Kept for half a minute.
final class Played: NSObject, SCStreamOutput, SCStreamDelegate {
    static let rate = 16000.0
    private let lock = NSLock()
    private var ring = [Float](repeating: 0, count: 1 << 19)
    private var end = 0                      // the sample after the newest one, counted from when the Mac was started
    private var loudAt = -1e9, cameAt = -1e9  // when it was last more than silence, when the last piece came
    private let pieces = DispatchQueue(label: "played", qos: .userInteractive)
    private var stream: SCStream?
    private var tries = 0, closed = false
    private static let asleep = "the screen is asleep"  // (then macOS gives no copy)
    var came: () -> Void = {}

    func add(_ samples: UnsafeBufferPointer<Float>, at time: Double) {
        lock.lock()
        let at = Int((time * Played.rate).rounded()), mask = ring.count - 1
        if end == 0 || at - end > ring.count || end - at > 160 { end = at }
        while at - end >= 160 { ring[end & mask] = 0; end += 1 }  // a gap: nothing was played
        if at - end > 2 { ring[end & mask] = ring[(end - 1) & mask]; end += 1 } else if end - at > 2 { end -= 1 }  // two clocks, never quite the same
        var loudest: Float = 0
        for sample in samples { ring[end & mask] = sample; end += 1; loudest = max(loudest, abs(sample)) }
        cameAt = hostNow()
        if loudest > 1e-4 { loudAt = Double(end) / Played.rate }
        lock.unlock()
        came()
    }

    /// The samples from there on; silence where there are none.
    func read(_ from: Int, _ count: Int, _ into: UnsafeMutablePointer<Float>) {
        lock.lock(); defer { lock.unlock() }
        for i in 0..<count { let at = from + i; into[i] = at < end && at >= end - ring.count ? ring[at & (ring.count - 1)] : 0 }
    }

    /// Has it come as far as this sample? If nothing came for a moment, nothing more is waited for.
    func has(_ sample: Int) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return end >= sample || hostNow() - cameAt > 0.15
    }

    /// Was anything played in these seconds before now?
    func playing(within seconds: Double) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return hostNow() - loudAt < seconds
    }

    func start() {
        guard CGPreflightScreenCaptureAccess() else {  // (asking for more would bring up a question by macOS)
            emit(["type": "sound", "copy": false, "why": "not allowed"])
            return
        }
        Task { await open() }
        watch()
    }

    private func open() async {
        do {
            guard CGDisplayIsAsleep(CGMainDisplayID()) == 0 else { throw Failure(description: Played.asleep) }
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            guard let display = content.displays.first else { throw Failure(description: Played.asleep) }
            let how = SCStreamConfiguration()
            (how.width, how.height, how.minimumFrameInterval) = (2, 2, CMTime(value: 10, timescale: 1))  // (a picture belongs to it; nobody looks at it)
            (how.capturesAudio, how.sampleRate, how.channelCount) = (true, Int(Played.rate), 1)
            let stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: how, delegate: self)
            try stream.addStreamOutput(self, type: .audio, sampleHandlerQueue: pieces)
            try await stream.startCapture()
            guard opened(stream) else { try? await stream.stopCapture(); return }
            emit(["type": "sound", "copy": true])
        } catch { again((error as? Failure)?.description ?? error.localizedDescription) }
    }

    private func opened(_ stream: SCStream) -> Bool {
        lock.lock(); defer { lock.unlock() }
        (self.stream, tries) = (closed ? nil : stream, 0)
        return !closed
    }

    private func again(_ why: String) {
        lock.lock(); stream = nil; tries += 1; let n = tries, over = closed; lock.unlock()
        guard !over else { return }
        if n == 1 { emit(["type": "sound", "copy": false, "why": why]) }
        DispatchQueue.global().asyncAfter(deadline: .now() + (why == Played.asleep ? 2 : min(30, Double(n * n)))) { Task { await self.open() } }
    }

    /// After the screen was locked or the Mac slept the copy may stop without a word: the loudspeaker runs and nothing comes.
    private func watch() {
        DispatchQueue.global().asyncAfter(deadline: .now() + 3) { [self] in
            lock.lock(); let (now, over, since) = (stream, closed, hostNow() - cameAt); lock.unlock()
            guard !over else { return }
            if let now, since > 5, Output.numbers(Output.device, "gone").first == 1 {
                lock.lock(); stream = nil; cameAt = hostNow(); lock.unlock()
                Task { try? await now.stopCapture(); await open() }
            }
            watch()
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, sample.presentationTimeStamp.isValid else { return }
        try? sample.withAudioBufferList { list, _ in
            guard let first = list.first, let data = first.mData else { return }
            add(UnsafeBufferPointer(start: data.assumingMemoryBound(to: Float.self), count: Int(first.mDataByteSize) / 4), at: sample.presentationTimeStamp.seconds)
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) { again(error.localizedDescription) }

    func close() {
        lock.lock(); closed = true; let now = stream; stream = nil; lock.unlock()
        if let now { Task { try? await now.stopCapture() } }
    }
}

/// The microphone's sound without the Mac's own, in the same order and as long, 8 to 16 ms later; up to 0.1 s later while something plays,
/// because the copy of it comes that late.
final class Echo {
    private var slack = 320  // 20 ms, should the times of the copy be a little behind the loudspeaker: the canceller can only take out what came before
    private var recent: [Float] = [], lookAgain = 250, knew = false  // the last two seconds as they were heard, for find()
    static let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Played.rate, channels: 1, interleaved: false)!
    let played: Played
    let canceller = Canceller()
    let give: (AVAudioPCMBuffer) -> Void
    private let queue = DispatchQueue(label: "echo", qos: .userInteractive)
    private var waiting: [Float] = []   // heard, and not passed on yet
    private var place = 0, drift = 0.0  // the played sample that belongs to the first of them, and how far that seems to be off
    private var copy = [Float](repeating: 0, count: Canceller.block)
    private var volume: Float = 1, device = AudioObjectID(0), ears = false, muted = false, askedAt = -1e9
    private let guarding = NSLock()
    private var near: [Float] = [], places: [Int] = [], gone = 0  // for each piece passed on: how much of it was you, and the played sample that belongs to it
    private var learned = 0, sureFrom = Int.max         // pieces it has learned this room from; the piece from which on it knows the room
    private var full: Float = 0, rest: Float = 0          // what the microphone hears of the video, and what is left of that, over the last seconds
    private var told = 0, sounded = 0                      // pieces with sound, for the line in the log
    private let even: Converter, rate: Double
    private var taken = 0.0, made = 0.0  // samples into the converter, and out of it
    var lookAtDevice = true             // (not in the tests)

    init(_ played: Played, from format: AVAudioFormat, give: @escaping (AVAudioPCMBuffer) -> Void) throws {
        (self.played, self.give, rate, even) = (played, give, format.sampleRate, try Converter(from: format, to: Echo.format))
        played.came = { [weak self] in self?.queue.async { self?.pass() } }
    }

    /// What the microphone heard from this moment on.
    func add(_ buffer: AVAudioPCMBuffer, at time: Double) {
        let begins = time - taken / rate  // (the converter gives its samples in uneven pieces, so the time is taken from what goes in)
        taken += Double(buffer.frameLength)
        guard let sixteen = even.convert(buffer), let data = sixteen.floatChannelData?[0], sixteen.frameLength > 0 else { return }
        let samples = Array(UnsafeBufferPointer(start: data, count: Int(sixteen.frameLength))), at = begins + made / Played.rate
        made += Double(samples.count)
        queue.async { [self] in
            let off = at * Played.rate + Double(slack) - Double(place + waiting.count)
            if abs(off) > 40 { place += Int(off.rounded()); drift = 0; unlearn(to: 250) } else {
                drift += 0.1 * (off - drift)
                if abs(drift) > 1 { place += drift > 0 ? 1 : -1; drift -= drift > 0 ? 1 : -1 }
            }
            waiting.append(contentsOf: samples)
            pass()
        }
    }

    /// Something has changed: for so long it is not sure of the room.
    private func unlearn(to pieces: Int) {
        learned = min(learned, pieces)
        guarding.lock(); sureFrom = Int.max; guarding.unlock()
    }

    /// Does it know the room by now? After four seconds of sound, if nine tenths of what the microphone hears of it are gone.
    private func judge() {
        guard copy.contains(where: { abs($0) > 0.003 }) else { return }
        (learned, sounded) = (learned + 1, sounded + 1)
        if canceller.near < 0.3 { full = 0.995 * full + canceller.before; rest = 0.995 * rest + canceller.after }
        let sure = learned > 500 && rest < 0.1 * full
        if sure != knew { knew = sure; emit(["type": "sound", "knows": sure]) }
        if learned == lookAgain {
            lookAgain = min(2 * lookAgain, lookAgain + 7500)
            if rest > 0.3 * full { find() }
        }
        guarding.lock()
        if !sure { sureFrom = Int.max } else if sureFrom == Int.max { sureFrom = gone + near.count }
        guarding.unlock()
        if sounded == 700 || sounded - told >= 7500 {  // after 6 s of sound, then once a minute
            told = sounded
            emit(["type": "sound", "less": Double(10 * log10(max(full, 1e-9) / max(rest, 1e-9))).rounded(), "delay_ms": ((canceller.delay * Played.rate - Double(slack)) / 16).rounded(), "sure": sure])
        }
    }

    /// Nothing is taken out. Is the video heard much later than it is played (a loudspeaker over the air), or before, by the times macOS gives? Looks for the
    /// same sound in both, from 0.3 s before to 2.5 s after.
    private func find() {
        let n = recent.count, ahead = 4800, behind = 40000
        guard n == 32768 else { return }
        let fourier = Fourier(1 << 17), F = fourier.half + 1
        var heard = recent + [Float](repeating: 0, count: fourier.n - n), sound = [Float](repeating: 0, count: fourier.n)
        played.read(place + Canceller.block - n - behind, n + behind + ahead, &sound)
        var (ar, ai, br, bi) = ([Float](repeating: 0, count: F), [Float](repeating: 0, count: F), [Float](repeating: 0, count: F), [Float](repeating: 0, count: F))
        fourier.forward(&heard, &ar, &ai)
        fourier.forward(&sound, &br, &bi)
        for k in 0..<F {
            let re = ar[k] * br[k] + ai[k] * bi[k], im = ar[k] * bi[k] - ai[k] * br[k], size = (re * re + im * im).squareRoot()
            let inside = k > 200 * fourier.n / 16000 && k < 5000 * fourier.n / 16000 && size > 0
            (ar[k], ai[k]) = inside ? (re / size, im / size) : (0, 0)
        }
        fourier.inverse(&ar, &ai, &heard)
        var best: Float = 0, at = 0, all: Float = 0
        for i in 0...(ahead + behind) { all += heard[i] * heard[i]; if abs(heard[i]) > best { best = abs(heard[i]); at = i } }
        let later = behind - at, clear = best / (all / Float(ahead + behind + 1)).squareRoot()
        guard clear > 12, later < 32 || later > 6400 else { return }
        slack -= later - 320
        place -= later - 320
        canceller.forget()
        unlearn(to: 0)
        (full, rest, lookAgain) = (0, 0, 250)
        emit(["type": "sound", "moved_ms": Double(later / 16)])
    }

    /// Is it beyond doubt that what was heard between these samples was you?
    func beyondDoubt(_ from: Int, _ to: Int) -> Bool {
        guarding.lock(); let sure = from / Canceller.block >= sureFrom; guarding.unlock()
        return sure && yours(from, to) > 0.93
    }

    private func look() {
        guard lookAtDevice, hostNow() - askedAt > 0.1 else { return }
        askedAt = hostNow()
        let now = Output.device
        if now != device {
            (device, ears) = (now, Output.inYourEars(now))
            canceller.forget()
            unlearn(to: 0)
            volume = max(Output.volume(now), 0.001)
        }
        let loud = Output.volume(now)
        muted = loud < 0.001  // (turned down to nothing is -63 dB; when it is turned up again the room is the same)
        if !muted, abs(loud / volume - 1) > 0.01 {
            if loud > 8 * volume { canceller.forget(); unlearn(to: 0) } else { canceller.louder(loud / volume); unlearn(to: 375) }  // (from a whisper nothing much was learned)
            volume = loud
        }
    }

    private func pass() {
        let M = Canceller.block
        var done = 0
        var out: [Float] = []
        while waiting.count - done >= M {
            look()
            let audible = played.playing(within: 30) && !ears && !muted
            if audible {
                let age = hostNow() - Double(place + M - slack) / Played.rate
                if !played.has(place + M), age < 0.3 { break }  // its copy is still on the way
            }
            var clean = [Float](repeating: 0, count: M)
            waiting.withUnsafeBufferPointer { heard in
                if audible {
                    played.read(place, M, &copy)
                    recent.append(contentsOf: heard[done..<done + M])
                    if recent.count > 32768 { recent.removeFirst(recent.count - 32768) }
                    canceller.step(copy, heard.baseAddress! + done, &clean)
                } else { canceller.rest(heard.baseAddress! + done, &clean) }
            }
            out.append(contentsOf: clean)
            guarding.lock()
            near.append(audible ? canceller.near : 1); places.append(audible ? place : -1)
            if near.count > 12000 { near.removeFirst(4000); places.removeFirst(4000); gone += 4000 }
            guarding.unlock()
            if audible { judge() }
            place += M
            done += M
        }
        guard done > 0 else { return }
        waiting.removeFirst(done)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: Echo.format, frameCapacity: AVAudioFrameCount(out.count)), let data = buffer.floatChannelData?[0] else { return }
        data.update(from: out, count: out.count)
        buffer.frameLength = AVAudioFrameCount(out.count)
        give(buffer)
    }

    /// For --measure: the delay from the loudspeaker to the microphone, how far the two clocks have gone apart, and whether anything is taken out now.
    var state: (delay: Double, drift: Double, works: Bool) { queue.sync { (canceller.delay - Double(slack) / Played.rate, drift, played.playing(within: 30) && !ears && !muted) } }

    /// What the Mac played while this was heard; nothing when it was quiet.
    func sound(_ from: Int, _ to: Int) -> [Float] {
        guarding.lock()
        let first = max(0, from / Canceller.block - gone), last = min(places.count, to / Canceller.block - gone)
        let with = first < last ? places[first..<last].filter { $0 >= 0 } : []
        let range = with.isEmpty ? (0, 0) : (with[0], with[with.count - 1] + Canceller.block)
        guarding.unlock()
        guard range.1 > range.0, range.1 - range.0 < 30 * 16000 else { return [] }
        var copy = [Float](repeating: 0, count: range.1 - range.0)
        played.read(range.0, copy.count, &copy)
        return copy.contains { abs($0) > 0.005 } ? copy : []
    }

    /// How much of the sound between these samples was you: 0 to 1, the best tenth of a second of it.
    func yours(_ from: Int, _ to: Int) -> Float {
        guarding.lock(); defer { guarding.unlock() }
        let first = max(0, from / Canceller.block - gone), last = min(near.count, to / Canceller.block - gone + 1)
        return first < last ? near[first..<last].max()! : 1
    }
}

extension Canceller {
    /// The Mac is quiet: what is heard goes through as it is, 8 ms later like the rest.
    func rest(_ heard: UnsafePointer<Float>, _ clean: UnsafeMutablePointer<Float>) {
        clean.update(from: ew + M, count: M)
        ew.update(from: ew + M, count: M); (ew + M).update(from: heard, count: M)
        for i in 0..<M { tail[i] = heard[i] * window[M + i] * window[M + i] }
    }

    /// The volume was changed: the room's answer is as much louder.
    func louder(_ by: Float) {
        for i in 0..<N * F { Hr[i] *= by; Hi[i] *= by; P[i] = P[i] * by * by + 0.05 * (Hr[i] * Hr[i] + Hi[i] * Hi[i]) }
    }

    /// Another loudspeaker: learn it from the start.
    func forget() {
        for i in 0..<N * F { Hr[i] = 0; Hi[i] = 0; P[i] = 0.3 * pow(Float(0.9), Float(i / F)) }
        for k in 0..<F { lam[k] = 0.3; sY[k] = 0 }
    }
}
