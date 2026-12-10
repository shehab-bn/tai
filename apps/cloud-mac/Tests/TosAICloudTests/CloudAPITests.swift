import Foundation
import Testing
@testable import TosAICloud

struct CloudAPITests {
    @Test func testCloudOriginAcceptsHTTPSAndExplicitPort() throws {
        let api = try CloudAPI(" https://cloud.example.invalid:8443/ ")
        #expect(api.origin.host == "cloud.example.invalid")
        #expect(api.origin.port == 8443)
    }

    @Test func testCloudOriginRejectsNonHTTPSAndExtraURLComponents() {
        for origin in [
            "http://cloud.example.invalid",
            "https://user:pass@cloud.example.invalid",
            "https://cloud.example.invalid/api",
            "https://cloud.example.invalid?query",
            "https://cloud.example.invalid#fragment",
            "https:///missing-host"
        ] {
            #expect(throws: CloudError.self) { try CloudAPI(origin) }
        }
    }

    @Test func testRedirectDelegateDropsRedirectRequest() async throws {
        let original = try #require(URL(string: "https://cloud.example.invalid"))
        let redirect = try #require(URL(string: "https://other.example.invalid"))
        let response = try #require(HTTPURLResponse(
            url: original, statusCode: 307, httpVersion: nil,
            headerFields: ["Location": redirect.absoluteString]
        ))
        let session = URLSession(configuration: .ephemeral)
        let task = session.dataTask(with: original)
        defer { session.invalidateAndCancel() }
        let request: URLRequest? = await withCheckedContinuation { continuation in
            NoRedirects().urlSession(session, task: task, willPerformHTTPRedirection: response,
                                    newRequest: URLRequest(url: redirect)) { request in
                continuation.resume(returning: request)
            }
        }
        #expect(request == nil)
    }

    @Test func testUploadDraftKeepsBytesAndRetryKeyAcrossReopen() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: base, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: base) }
        let file = base.appendingPathComponent("example.txt")
        try Data("fixture attachment".utf8).write(to: file)
        let location = base.appendingPathComponent("draft")
        let limits = AttachmentLimits(attachment_file_bytes: 100,
                                      attachment_text_bytes: 100, attachment_files_per_message: 1)
        let draft = UploadDraft(directory: location)
        let staged = try draft.stage([file], chat: "012345abcdef", limits: limits, token: "test-device")
        let original = try Data(contentsOf: draft.body)
        try Data("a later local edit".utf8).write(to: file)
        let reopened = UploadDraft(directory: location)
        #expect(reopened.load(token: "test-device")?.key == staged.key)
        #expect(try Data(contentsOf: reopened.body) == original)
        #expect(reopened.load(token: "different-device") == nil)
        #expect(!FileManager.default.fileExists(atPath: reopened.body.path))
    }

}
