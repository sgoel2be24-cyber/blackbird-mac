// The window's page in Safari's engine, as Blackbird.app loads it, but without a window: page <folder of blackbird>
// Each line of stdin is an event for the page (JSON) or, after "js ", a script whose result comes back. What the page sends goes to stdout.
import Cocoa
import WebKit

let DIR = CommandLine.arguments[1]
// FILES: test_window.py puts the app's own class here

func say(_ what: [String: Any]) {
    guard let line = try? JSONSerialization.data(withJSONObject: what) else { return }
    FileHandle.standardOutput.write(line + Data([10]))
}

final class Page: NSObject, NSApplicationDelegate, WKScriptMessageHandler {
    var web: WKWebView!
    func applicationDidFinishLaunching(_ note: Notification) {
        let setup = WKWebViewConfiguration()
        setup.setURLSchemeHandler(Files(), forURLScheme: "sky")
        setup.userContentController.add(self, name: "sky")
        let ears = "window.waits=[];const later=setTimeout;window.setTimeout=(f,ms,...a)=>{waits.push(ms);return later(f,ms,...a)};window.wrong=[];addEventListener('error',e=>wrong.push(String(e.message||e.type)),true);addEventListener('securitypolicyviolation',e=>wrong.push(e.violatedDirective));console.error=(...a)=>wrong.push(a.join(' '))"
        setup.userContentController.addUserScript(WKUserScript(source: ears, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 440, height: 168), configuration: setup)
        web.load(URLRequest(url: URL(string: "sky://app/index.html")!))
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let what = message.body as? [String: Any] else { return }
        say(what)
        if what["app"] as? String == "ready" { listen() }
    }
    func listen() {
        Thread.detachNewThread {
            while let line = readLine() {
                DispatchQueue.main.async {
                    if line.hasPrefix("js ") {
                        self.web.callAsyncJavaScript(String(line.dropFirst(3)), arguments: [:], in: nil, in: .page) { say(["result": (try? $0.get()) ?? "it went wrong"]) }
                    } else { self.web.evaluateJavaScript("sky.event(\(line))") }
                }
            }
            DispatchQueue.main.async { exit(0) }
        }
    }
}

@main
struct Main {
    static func main() {
        let page = Page()
        NSApplication.shared.setActivationPolicy(.prohibited)
        NSApplication.shared.delegate = page
        withExtendedLifetime(page) { NSApplication.shared.run() }
    }
}
