import AVFoundation
import Cocoa
// a 60 s cartoon: town, crowd, a man with sunglasses walking through the crowd, the same man on a stage, the end
let out = URL(fileURLWithPath: CommandLine.arguments[1]); try? FileManager.default.removeItem(at: out)
let w = 960, h = 540, writer = try! AVAssetWriter(outputURL: out, fileType: .mp4)
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: w, AVVideoHeightKey: h])
let pool = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32ARGB, kCVPixelBufferWidthKey as String: w, kCVPixelBufferHeightKey as String: h])
writer.add(input); writer.startWriting(); writer.startSession(atSourceTime: .zero)
func text(_ s: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat, _ c: NSColor = .white) { NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: size), .foregroundColor: c]).draw(at: NSPoint(x: x, y: y)) }
func scene(_ t: Double) {
    let k = CGFloat(t.truncatingRemainder(dividingBy: 10))
    if t < 12 { NSColor(red: 0.5, green: 0.75, blue: 0.95, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: w, height: h).fill(); for i in 0..<7 { text(["🏠","🌳","🏫","🌳","🏪","🌲","🏛"][i], CGFloat(20 + i * 135) - k * 4, 90, 110) } }
    else if t < 24 { NSColor(red: 0.12, green: 0.1, blue: 0.2, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: w, height: h).fill(); for i in 0..<40 { text(["🧑","👩","👨","👧","🧔"][i % 5], CGFloat(i % 10) * 95 + 8, CGFloat(i / 10) * 115 + 20 + sin(k * 3 + CGFloat(i)) * 6, 70) } }
    else if t < 36 { NSColor(red: 0.12, green: 0.1, blue: 0.2, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: w, height: h).fill(); for i in 0..<20 { text(["🧑","👩","👨","👧","🧔"][i % 5], CGFloat(i % 10) * 95 + 8, CGFloat(i / 10) * 330 + 20, 70) }; text("😎", 60 + k * 60, 180, 150) }
    else if t < 54 { NSColor(red: 0.25, green: 0.02, blue: 0.05, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: w, height: h).fill(); NSColor(red: 0.55, green: 0.35, blue: 0.2, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: w, height: 130).fill(); NSColor(white: 1, alpha: 0.15).setFill(); let p = NSBezierPath(); p.move(to: NSPoint(x: 480, y: 540)); p.line(to: NSPoint(x: 250, y: 110)); p.line(to: NSPoint(x: 710, y: 110)); p.fill(); text("😎", 365 + sin(k) * 15, 170, 210); text("🎤", 560, 130, 90); text("🎸", 120, 110, 120) }
    else { NSColor.black.setFill(); NSRect(x: 0, y: 0, width: w, height: h).fill(); text("The end", 360, 240, 60) }
}
for f in 0..<(60 * 10) {
    while !input.isReadyForMoreMediaData { usleep(2000) }
    var b: CVPixelBuffer?; CVPixelBufferPoolCreatePixelBuffer(nil, pool.pixelBufferPool!, &b); CVPixelBufferLockBaseAddress(b!, [])
    let g = CGContext(data: CVPixelBufferGetBaseAddress(b!), width: w, height: h, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(b!), space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue)!
    NSGraphicsContext.current = NSGraphicsContext(cgContext: g, flipped: false); autoreleasepool { scene(Double(f) / 10) }
    CVPixelBufferUnlockBaseAddress(b!, []); pool.append(b!, withPresentationTime: CMTime(value: CMTimeValue(f), timescale: 10))
}
input.markAsFinished(); let s = DispatchSemaphore(value: 0); writer.finishWriting { s.signal() }; s.wait(); print(writer.status == .completed ? "ok" : "failed")
