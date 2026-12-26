import Social
import Standards
import UIKit

/// "Share to NAME": leaves what was shared in the shared store under "shared", for the app to take.
final class Share: SLComposeServiceViewController {
  override func isContentValid() -> Bool { !contentText.isEmpty }

  override func didSelectPost() {
    let before = Standards.shared.value([String].self, for: "shared") ?? []
    Standards.shared.set(before + [contentText ?? ""], for: "shared")
    extensionContext?.completeRequest(returningItems: nil)
  }

  override func configurationItems() -> [Any]! { [] }
}
