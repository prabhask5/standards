import Foundation

/// What an app does once, when it was not on this device before.
public enum FirstStart {
  /// Runs `deletes` when it is sure that the file is not there, and makes the file.
  public static func only(unless known: URL, _ deletes: () -> Void) {
    do {
      _ = try FileManager.default.attributesOfItem(atPath: known.path)
    } catch CocoaError.fileReadNoSuchFile {
      let folder = known.deletingLastPathComponent()
      try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      // (first the file: where it cannot be made, nothing is deleted again and again)
      guard FileManager.default.createFile(atPath: known.path, contents: nil) else { return }
      deletes()
    } catch {}
  }
}
