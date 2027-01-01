import Core
import Foundation
import UIKit

/// "Open in standards": a pull request's or a run's address at GitHub is opened in the app.
final class Share: UIViewController {
  override func viewDidAppear(_ animated: Bool) {
    super.viewDidAppear(animated)
    Task {
      if let path = await path(), let url = URL(string: "standards://open" + path) { opens(url) }
      extensionContext?.completeRequest(returningItems: nil)
    }
  }

  private func path() async -> String? {
    for item in (extensionContext?.inputItems ?? []).compactMap({ $0 as? NSExtensionItem }) {
      for one in item.attachments ?? [] where one.canLoadObject(ofClass: URL.self) {
        let found: URL? = await withCheckedContinuation { goesOn in
          _ = one.loadObject(ofClass: URL.self) { url, _ in goesOn.resume(returning: url) }
        }
        guard let found else { continue }
        let parts = found.path().split(separator: "/").map(String.init)
        guard parts.count >= 4, parts[0] != "orgs" else { continue }
        // (whether it is watched says the app)
        if let way = Way(github: found, of: ["\(parts[0])/\(parts[1])"]) { return way.path }
      }
    }
    return nil
  }

  /// A share sheet may open its own app through whoever shows it.
  private func opens(_ url: URL) {
    var next: UIResponder? = self
    while let one = next {
      if let app = one as? UIApplication {
        app.open(url)
        return
      }
      next = one.next
    }
  }
}
