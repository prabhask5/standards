import UserNotifications

/// Changes a push before it is shown. iOS gives it 30 seconds; then what is there is shown as it came.
final class Notifications: UNNotificationServiceExtension {
  override nonisolated func didReceive(
    _ request: UNNotificationRequest,
    withContentHandler show: @escaping (UNNotificationContent) -> Void
  ) {
    show(request.content)
  }
}
