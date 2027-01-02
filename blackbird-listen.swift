// blackbird-listen: Apple's on-device speech recognition (Speech framework, macOS 26+) for blackbird.
//
// Free and local, like localdive's Moonshine, but far better with accents and names, and it can be
// told which words to expect (--words). blackbird starts it and reads one JSON object per line:
//   {"type":"status","locale":"en_US","installed":true}
//   {"type":"ready"}                                    the microphone is open
//   {"type":"volatile","text":"…","words":[["open",1.2,1.5],…],"start":1.2,"end":2.0}
//                                                       words so far; they may still change
//   {"type":"final", …the same…}                        words that will not change
//   {"type":"level","rms":0.012}                        loudness, up to 25 times a second
//   {"type":"microphone","using":"MacBook Air Microphone","instead":"External Microphone","why":"muted"}
//                                                       the one chosen in macOS cannot hear you, this one can
//   {"type":"microphone","silent":"External Microphone","allowed":true}     nothing but silence, from every one
//   {"type":"microphone","hears":"External Microphone"}     after that: now there is sound
//   {"type":"error","message":"…"}
// Options: --locale en-US   --words "Gotham Chess,Gmail"   --file speech.wav (instead of the
// microphone)   --realtime (with --file: as fast as a microphone)   --model speech (Apple's newer
// SpeechTranscriber with fastResults instead of DictationTranscriber)   --check (say whether Apple's model for the locale is installed, then exit)
// --install (let macOS download that model when it is missing)
// It stops when its standard input closes, so it never outlives blackbird.
//
// With --whisper <folder> (built with -D WHISPER, see blackbird --install-whisper) it also hears where
// your voice begins and ends (Silero), and reads stretches of what it heard again with OpenAI's
// Whisper, on this Mac's graphics chip, when blackbird asks on standard input:
//   {"id":3,"from":12.3,"to":14.5,"prompt":"Open Chrome. …"}      seconds of audio since the start
// It then also writes:
//   {"type":"voice","on":true,"at":12.4,"now":12.5}     your voice began (or, on:false, ended) at …
//   {"type":"voice","perhaps":true,"at":…,"now":…}      it has been quiet for 64 ms: perhaps it ended at …
//   {"type":"whisper","ready":true,"ms":850}            the model is loaded
//   {"type":"whisper","id":3,"text":"…","sure":-0.12,"ms":240}   sure: 0 is certain, below -0.4 a guess
// With --cohere <folder> --hear <blackbird-hear> as well, Cohere Transcribe 2 Nano reads instead: 0.05-0.1 s for a
// sentence, more of them right, and nothing written where nobody speaks. A request may then name what is on the
// screen: "names":"Inbox\nAndrew". Whisper is loaded only if Cohere cannot start or stops ("ready" says which reads).
// --pick '{"mics":[…],"chosen":"…","deaf":[]}' : which of these microphones it would take, then exit (for the tests)
// --microphone "Name" : this one instead of the one chosen in macOS   --reopen 2 : opens it anew after two seconds (for tests)
// --mac played.wav (with --file and --stay): what the Mac plays meanwhile, from the same moment on   --raw : the microphone as it is, without
//                                                       taking out what the Mac plays (blackbird-echo.swift)
// --measure 20 : for so many seconds, how much of what the Mac plays is left in the microphone's sound; numbers only, nothing is kept
// --which : which of this Mac's microphones it would take, then exit; nothing is recorded
// --stay (with --file): goes on with silence after the file, like a microphone nobody talks into
//
// Build: swiftc -O -swift-version 5 -parse-as-library -o blackbird-listen blackbird-listen.swift blackbird-echo.swift \
//          -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker blackbird-listen.plist
//        and for Whisper: -D WHISPER -import-objc-header whisper/include/whisper.h
//          whisper/libwhisper-all.a -framework Accelerate -framework Metal -framework MetalKit -lc++

import AVFoundation
import CoreAudio
import Foundation
import Speech

let emitting = NSLock()

func emit(_ object: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: object),
          let line = String(data: data, encoding: .utf8) else { return }
    emitting.lock()
    defer { emitting.unlock() }
    print(line)
    fflush(stdout)
}

func argument(_ name: String) -> String? {
    let args = CommandLine.arguments
    guard let index = args.firstIndex(of: name), index + 1 < args.count else { return nil }
    return args[index + 1]
}

func flag(_ name: String) -> Bool { CommandLine.arguments.contains(name) }

func seconds(_ time: CMTime) -> Double { time.isValid && time.isNumeric ? time.seconds : 0 }

struct Failure: Error, CustomStringConvertible {
    let description: String
}

