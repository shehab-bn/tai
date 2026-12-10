import AppKit
import SwiftUI
import WebKit

struct TosAIWebView: NSViewRepresentable {
    let model: AppModel
    let url: URL
    func makeCoordinator() -> Coordinator { Coordinator() }
    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "tosaiChooseProjectFolder"
        )
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.load(URLRequest(url: url))
        model.attach(webView: view)
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) { }
    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
        private var choosing = false

        func userContentController(_ controller: WKUserContentController,
                                   didReceive message: WKScriptMessage,
                                   replyHandler: @escaping (Any?, String?) -> Void) {
            let origin = message.frameInfo.securityOrigin
            guard message.frameInfo.isMainFrame, origin.protocol == "http",
                  origin.host == "127.0.0.1", origin.port == 3090,
                  let window = message.webView?.window else {
                replyHandler(nil, "Folder selection is available only in the local Staff dashboard.")
                return
            }
            guard !choosing else {
                replyHandler(nil, "A folder chooser is already open.")
                return
            }
            choosing = true
            let panel = NSOpenPanel()
            panel.title = "Choose a project folder"
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.allowsMultipleSelection = false
            panel.resolvesAliases = false
            panel.beginSheetModal(for: window) { response in
                self.choosing = false
                replyHandler(response == .OK ? panel.url?.path : nil, nil)
            }
        }
    }
}
