// The words in a picture, read by macOS itself (Vision, on this Mac): for windows that tell
// accessibility nothing about their buttons, such as Blender's.
//
//   blackbird-read picture.png      one JSON line: [{"text": "Don't Save", "x": 0.41, "y": 0.52, "w": 0.06, "h": 0.02}, ...]
//                                 (shares of the picture's width and height, from its top left corner)
//
// blackbird.py builds it the first time it is needed.

import Foundation
import ImageIO
import Vision

@main
struct Main {
    static func main() {
        guard CommandLine.arguments.count == 2,
              let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            FileHandle.standardError.write("usage: blackbird-read picture.png\n".data(using: .utf8)!)
            exit(2)
        }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false  // names and buttons, not prose
        try? VNImageRequestHandler(cgImage: image).perform([request])
        var found: [[String: Any]] = []
        for line in request.results ?? [] {
            guard let best = line.topCandidates(1).first, best.confidence >= 0.3 else { continue }
            let box = line.boundingBox
            found.append(["text": best.string, "x": box.minX, "y": 1 - box.maxY, "w": box.width, "h": box.height])
        }
        FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: found) + "\n".data(using: .utf8)!)
    }
}
