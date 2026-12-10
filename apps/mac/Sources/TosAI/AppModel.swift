import Combine
import Foundation
import UserNotifications
import WebKit

struct Approval: Decodable { let id: String; let reason: String?; let tool: String? }

@MainActor
final class AppModel: ObservableObject {
    @Published var pendingCount = 0
    @Published var isReady = false
    @Published var errorMessage: String?
    let processes = ProcessManager()
    private var pollTask: Task<Void, Never>?
    private var knownApprovalIDs = Set<String>()
    private var webView: WKWebView?

    func start() async {
        do {
            try await processes.start(); isReady = true; requestNotifications(); pollTask = Task { await poll() }
        } catch { errorMessage = error.localizedDescription }
    }

    func stop() { pollTask?.cancel(); processes.stop() }
    func attach(webView: WKWebView) { self.webView = webView }
    func showWindow() { NSApp.activate(ignoringOtherApps: true); webView?.window?.makeKeyAndOrderFront(nil) }

    private func poll() async {
        while !Task.isCancelled {
            await refreshApprovals(); try? await Task.sleep(for: .seconds(3))
        }
    }

    private func refreshApprovals() async {
        var request = URLRequest(url: ProcessManager.apiURL.appendingPathComponent("approvals"))
        request.setValue("1", forHTTPHeaderField: "X-TosAI")
        if let token = ProcessInfo.processInfo.environment["TOSAI_API_TOKENS"]?.split(separator: ",").first?.split(separator: ":").first { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            let approvals = try JSONDecoder().decode([Approval].self, from: data); let ids = Set(approvals.map(\.id))
            let newIDs = ids.subtracting(knownApprovalIDs); if !knownApprovalIDs.isEmpty { for id in newIDs { notify(id: id, approval: approvals.first { $0.id == id }) } }
            knownApprovalIDs = ids; pendingCount = ids.count
        } catch { }
    }

    private func requestNotifications() { UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in } }
    private func notify(id: String, approval: Approval?) {
        let content = UNMutableNotificationContent(); content.title = "TosAI approval needed"
        content.body = approval?.reason ?? approval?.tool ?? "A new server change is waiting for approval."; content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }
}
