import AppKit
import SwiftUI
import UserNotifications

@main
struct TosAIApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    var body: some Scene {
        WindowGroup("TosAI") { ContentView(model: delegate.model) }
        MenuBarExtra { Button("Open TosAI") { delegate.model.showWindow() }; Divider(); Text(delegate.model.pendingCount == 0 ? "No pending approvals" : "\(delegate.model.pendingCount) pending approval(s)"); Divider(); Button("Quit TosAI") { NSApp.terminate(nil) } } label: { MenuBarLabel(count: delegate.model.pendingCount) }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let model = AppModel()
    func applicationDidFinishLaunching(_ notification: Notification) { Task { await model.start() } }
    func applicationWillTerminate(_ notification: Notification) { model.stop() }
}

struct ContentView: View {
    @ObservedObject var model: AppModel
    var body: some View { Group { if model.isReady { TosAIWebView(model: model, url: ProcessManager.webURL) } else if let error = model.errorMessage { Text(error).padding() } else { ProgressView("Starting TosAI") } }.frame(minWidth: 1000, minHeight: 700) }
}

struct MenuBarLabel: View { let count: Int; var body: some View { HStack(spacing: 3) { Image(systemName: "sparkles"); if count > 0 { Text("\(count)").font(.caption2).bold() } } } }