/// A microphone of this Mac.
struct Mic {
    let id: AudioObjectID
    let uid: String, name: String
    var muted: Bool
    let builtIn: Bool, wireless: Bool

    /// The one to listen to: the one chosen in macOS, unless it is muted or sent nothing but silence (`deaf`) and the Mac's own can hear.
    /// (2026-12-28: with headphones plugged in macOS had chosen their microphone, and that was muted.)
    static func pick(_ mics: [Mic], chosen: String, deaf: Set<String>) -> (mic: Mic, instead: Mic?)? {
        let first = mics.first { $0.uid == chosen } ?? mics.first { $0.builtIn } ?? mics.first
        guard let first else { return nil }
        guard first.muted || deaf.contains(first.uid),
              let own = mics.first(where: { $0.builtIn && !$0.muted && !deaf.contains($0.uid) && $0.uid != first.uid }) else { return (first, nil) }
        return (own, first)
    }

    static func get(_ object: AudioObjectID, _ what: AudioObjectPropertySelector, input: Bool = false) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: what, mScope: input ? kAudioObjectPropertyScopeInput : kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size = UInt32(4), value: UInt32 = 0
        return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value : nil
    }

    static func text(_ object: AudioObjectID, _ what: AudioObjectPropertySelector) -> String {
        var address = AudioObjectPropertyAddress(mSelector: what, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size), value: Unmanaged<CFString>?
        return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value?.takeRetainedValue() as String? ?? "" : ""
    }

    static let system = AudioObjectID(kAudioObjectSystemObject)

    static func all() -> [Mic] {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return [] }
        return ids.filter { id in
            var streams = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams, mScope: kAudioObjectPropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
            var bytes: UInt32 = 0
            return AudioObjectGetPropertyDataSize(id, &streams, 0, nil, &bytes) == noErr && bytes > 0
        }.map { id in
            let uid = text(id, kAudioDevicePropertyDeviceUID), way = get(id, kAudioDevicePropertyTransportType)
            return Mic(id: id, uid: uid, name: text(id, kAudioObjectPropertyName), muted: get(id, kAudioDevicePropertyMute, input: true) == 1,
                       builtIn: way == kAudioDeviceTransportTypeBuiltIn && !uid.contains("Headphone"),  // (the socket for headphones is "built in" too)
                       wireless: way == kAudioDeviceTransportTypeBluetooth || way == kAudioDeviceTransportTypeBluetoothLE)
        }
    }

    static func standard() -> String { get(system, kAudioHardwarePropertyDefaultInputDevice).map { text($0, kAudioDevicePropertyDeviceUID) } ?? "" }

    static func chosen() -> String { argument("--microphone").flatMap { name in all().first { $0.name == name }?.uid } ?? standard() }
}

/// The open microphone. Everything after it gets the format of the first one, whichever it is now.
final class Microphone {
    let queue = DispatchQueue(label: "microphone")
    var engine = AVAudioEngine()
    var format: AVAudioFormat?
    var take: (AVAudioPCMBuffer, Double) -> Void = { _, _ in }  // with the time of its first sample
    var using: Mic?
    var deaf: Set<String> = []        // sent nothing but silence
    var quiet = 0.0, heard = false    // so many seconds of silence since it was opened, and whether there was ever anything else
    var told = false, closed = false, complained = false
    var watching: NSObjectProtocol?
    var could = ""                    // the one chosen in macOS that was not muted when it was opened: muting it later is your business

    func pick() -> (mic: Mic, instead: Mic?)? {
        var mics = Mic.all()
        for i in mics.indices where mics[i].uid == could { mics[i].muted = false }
        return Mic.pick(mics, chosen: Mic.chosen(), deaf: deaf)
    }

    /// Opens the one that can hear; `format` is known then.
    func open(start: Bool = true) throws {
        guard let (mic, instead) = pick() else {
            throw Failure(description: "no microphone: check System Settings → Sound → Input")
        }
        let engine = AVAudioEngine()
        let standard = mic.uid == Mic.standard()  // (that one the engine takes by itself)
        if !standard { try engine.inputNode.auAudioUnit.setDeviceID(mic.id) }
        let natural = standard ? engine.inputNode.outputFormat(forBus: 0) : engine.inputNode.inputFormat(forBus: 0)
        guard natural.sampleRate > 0 else { throw Failure(description: "no microphone: check System Settings → Sound → Input") }
        let steady = format ?? natural
        let converter = steady == natural ? nil : try Converter(from: natural, to: steady)
        format = steady
        (self.engine, using, quiet, heard, could) = (engine, mic, 0, false, instead == nil && !mic.muted ? mic.uid : "")
        engine.inputNode.installTap(onBus: 0, bufferSize: 2048, format: natural) { [weak self] buffer, when in
            guard let self else { return }
            let at = when.isHostTimeValid ? AVAudioTime.seconds(forHostTime: when.hostTime) : hostNow() - Double(buffer.frameLength) / natural.sampleRate
            if !self.heard || self.complained { self.listen(buffer, mic) }
            if converter == nil { self.take(buffer, at) } else if let even = converter?.convert(buffer) { self.take(even, at) }
        }
        if let watching { NotificationCenter.default.removeObserver(watching) }
        watching = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { [weak self] _ in self?.changed() }
        engine.prepare()
        if start { try engine.start() }
        if let instead { emit(["type": "microphone", "using": mic.name, "instead": instead.name, "why": instead.muted ? "muted" : "silent"]) }
    }

