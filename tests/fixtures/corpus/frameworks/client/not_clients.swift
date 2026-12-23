import Foundation
func check(session: Cache) {
    session.data(from: URL(string: "https://ordinary.example.test")!)
    Cache.shared.dataTask(with: URL(string: "https://ordinary.example.test")!)
}
