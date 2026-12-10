import SwiftUI

private struct LoginResult: Decodable { let token: String }
private struct Route: Decodable, Identifiable { let profile: String; let label: String; var id: String { profile } }
private struct Chat: Decodable { let id: String }
private struct ResultFlag: Decodable { let accepted: Bool?; let ok: Bool? }
private struct Batch: Decodable {
    struct Event: Decodable {
        let type: String
        let text: String?
        let attachment_ids: [String]?
    }
    let events: [Event]
    let busy: Bool
}

@main
struct CloudApp: App {
    var body: some Scene { WindowGroup("TosAI Cloud") { ChatView() } }
}

private struct ChatView: View {
    @AppStorage("cloudOrigin") private var origin = ""
    @AppStorage("lastChat") private var lastChat = ""
    @AppStorage("lastChatDevice") private var lastChatDevice = ""
    @State private var email = ""
    @State private var password = ""
    @State private var token: String?
    @State private var routes: [Route] = []
    @State private var route = ""
    @State private var chat: Chat?
    @State private var message = ""
    @State private var transcript = ""
    @State private var error = ""
    @State private var busy = false
    @State private var signingOut = false
    @State private var operation: Task<Void, Never>?
    @State private var limits: AttachmentLimits?
    @State private var pending: PendingUpload?
    @State private var sentFiles: [NativeAttachment] = []
    @State private var uploaded: [NativeAttachment] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let token {
                HStack {
                    Picker("Model", selection: $route) {
                        ForEach(routes) { Text($0.label).tag($0.id) }
                    }.disabled(chat != nil)
                    Button("New chat") { resetChat() }
                    Button("Sign out") { beginSignOut(token) }
                }
                ScrollView { Text(transcript).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
                if busy { ProgressView().controlSize(.small).accessibilityLabel("Request in progress") }
                ForEach(sentFiles) { file in
                    Button("Download \(file.name ?? "attachment")") { download(file, token: token) }
                }
                if let limits { Text(limits.description).font(.caption) }
                if let pending {
                    Text(pending.names.joined(separator: ", "))
                    HStack {
                        if uploaded.isEmpty { Button("Retry upload") { perform { try await upload(token) } } }
                        Button("Remove attachments") { clearDraft() }
                    }
                }
                HStack {
                    Button("Attach files") { pick(token) }.disabled(limits == nil || pending != nil)
                    TextField("Message", text: $message)
                    Button("Send") { perform { try await send(token) } }
                        .disabled(message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || route.isEmpty)
                }
            } else {
                TextField("Cloud HTTPS origin", text: $origin)
                TextField("Email", text: $email)
                SecureField("Password", text: $password)
                Button("Sign in") {
                    let submitted = password
                    password = ""
                    perform { try await signIn(submitted) }
                }.disabled(email.isEmpty || password.isEmpty)
            }
            if !error.isEmpty { Text(error).foregroundStyle(.red).disabled(false) }
        }
        .disabled(busy || signingOut)
        .safeAreaInset(edge: .bottom) {
            if busy && token != nil && !signingOut {
                HStack {
                    Button("Cancel request") { operation?.cancel() }
                    if let token { Button("Sign out") { beginSignOut(token) } }
                }
            }
        }
        .padding()
        .frame(minWidth: 520, minHeight: 340)
        .task {
            if let api = try? CloudAPI(origin), let saved = try? api.loadToken() {
                perform { try await loadRoutes(api, token: saved) }
            }
        }
    }

    private func perform(_ work: @escaping @MainActor () async throws -> Void) {
        busy = true
        error = ""
        operation = Task {
            defer { busy = false; operation = nil }
            do { try await work() }
            catch CloudError.response(401) {
                if let api = try? CloudAPI(origin) { try? api.forgetToken() }
                resetChat()
                token = nil
                error = CloudError.response(401).localizedDescription
            }
            catch where Task.isCancelled { self.error = "Request cancelled." }
            catch { self.error = error.localizedDescription }
        }
    }

    private func signIn(_ password: String) async throws {
        resetChat()
        let api = try CloudAPI(origin)
        let result: LoginResult = try await api.call("auth/device/login", body: ["email": email, "password": password])
        try api.saveToken(result.token)
        try await loadRoutes(api, token: result.token)
    }

    private func loadRoutes(_ api: CloudAPI, token: String) async throws {
        routes = try await api.call("model-routes", token: token)
        route = routes.first?.id ?? ""
        self.token = token
        limits = try? await api.call("auth/device/attachment-limits", token: token)
        pending = try UploadDraft.open().load(token: token)
        let restored = pending?.chat ?? (lastChatDevice == UploadDraft.scope(token) ? lastChat : "")
        if !restored.isEmpty {
            chat = Chat(id: restored)
            do { try await refreshChat(api, id: restored, token: token) }
            catch CloudError.response(404) { resetChat() }
        }
    }

    private func beginSignOut(_ token: String) {
        signingOut = true
        let previous = operation
        previous?.cancel()
        Task {
            await previous?.value
            defer { signingOut = false }
            do { try await signOut(token) }
            catch { self.error = error.localizedDescription }
        }
    }

    private func signOut(_ token: String) async throws {
        let api = try CloudAPI(origin)
        resetChat()
        message = ""
        self.token = nil
        let localRemoval = Result { try api.forgetToken() }
        let _: ResultFlag = try await api.call("auth/device/logout", token: token, body: [:])
        try localRemoval.get()
    }

    private func resetChat() {
        clearDraft()
        chat = nil
        transcript = ""
        sentFiles = []
        lastChat = ""
        lastChatDevice = ""
    }

    private func ensureChat(_ api: CloudAPI, token: String) async throws -> String {
        if chat == nil { chat = try await api.call("sessions", token: token, body: ["profile": route]) }
        guard let id = chat?.id, id.range(of: "^[a-f0-9]{12}$", options: .regularExpression) != nil else {
            throw CloudError.response(404)
        }
        lastChat = id
        lastChatDevice = UploadDraft.scope(token)
        return id
    }

    private func clearDraft() {
        (try? UploadDraft.open())?.clear()
        pending = nil
        uploaded = []
    }

    private func pick(_ token: String) {
        guard let limits else { return }
        let picker = NSOpenPanel()
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = true
        guard picker.runModal() == .OK else { return }
        let urls = picker.urls
        perform {
            let api = try CloudAPI(origin)
            let id = try await ensureChat(api, token: token)
            try Task.checkCancellation()
            pending = try UploadDraft.open().stage(urls, chat: id, limits: limits, token: token)
            try await upload(token)
        }
    }

    private func upload(_ token: String) async throws {
        guard let pending else { return }
        let files = try await CloudAPI(origin).upload(pending, body: UploadDraft.open().body, token: token)
        if files.contains(where: { $0.unavailable == true }) {
            clearDraft()
            throw CocoaError(.fileNoSuchFile, userInfo: [NSLocalizedDescriptionKey: "A previously uploaded file is no longer available."])
        } else {
            uploaded = files
        }
    }

    private func send(_ token: String) async throws {
        let api = try CloudAPI(origin)
        let id = try await ensureChat(api, token: token)
        if pending != nil && uploaded.isEmpty { try await upload(token) }
        try Task.checkCancellation()
        try await api.send(message, ids: uploaded.map(\.id), chat: id, token: token)
        clearDraft()
        message = ""
        while !Task.isCancelled {
            if try await refreshChat(api, id: id, token: token) == false { return }
            try await Task.sleep(for: .seconds(1))
        }
    }

    @discardableResult
    private func refreshChat(_ api: CloudAPI, id: String, token: String) async throws -> Bool {
        let batch: Batch = try await api.call("sessions/\(id)/events", token: token)
        transcript = batch.events.compactMap { event in
            switch event.type {
            case "user": return event.text.map { "You: \($0)" }
            case "assistant", "error", "attachment_notice": return event.text.map { "TosAI: \($0)" }
            case "approval_needed": return "Open TosAI in your browser to review the approval."
            default: return nil
            }
        }.joined(separator: "\n\n")
        if !batch.busy {
            var seen = Set<String>()
            let groups = batch.events.compactMap(\.attachment_ids)
            var files: [NativeAttachment] = []
            for group in groups {
                let ids = group.filter { seen.insert($0).inserted }
                if !ids.isEmpty {
                    files += try await api.attachmentMetadata(chat: id, ids: ids, token: token)
                }
            }
            sentFiles = files
        }
        return batch.busy
    }

    private func download(_ file: NativeAttachment, token: String) {
        guard let id = chat?.id else { return }
        let picker = NSSavePanel()
        picker.nameFieldStringValue = file.name ?? "attachment"
        guard picker.runModal() == .OK, let target = picker.url else { return }
        perform { try await CloudAPI(origin).download(chat: id, id: file.id, token: token, to: target) }
    }
}