    /// A real microphone is never quite silent. One that sends only zeros in its first seconds is muted, broken or not allowed: then the next one.
    /// Only then: when you mute it later, you do not want to be heard.
    func listen(_ buffer: AVAudioPCMBuffer, _ mic: Mic) {
        guard let samples = buffer.floatChannelData?[0] else { return }
        for i in 0..<Int(buffer.frameLength) where samples[i] != 0 {
            heard = true
            if complained { complained = false; emit(["type": "microphone", "hears": mic.name]) }
            return
        }
        guard !heard else { return }
        quiet += Double(buffer.frameLength) / buffer.format.sampleRate
        guard quiet > (mic.wireless ? 4 : 1.5) else { return }
        heard = true  // (looked at once)
        queue.async { [self] in
            guard !closed, using?.uid == mic.uid else { return }
            deaf.insert(mic.uid)
            if pick()?.mic.uid != mic.uid { reopen() } else if !told {
                (told, complained) = (true, true)
                emit(["type": "microphone", "silent": mic.name, "allowed": AVCaptureDevice.authorizationStatus(for: .audio) == .authorized])
            }
        }
    }

    /// Headphones plugged in or pulled out, another microphone chosen: go along.
    func changed() {
        queue.asyncAfter(deadline: .now() + 0.4) { [self] in
            guard !closed else { return }
            if let now = pick()?.mic, now.uid == using?.uid, engine.isRunning { return }
            (deaf, told) = ([], false)
            reopen()
        }
    }

    func reopen() {
        for attempt in 1...6 {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
            do { try open(); return } catch { if attempt == 6 { emit(["type": "error", "message": "\(error)"]); exit(1) } }
            Thread.sleep(forTimeInterval: 0.4)
        }
    }

    func follow() {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectAddPropertyListenerBlock(Mic.system, &address, queue) { [weak self] _, _ in self?.changed() }
    }

    func close() {
        queue.sync { closed = true }
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
    }
}

/// Turns audio from the microphone or a file into the format the recognizer wants.
final class Converter {
    let converter: AVAudioConverter
    let output: AVAudioFormat

    init(from input: AVAudioFormat, to output: AVAudioFormat) throws {
        guard let converter = AVAudioConverter(from: input, to: output) else {
            throw Failure(description: "cannot convert \(input) to \(output)")
        }
        self.converter = converter
        self.output = output
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        let ratio = output.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio + 64)
        guard let result = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: capacity) else { return nil }
        var given = false
        var error: NSError?
        converter.convert(to: result, error: &error) { _, status in
            if given {
                status.pointee = .noDataNow
                return nil
            }
            given = true
            status.pointee = .haveData
            return buffer
        }
        return error == nil && result.frameLength > 0 ? result : nil
    }
}

/// Reports loudness up to 25 times a second of audio (as often as the microphone's pieces come: 10 to 23 times): blackbird can tell a silent
/// microphone by it, and its animation moves with your syllables.
final class Meter {
    var sum: Double = 0
    var count = 0
    var all = 0
    let rate: Double
    let every: Int

    init(sampleRate: Double) { (rate, every) = (sampleRate, Int(sampleRate / 25)) }

    func add(_ buffer: AVAudioPCMBuffer) {
        guard let samples = buffer.floatChannelData?[0] else { return }
        for i in 0..<Int(buffer.frameLength) {
            sum += Double(samples[i] * samples[i])
        }
        count += Int(buffer.frameLength)
        all += Int(buffer.frameLength)
        if count >= every {
            emit(["type": "level", "rms": (sum / Double(count)).squareRoot(), "now": Double(all) / rate])
            sum = 0
            count = 0
        }
    }
}

#if WHISPER
/// Cohere Transcribe 2 Nano, in a program of its own (blackbird-hear.cpp says why).
final class Hear {
    let process = Process()
    let into = Pipe(), from = Pipe()
    var rest = Data()
    let guarding = NSLock()
    var turn = 0

