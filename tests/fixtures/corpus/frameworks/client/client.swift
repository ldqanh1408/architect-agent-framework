import Foundation
func run(target: String) async throws {
    let url = URL(string: "https://billing.example.test")!
    _ = try await URLSession.shared.data(from: url)
    var request = URLRequest(url: URL(string: target)!)
    request.httpMethod = "POST"
    _ = try await URLSession.shared.data(for: request)
    client.data(from: url)
}
