import Foundation

@MainActor
final class ProcessManager {
    static let apiURL = URL(string: "http://127.0.0.1:8090")!
    static let webURL = URL(string: "http://127.0.0.1:3090")!

    private(set) var projectRoot: URL?
    private var apiProcess: Process?
    private var webProcess: Process?

    init() { projectRoot = Self.findProjectRoot() }

    func start() async throws {
        guard let root = projectRoot else { throw TosAIAppError.missingRoot }
        if !(await Self.isHealthy(Self.apiURL.appendingPathComponent("health"))) {
            apiProcess = try launch("uv", arguments: ["run", "tosai", "serve", "--host", "127.0.0.1", "--port", "8090"], in: root)
            try await waitFor(Self.apiURL.appendingPathComponent("health"))
        }
        if !(await Self.isHealthy(Self.webURL)) {
            let next = root.appendingPathComponent("web/node_modules/.bin/next").path
            webProcess = try launch(next, arguments: ["dev", "-p", "3090"], in: root.appendingPathComponent("web"))
            try await waitFor(Self.webURL)
        }
    }

    func stop() {
        [apiProcess, webProcess].compactMap { $0 }.filter { $0.isRunning }.forEach { $0.terminate() }
        apiProcess = nil; webProcess = nil
    }

    private func launch(_ executable: String, arguments: [String], in directory: URL) throws -> Process {
        let task = Process(); task.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        task.arguments = [executable] + arguments; task.currentDirectoryURL = directory
        var env = ProcessInfo.processInfo.environment
        if let sock = env["SSH_AUTH_SOCK"] { env["SSH_AUTH_SOCK"] = sock }
        else if let launchdSock = Self.launchdValue("SSH_AUTH_SOCK") { env["SSH_AUTH_SOCK"] = launchdSock }
        task.environment = env; task.standardOutput = FileHandle.nullDevice; task.standardError = FileHandle.nullDevice
        try task.run(); return task
    }

    private func waitFor(_ url: URL) async throws {
        for _ in 0..<60 { if await Self.isHealthy(url) { return }; try await Task.sleep(for: .milliseconds(250)) }
        throw TosAIAppError.serviceDidNotStart(url.host ?? "service")
    }

    private static func isHealthy(_ url: URL) async -> Bool {
        var request = URLRequest(url: url); request.timeoutInterval = 0.5
        do { let (_, response) = try await URLSession.shared.data(for: request); return (response as? HTTPURLResponse)?.statusCode == 200 } catch { return false }
    }

    private static func findProjectRoot() -> URL? {
        let fm = FileManager.default
        if let value = ProcessInfo.processInfo.environment["TOSAI_PROJECT_ROOT"], fm.fileExists(atPath: value) { return URL(fileURLWithPath: value) }
        if let value = launchdValue("TOSAI_PROJECT_ROOT"), fm.fileExists(atPath: value) { return URL(fileURLWithPath: value) }
        var url = URL(fileURLWithPath: fm.currentDirectoryPath)
        for _ in 0..<5 { if fm.fileExists(atPath: url.appendingPathComponent("pyproject.toml").path) { return url }; url.deleteLastPathComponent() }
        return nil
    }

    private static func launchdValue(_ key: String) -> String? {
        let task = Process(); let pipe = Pipe(); task.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        task.arguments = ["getenv", key]; task.standardOutput = pipe; task.standardError = FileHandle.nullDevice
        try? task.run(); task.waitUntilExit(); return String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

enum TosAIAppError: LocalizedError {
    case missingRoot
    case serviceDidNotStart(String)
    var errorDescription: String? { switch self { case .missingRoot: return "Set TOSAI_PROJECT_ROOT to the TosAI directory before launching the app."; case .serviceDidNotStart(let name): return "The \(name) did not start." } }
}