    init?(_ program: String, _ folder: String) {
        process.executableURL = URL(fileURLWithPath: program)
        process.arguments = [folder + "/text-q8.gguf", folder + "/mmproj-q8.gguf"]
        process.standardInput = into
        process.standardOutput = from
        process.standardError = FileHandle.nullDevice
        process.qualityOfService = .userInteractive
        guard (try? process.run()) != nil else { return nil }
        _ = fcntl(into.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        // 0.5 s; the very first time, macOS prepares it for this graphics chip, which takes up to 20 s
        guard within(60, { self.line() })?["ready"] as? Bool == true else {
            kill(process.processIdentifier, SIGKILL)
            return nil
        }
    }

    /// What `work` gives; if it takes longer, the program is stuck and is ended, which ends the wait too.
    func within<T>(_ seconds: Double, _ work: () -> T?) -> T? {
        guarding.lock(); turn += 1; let mine = turn; guarding.unlock()
        DispatchQueue.global().asyncAfter(deadline: .now() + seconds) { [weak self] in
            guard let self else { return }
            self.guarding.lock(); defer { self.guarding.unlock() }
            if self.turn == mine { kill(self.process.processIdentifier, SIGKILL) }
        }
        let result = work()
        guarding.lock(); turn += 1; guarding.unlock()
        return result
    }

    func line() -> [String: Any]? {
        while true {
            if let end = rest.firstIndex(of: 10) {
                let one = rest[rest.startIndex..<end]
                rest = Data(rest[(end + 1)...])
                return try? JSONSerialization.jsonObject(with: one) as? [String: Any]
            }
            let more = from.fileHandleForReading.availableData
            if more.isEmpty { return nil }
            rest.append(more)
        }
    }

    func read(_ audio: [Float], _ names: String) -> (String, Double)? {
        let expected = Data(names.utf8.prefix(60_000))
        var request = Data()
        for number in [UInt32(audio.count), UInt32(expected.count)] {
            withUnsafeBytes(of: number.littleEndian) { request.append(contentsOf: $0) }
        }
        request.append(expected)
        audio.withUnsafeBytes { request.append(contentsOf: $0) }
        guard let answer = within(4, { () -> [String: Any]? in
            guard (try? into.fileHandleForWriting.write(contentsOf: request)) != nil else { return nil }
            return line()
        }), let text = answer["text"] as? String else { return nil }
        return (text, answer["sure"] as? Double ?? 0)
    }
}

/// What the microphone heard lately, where your voice is in it, and Whisper to read it again.
final class Whisper {
    static let rate = 16000
    static let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(rate),
                                      channels: 1, interleaved: false)!
    let folder: String
    let converter: Converter
    let lock = NSLock()
    var samples: [Float] = []   // the last minute or so
    var dropped = 0             // samples before those
    let hearing = DispatchQueue(label: "voice", qos: .userInteractive)
    let reading = DispatchQueue(label: "whisper", qos: .userInitiated)
    var newest = 0              // the last request: older ones still waiting are not worth reading

    // the voice detector (only touched on `hearing`)
    var detector: OpaquePointer?
    var listened = 0            // samples it has judged
    var talking = false
    var loud = 0, quiet = 0     // windows in a row with, without a voice
    static let window = 512     // 32 ms
    var echo: Echo?             // what the Mac plays is taken out there

    init(folder: String, from input: AVAudioFormat) throws {
        self.folder = folder
        converter = try Converter(from: input, to: Whisper.format)
        whisper_log_set({ _, _, _ in }, nil)
        var how = whisper_vad_default_context_params()
        how.n_threads = 1
        how.use_gpu = false
        detector = whisper_vad_init_from_file_with_params(folder + "/ggml-silero-v6.2.0.bin", how)
        guard detector != nil else { throw Failure(description: "the voice detector could not be loaded") }
        reading.async { self.load() }
    }

    var context: OpaquePointer?  // only touched on `reading`
    var cohere: Hear?            // likewise; reads instead of Whisper when it is there

    func load(whisperOnly: Bool = false) {
        let begun = Date()
        if !whisperOnly, let folder = argument("--cohere"), let program = argument("--hear"), let hear = Hear(program, folder) {
            cohere = hear
            emit(["type": "whisper", "ready": true, "by": "cohere", "ms": Int(Date().timeIntervalSince(begun) * 1000)])
            return
        }
        var how = whisper_context_default_params()
        how.flash_attn = true
        context = whisper_init_from_file_with_params(folder + "/ggml-large-v3-turbo-q5_0.bin", how)
        guard context != nil else {
            emit(["type": "whisper", "ready": false])
            return
        }
        _ = read([Float](repeating: 0, count: Whisper.rate), "")  // the first run is slow: not on your words
        emit(["type": "whisper", "ready": true, "by": "whisper", "ms": Int(Date().timeIntervalSince(begun) * 1000)])
    }

