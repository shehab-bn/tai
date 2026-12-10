import CryptoKit
import Foundation

struct AttachmentLimits: Decodable {
    let attachment_file_bytes: Int
    let attachment_text_bytes: Int
    let attachment_files_per_message: Int

    var description: String {
        "Up to \(attachment_files_per_message) files. Image/PDF: \(attachment_file_bytes) bytes; text: \(attachment_text_bytes) bytes."
    }
}

struct NativeAttachment: Decodable, Identifiable {
    let id: String
    let name: String?
    let unavailable: Bool?
}

struct PendingUpload: Codable {
    let chat: String
    let key: String
    let names: [String]
    // The body is persisted separately so retries send the exact original bytes.
    let scope: String
    var boundary: String { "TosAI-" + key }

    enum CodingKeys: String, CodingKey { case chat, key, names, scope }

    init(chat: String, names: [String], scope: String) {
        self.chat = chat
        key = UUID().uuidString
        self.names = names
        self.scope = scope
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        chat = try values.decode(String.self, forKey: .chat)
        key = try values.decode(String.self, forKey: .key)
        names = try values.decode([String].self, forKey: .names)
        scope = try values.decode(String.self, forKey: .scope)
    }
}

struct UploadDraft {
    let directory: URL
    var receipt: URL { directory.appendingPathComponent("request.json") }
    var body: URL { directory.appendingPathComponent("body") }

    static func open() throws -> UploadDraft {
        let root = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                               appropriateFor: nil, create: true)
        return UploadDraft(directory: root.appendingPathComponent("TosAICloud/upload",
                                                                   isDirectory: true))
    }

    static func scope(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    func load(token: String) -> PendingUpload? {
        guard let data = try? Data(contentsOf: receipt),
              let draft = try? JSONDecoder().decode(PendingUpload.self, from: data),
              draft.scope == Self.scope(token), FileManager.default.fileExists(atPath: body.path) else {
            clear()
            return nil
        }
        return draft
    }

    func clear() { try? FileManager.default.removeItem(at: directory) }

    func stage(_ urls: [URL], chat: String, limits: AttachmentLimits, token: String) throws -> PendingUpload {
        guard !urls.isEmpty, urls.count <= limits.attachment_files_per_message else {
            throw CocoaError(.fileWriteUnknown)
        }
        let names = urls.map(\.lastPathComponent)
        guard names.allSatisfy({ !$0.isEmpty && !$0.contains(where: { $0.isNewline || $0 == "\"" || $0 == "\\" }) }) else {
            throw CocoaError(.fileWriteInvalidFileName)
        }
        let pending = PendingUpload(chat: chat, names: names, scope: Self.scope(token))
        clear()
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            guard FileManager.default.createFile(atPath: body.path, contents: nil,
                                                  attributes: [.posixPermissions: 0o600]) else {
                throw CocoaError(.fileWriteUnknown)
            }
            let writer = try FileHandle(forWritingTo: body)
            defer { try? writer.close() }
            for (url, name) in zip(urls, names) {
                try writer.write(contentsOf: Data("--\(pending.boundary)\r\nContent-Disposition: form-data; name=\"files\"; filename=\"\(name)\"\r\n\r\n".utf8))
                let reader = try FileHandle(forReadingFrom: url)
                defer { try? reader.close() }
                var count = 0
                while let bytes = try reader.read(upToCount: 65536), !bytes.isEmpty {
                    count += bytes.count
                    guard count <= max(limits.attachment_file_bytes, limits.attachment_text_bytes) else {
                        throw CocoaError(.fileWriteOutOfSpace)
                    }
                    try writer.write(contentsOf: bytes)
                }
                try writer.write(contentsOf: Data("\r\n".utf8))
            }
            try writer.write(contentsOf: Data("--\(pending.boundary)--\r\n".utf8))
            try JSONEncoder().encode(pending).write(to: receipt, options: .atomic)
            return pending
        } catch {
            clear()
            throw error
        }
    }
}

extension CloudAPI {
    func upload(_ pending: PendingUpload, body: URL, token: String) async throws -> [NativeAttachment] {
        var request = authorizedRequest("sessions/\(pending.chat)/attachments", token: token)
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-TosAI")
        request.setValue(pending.key, forHTTPHeaderField: "Idempotency-Key")
        request.setValue("multipart/form-data; boundary=\(pending.boundary)", forHTTPHeaderField: "Content-Type")
        let (data, response) = try await Self.session.upload(for: request, fromFile: body)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 201 else {
            if status == 401 { throw CloudError.response(status) }
            struct Failure: Decodable { let detail: String }
            if let failure = try? JSONDecoder().decode(Failure.self, from: data) {
                throw NSError(domain: "TosAIUpload", code: status,
                              userInfo: [NSLocalizedDescriptionKey: failure.detail])
            }
            throw CloudError.response(status)
        }
        return try JSONDecoder().decode([NativeAttachment].self, from: data)
    }

    func attachmentMetadata(chat: String, ids: [String], token: String) async throws -> [NativeAttachment] {
        var request = authorizedRequest("sessions/\(chat)/attachments", token: token)
        guard let url = request.url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw CloudError.invalidOrigin
        }
        parts.queryItems = ids.map { URLQueryItem(name: "ids", value: $0) }
        request.url = parts.url
        let (data, response) = try await Self.session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw CloudError.response(status) }
        return try JSONDecoder().decode([NativeAttachment].self, from: data)
    }

    func download(chat: String, id: String, token: String, to target: URL) async throws {
        let request = authorizedRequest("sessions/\(chat)/attachments/\(id)", token: token)
        let (file, response) = try await Self.session.download(for: request)
        defer { try? FileManager.default.removeItem(at: file) }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw CloudError.response(status) }
        try Data(contentsOf: file).write(to: target, options: .atomic)
    }

    func send(_ text: String, ids: [String], chat: String, token: String) async throws {
        var request = authorizedRequest("sessions/\(chat)/messages", token: token)
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-TosAI")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["text": text, "attachment_ids": ids])
        let (_, response) = try await Self.session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else { throw CloudError.response(status) }
    }
}
