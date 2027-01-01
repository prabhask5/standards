import Foundation

/// What an app does once, when it was not on this device before.
public enum FirstStart {
  /// Runs `deletes` when it is sure that the app was never here, and makes the file that says it is now.
  /// `wasHere` is asked only where the file is missing: whether a version from before the file was here, or nil
  /// where that cannot be told now. Then nothing is deleted or made, and the next start asks again.
  public static func only(
    unless known: URL, wasHere: () -> Bool? = { false }, _ deletes: () -> Void
  ) {
    do {
      _ = try FileManager.default.attributesOfItem(atPath: known.path)
    } catch CocoaError.fileReadNoSuchFile {
      guard let before = wasHere() else { return }
      let folder = known.deletingLastPathComponent()
      try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      // (first the file: where it cannot be made, nothing is deleted again and again)
      guard FileManager.default.createFile(atPath: known.path, contents: nil), !before else {
        return
      }
      deletes()
    } catch {}
  }
}