    func add(_ buffer: AVAudioPCMBuffer) {
        guard let converted = converter.convert(buffer), let data = converted.floatChannelData?[0] else { return }
        lock.lock()
        samples.append(contentsOf: UnsafeBufferPointer(start: data, count: Int(converted.frameLength)))
        if samples.count > 90 * Whisper.rate {
            let extra = samples.count - 60 * Whisper.rate
            samples.removeFirst(extra)
            dropped += extra
        }
        lock.unlock()
        hearing.async { self.listen() }
    }

    /// Where your voice begins (two windows in a row) and ends (five without it, 160 ms).
    func listen() {
        while true {
            lock.lock()
            let end = dropped + samples.count
            guard end - listened >= Whisper.window, listened >= dropped else {
                if listened < dropped { listened = dropped }
                lock.unlock()
                return
            }
            let from = listened - dropped
            let piece = Array(samples[from..<from + Whisper.window])
            lock.unlock()
            listened += Whisper.window
            guard whisper_vad_detect_speech_no_reset(detector, piece, Int32(piece.count)) else { continue }
            var voice = whisper_vad_probs(detector)[0]
            let you = echo?.yours(listened - Whisper.window, listened) ?? 1
            if you < (talking ? 0.3 : 0.55) { voice = 0 }  // a voice, but the video's
            loud = voice >= 0.5 ? loud + 1 : 0
            quiet = voice < 0.35 ? quiet + 1 : 0
            let now = Double(end) / Double(Whisper.rate)
            if !talking && loud >= 2 {
                talking = true
                emit(["type": "voice", "on": true, "now": now,
                      "at": Double(listened - loud * Whisper.window) / Double(Whisper.rate)])
            } else if talking && quiet == 2 {  // perhaps the end: blackbird has it read already
                emit(["type": "voice", "perhaps": true, "now": now,
                      "at": Double(listened - quiet * Whisper.window) / Double(Whisper.rate)])
            } else if talking && quiet >= 5 {
                talking = false
                emit(["type": "voice", "on": false, "now": now,
                      "at": Double(listened - quiet * Whisper.window) / Double(Whisper.rate)])
            } else if !talking && quiet % 900 == 899 {  // half a minute of silence: forget the room
                whisper_vad_reset_state(detector)
            }
        }
    }

    /// One line from blackbird: read this stretch.
    func ask(_ line: String) {
        guard let data = line.data(using: .utf8),
              let wanted = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = wanted["id"] as? Int, let from = wanted["from"] as? Double else { return }
        let to = wanted["to"] as? Double
        let prompt = wanted["prompt"] as? String ?? "", names = wanted["names"] as? String ?? ""
        lock.lock()
        newest = id
        lock.unlock()
        reading.async {
            self.lock.lock()
            let stale = id < self.newest
            let end = self.dropped + self.samples.count
            let first = min(end, max(self.dropped, Int(from * Double(Whisper.rate))))
            let last = max(first, min(end, to.map { Int($0 * Double(Whisper.rate)) } ?? end))
            let audio = stale ? [] : Array(self.samples[first - self.dropped..<last - self.dropped])
            self.lock.unlock()
            guard !stale else { return }
            let begun = Date()
            var result: [String: Any] = ["type": "whisper", "id": id, "seconds": Double(audio.count) / Double(Whisper.rate)]
            var heard: (String, Double)?
            if audio.count > Whisper.rate / 10, let hear = self.cohere {
                heard = hear.read(audio, names)
                if heard == nil {  // it stopped: Whisper from now on, with this very sentence
                    self.cohere = nil
                    self.load(whisperOnly: true)
                }
            }
            if heard == nil, self.context != nil, audio.count > Whisper.rate / 10 { heard = self.read(audio, prompt) }
            if let (text, sure) = heard {
                result["text"] = text
                result["sure"] = sure
                // what the Mac said meanwhile, so that blackbird can tell it from what you say
                if !text.isEmpty, let echo = self.echo, !echo.beyondDoubt(first, last) {
                    let sound = echo.sound(first - Whisper.rate / 2, last)
                    if !sound.isEmpty {
                        result["yours"] = Double(echo.yours(first, last))
                        result["mac"] = self.cohere?.read(sound, "")?.0 ?? ""  // (Whisper would take too long for both)
                    }
                }
            } else {
                result["text"] = ""
                result["failed"] = self.context == nil && self.cohere == nil
            }
            result["ms"] = Int(Date().timeIntervalSince(begun) * 1000)
            emit(result)
        }
    }

