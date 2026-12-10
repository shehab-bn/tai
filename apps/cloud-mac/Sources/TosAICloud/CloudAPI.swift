import Foundation
import Security

enum CloudError: LocalizedError {
    case invalidOrigin, response(Int), keychain(OSStatus)
    var errorDescription: String? {
        switch self {
        case .invalidOrigin: return "Enter the HTTPS origin of TosAI Cloud."
        case .response(401): return "Sign-in failed or your session expired."
        case .response(426): return "Update TosAI to continue."
        case .response(let status): return "TosAI returned HTTP \(status)."
        case .keychain: return "Could not access the TosAI Keychain entry."
        }
    }
}

final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct CloudAPI {
    let origin: URL
    static let session = URLSession(configuration: .ephemeral, delegate: NoRedirects(), delegateQueue: nil)

    init(_ value: String) throws {
        guard let parts = URLComponents(string: value.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme == "https", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              ["", "/"].contains(parts.path), let url = parts.url else { throw CloudError.invalidOrigin }
        origin = url
    }

    func call<T: Decodable>(_ path: String, token: String? = nil, body: [String: String]? = nil,
                             as type: T.Type = T.self) async throws -> T {
        var request = authorizedRequest(path, token: token)
        if let body {
            request.setValue("1", forHTTPHeaderField: "X-TosAI")
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONEncoder().encode(body)
        }
        let (data, response) = try await Self.session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else { throw CloudError.response(status) }
        return try JSONDecoder().decode(type, from: data)
    }

    func authorizedRequest(_ path: String, token: String?) -> URLRequest {
        var request = URLRequest(url: origin.appendingPathComponent("api").appendingPathComponent(path))
        request.setValue("mac", forHTTPHeaderField: "X-TosAI-Platform")
        request.setValue("1", forHTTPHeaderField: "X-TosAI-App-Build")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        return request
    }

    private var entry: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.toshost.tosai.cloud",
         kSecAttrAccount as String: "\(origin.host ?? ""):\(origin.port ?? 443)"]
    }

    func loadToken() throws -> String? {
        var query = entry
        query[kSecReturnData as String] = true
        var value: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &value)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw CloudError.keychain(status) }
        return (value as? Data).flatMap { String(data: $0, encoding: .utf8) }
    }

    func saveToken(_ token: String) throws {
        let value = [kSecValueData as String: Data(token.utf8)]
        var status = SecItemUpdate(entry as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(entry.merging(value) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw CloudError.keychain(status) }
    }

    func forgetToken() throws {
        let status = SecItemDelete(entry as CFDictionary)
        guard [errSecSuccess, errSecItemNotFound].contains(status) else { throw CloudError.keychain(status) }
    }
}