    /// Whisper looks at 30 s at a time. Looking at 15 s takes 0.24 s instead of 0.6 on an M5 and is as
    /// good; at less than that it starts to repeat itself (measured 2026-12-22).
    func read(_ audio: [Float], _ prompt: String) -> (String, Double) {
        let seconds = Double(audio.count) / Double(Whisper.rate)
        var padded = audio
        if padded.count < Whisper.rate * 11 / 10 {
            padded += [Float](repeating: 0, count: Whisper.rate * 11 / 10 - padded.count)
        }
        var how = whisper_full_default_params(WHISPER_SAMPLING_GREEDY)
        how.n_threads = 4
        how.print_progress = false
        how.print_realtime = false
        how.print_timestamps = false
        how.no_context = true
        how.suppress_nst = true
        how.temperature_inc = 0
        how.single_segment = seconds < 28
        how.max_tokens = seconds < 28 ? Int32(seconds * 7) + 12 : 0
        how.audio_ctx = Int32(min(1500, max(768, Int(seconds * 50) + 64)))
        var words = "", total = 0.0, count = 0
        "en".withCString { language in
            prompt.withCString { expected in
                how.language = language
                how.initial_prompt = expected
                guard whisper_full(context, how, padded, Int32(padded.count)) == 0 else { return }
                for segment in 0..<whisper_full_n_segments(context) {
                    words += String(cString: whisper_full_get_segment_text(context, segment))
                    for token in 0..<whisper_full_n_tokens(context, segment) {
                        let data = whisper_full_get_token_data(context, segment, token)
                        if data.id < whisper_token_eot(context) {
                            total += Double(data.plog)
                            count += 1
                        }
                    }
                }
            }
        }
        return (words.trimmingCharacters(in: .whitespacesAndNewlines), count > 0 ? total / Double(count) : 0)
    }
}
#endif

/// Reads standard input until it closes; each line is a request for Whisper.
func waitForEndOfInput(_ each: @escaping (String) -> Void = { _ in }) async {
    await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
        DispatchQueue.global().async {
            while let line = readLine() { each(line) }
            done.resume()
        }
    }
}

/// One result: each word with the stretch of audio it came from, so blackbird never acts twice on
/// the same speech when Apple revises or finalizes words it already sent.
func report(_ text: AttributedString, _ isFinal: Bool, _ range: CMTimeRange) {
    var words: [[Any]] = []
    for run in text.runs {
        let word = String(text[run.range].characters)
        if let time = run.audioTimeRange {
            words.append([word, seconds(time.start), seconds(time.end)])
        } else {
            words.append([word])
        }
    }
    emit(["type": isFinal ? "final" : "volatile", "text": String(text.characters), "words": words,
          "start": seconds(range.start), "end": seconds(range.end)])
}

@main
struct Listen {
    static func main() async {
        do {
            try await run()
        } catch {
            emit(["type": "error", "message": "\(error)"])
            exit(1)
        }
        exit(0)
    }

    /// Numbers for each second: how loud the Mac plays, what the microphone hears, what is left of it.
    static func measure(_ time: Double) async throws {
        let microphone = Microphone(), played = Played(), guarding = NSLock()
        var heard = 0.0, hears = 0, left = 0.0, n = 0, all = 0, late = 0.0
        try microphone.queue.sync { try microphone.open(start: false) }
        let echo = try Echo(played, from: microphone.format!) { buffer in
            guard let data = buffer.floatChannelData?[0] else { return }
            guarding.lock(); for i in 0..<Int(buffer.frameLength) { left += Double(data[i] * data[i]) }; n += Int(buffer.frameLength); all += Int(buffer.frameLength); guarding.unlock()
        }
        microphone.take = { buffer, at in
            guard let data = buffer.floatChannelData?[0] else { return }
            guarding.lock(); hears += Int(buffer.frameLength); for i in 0..<Int(buffer.frameLength) { heard += Double(data[i] * data[i]) }; late = max(late, hostNow() - at); guarding.unlock()
            echo.add(buffer, at: at)
        }
        played.start()
        try microphone.queue.sync { try microphone.engine.start() }
        for second in 1...max(1, Int(time)) {
            try await Task.sleep(nanoseconds: 1_000_000_000)
            var copy = [Float](repeating: 0, count: 16000)
            played.read(Int((hostNow() - 1.1) * Played.rate), 16000, &copy)
            func decibels(_ sum: Double, _ count: Int) -> Double { (100 * log10(sum / Double(max(1, count)) + 1e-10)).rounded() / 10 }
            let (h, hc, l, count, whole, longest) = guarding.withLock { defer { (heard, hears, left, n, late) = (0, 0, 0, 0, 0) }; return (heard, hears, left, n, all, late) }
            let state = echo.state
            emit(["second": second, "mac": decibels(copy.reduce(0) { $0 + Double($1 * $1) }, 16000), "microphone": decibels(h, hc), "left": decibels(l, count), "you": Double(echo.yours(whole - count, whole)),
                  "delay_ms": (state.delay * 1000).rounded(), "drift": (state.drift * 10).rounded() / 10, "works": state.works, "piece_ms": (longest * 1000).rounded()])
        }
        microphone.close(); played.close()
    }

    static func run() async throws {
        if flag("--which") {
            guard let (mic, instead) = Mic.pick(Mic.all(), chosen: Mic.chosen(), deaf: []) else { throw Failure(description: "no microphone") }
            emit(["using": mic.name, "instead": instead?.name ?? ""])
            return
        }
        if let text = argument("--pick"), let given = try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any] {
            let mics = (given["mics"] as? [[String: Any]] ?? []).map { Mic(id: 0, uid: $0["name"] as? String ?? "", name: $0["name"] as? String ?? "", muted: $0["muted"] as? Bool ?? false, builtIn: $0["own"] as? Bool ?? false, wireless: false) }
            let taken = Mic.pick(mics, chosen: given["chosen"] as? String ?? "", deaf: Set(given["deaf"] as? [String] ?? []))
            emit(["using": taken?.mic.name ?? "", "instead": taken?.instead?.name ?? ""])
            return
        }
        if let time = argument("--measure").flatMap(Double.init) { try await measure(time); return }
        let wanted = Locale(identifier: argument("--locale") ?? Locale.current.identifier)
        // --model speech: Apple's newer SpeechTranscriber with fastResults (words sooner);
        // the default is DictationTranscriber.
        let fast = argument("--model") == "speech"
        let found = fast ? await SpeechTranscriber.supportedLocale(equivalentTo: wanted)
                         : await DictationTranscriber.supportedLocale(equivalentTo: wanted)
        guard let locale = found else {
            throw Failure(description: "Apple's speech recognition does not support \(wanted.identifier)")
        }
        let modules: [any SpeechModule]
        let makeReader: () -> Task<Void, Error>
        if fast {
            let transcriber = SpeechTranscriber(
                locale: locale, transcriptionOptions: [],
                reportingOptions: [.volatileResults, .fastResults], attributeOptions: [.audioTimeRange])
            modules = [transcriber]
            makeReader = { Task { for try await r in transcriber.results { report(r.text, r.isFinal, r.range) } } }
        } else {
            let transcriber = DictationTranscriber(
                locale: locale, contentHints: [], transcriptionOptions: [.punctuation],
                reportingOptions: [.volatileResults, .frequentFinalization],
                attributeOptions: [.audioTimeRange])
            modules = [transcriber]
            makeReader = { Task { for try await r in transcriber.results { report(r.text, r.isFinal, r.range) } } }
        }

        var installed = await AssetInventory.status(forModules: modules) == .installed
        emit(["type": "status", "locale": locale.identifier, "installed": installed,
              "model": fast ? "speech" : "dictation"])
        if !installed && flag("--install"),
           let request = try await AssetInventory.assetInstallationRequest(supporting: modules) {
            emit(["type": "status", "installing": true])
            try await request.downloadAndInstall()
            installed = await AssetInventory.status(forModules: modules) == .installed
            emit(["type": "status", "locale": locale.identifier, "installed": installed])
        }
        if flag("--check") {
            // Only the status: asking macOS for an installation request can start a download.
            exit(installed ? 0 : 3)
        }
        guard installed else {
            throw Failure(description: "Apple's speech model for \(locale.identifier) is not installed")
        }

        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: modules) else {
            throw Failure(description: "no audio format for the recognizer")
        }
        let analyzer = SpeechAnalyzer(modules: modules)
        if let words = argument("--words"), !words.isEmpty {
            let context = AnalysisContext()
            context.contextualStrings[.general] = words.split(separator: ",")
                .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            try await analyzer.setContext(context)
        }
        try await analyzer.prepareToAnalyze(in: format)

        let (input, feed) = AsyncStream.makeStream(of: AnalyzerInput.self)
        let reader = makeReader()
        try await analyzer.start(inputSequence: input)

        if let path = argument("--file") {
            let file = try AVAudioFile(forReading: URL(fileURLWithPath: path))
            let converter = try Converter(from: file.processingFormat, to: format)
            if flag("--stay") {  // stand in for a microphone: the file, then silence
                let step = AVAudioFrameCount(file.processingFormat.sampleRate / 20)  // (a microphone's pieces come every 43 ms)
                #if WHISPER
                let whisper = try argument("--whisper").map { try Whisper(folder: $0, from: Echo.format) }
                #endif
                let over = Task {
                    await waitForEndOfInput { line in
                        #if WHISPER
                        whisper?.ask(line)
                        #endif
                    }
                    _exit(0)
                }
                emit(["type": "ready"])
                let meter = Meter(sampleRate: Played.rate), played = Played()
                let last = try Converter(from: Echo.format, to: format)
                let echo = try Echo(played, from: file.processingFormat) { buffer in
                    meter.add(buffer)
                    #if WHISPER
                    whisper?.add(buffer)
                    #endif
                    if let converted = last.convert(buffer) { feed.yield(AnalyzerInput(buffer: converted)) }
                }
                echo.lookAtDevice = false
                #if WHISPER
                whisper?.echo = echo
                #endif
                var sound: [Float] = []
                if let path = argument("--mac"), !flag("--raw") {
                    let file = try AVAudioFile(forReading: URL(fileURLWithPath: path))
                    if let all = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)) {
                        try file.read(into: all)
                        if let same = try Converter(from: file.processingFormat, to: Echo.format).convert(all), let data = same.floatChannelData?[0] { sound = Array(UnsafeBufferPointer(start: data, count: Int(same.frameLength))) }
                    }
                }
                let began = hostNow()
                var gone = 0.0, copied = 0
                while !over.isCancelled {
                    guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: step) else { break }
                    if file.framePosition < file.length { try file.read(into: buffer) }
                    if buffer.frameLength < step, let data = buffer.floatChannelData?[0] {
                        for i in Int(buffer.frameLength)..<Int(step) { data[i] = 0 }
                        buffer.frameLength = step
                    }
                    echo.add(buffer, at: began + gone)
                    gone += 0.05
                    let ahead = began + gone - hostNow()
                    if ahead > 0 { try await Task.sleep(nanoseconds: UInt64(ahead * 1_000_000_000)) }
                    while copied < sound.count, Double(copied + 320) / Played.rate < hostNow() - began - 0.04 {  // (the copy comes 40 ms late, in pieces of 20)
                        let piece = Array(sound[copied..<min(sound.count, copied + 320)])
                        piece.withUnsafeBufferPointer { played.add($0, at: began + Double(copied) / Played.rate) }
                        copied += 320
                    }
                }
                return
            }
            while file.framePosition < file.length {
                guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 4096)
                else { break }
                try file.read(into: buffer)
                if buffer.frameLength == 0 { break }
                if let converted = converter.convert(buffer) {
                    feed.yield(AnalyzerInput(buffer: converted))
                }
                if flag("--realtime") {  // as fast as a microphone, for tests of timing
                    let seconds = Double(buffer.frameLength) / file.processingFormat.sampleRate
                    try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
                }
            }
            feed.finish()
            try await analyzer.finalizeAndFinishThroughEndOfInput()
            try await reader.value
            emit(["type": "done"])
            return
        }

        let microphone = Microphone()
        try microphone.queue.sync { try microphone.open(start: false) }
        let converter = try Converter(from: Echo.format, to: format)
        let meter = Meter(sampleRate: Played.rate), played = Played()
        #if WHISPER
        let whisper = try argument("--whisper").map { try Whisper(folder: $0, from: Echo.format) }
        #endif
        let echo = try Echo(played, from: microphone.format!) { buffer in
            meter.add(buffer)
            #if WHISPER
            whisper?.add(buffer)
            #endif
            if let converted = converter.convert(buffer) {
                feed.yield(AnalyzerInput(buffer: converted))
            }
        }
        #if WHISPER
        whisper?.echo = echo
        #endif
        microphone.take = { buffer, time in echo.add(buffer, at: time) }
        if !flag("--raw") { played.start() }
        try microphone.queue.sync { try microphone.engine.start() }
        microphone.follow()
        if let after = argument("--reopen").flatMap(Double.init) { microphone.queue.asyncAfter(deadline: .now() + after) { microphone.reopen() } }
        emit(["type": "ready"])
        await waitForEndOfInput { line in
            #if WHISPER
            whisper?.ask(line)
            #endif
        }
        microphone.close()
        played.close()
        #if WHISPER
        if whisper != nil { _exit(0) }  // Metal complains when it is taken down in order (whisper.cpp 1.9.6)
        #endif
        feed.finish()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
    }
}
