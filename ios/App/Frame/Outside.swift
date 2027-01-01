import ActivityKit
import Core
import SwiftUI
import UserNotifications
import WidgetKit

/// What is seen of standards while it is closed: widgets, the number on its icon, and the run that is followed.
@MainActor
final class Outside {
  private let desk: Desk
  private var badge = -1
  private var version = 0
  /// Runs that are followed: one that was chosen, or main's after a merge.
  private var followed: [String: (repo: String, id: Int)] = [:]
  /// Merged a moment ago, and main's run of it has not begun yet.
  private var merged: [String: Date] = [:]
  private typealias Contents = ActivityContent<StandardsActivityAttributes.ContentState>

  init(_ desk: Desk) {
    self.desk = desk
    desk.dash.onGlance = { WidgetCenter.shared.reloadAllTimelines() }
    desk.dash.onChange = { [weak self] _ in Task { await self?.looks() } }
    Ways.opens = { [weak desk] in desk?.open(path: $0) }
    for one in Activity<StandardsActivityAttributes>.activities {
      // (what was over, or stood still since yesterday, is not begun anew)
      guard one.activityState == .active, let run = Self.run(one.attributes.about) else { continue }
      followed[one.attributes.about] = run
    }
    Task { await looks() }
  }

  private static func run(_ about: String) -> (repo: String, id: Int)? {
    let parts = about.replacing("run:", with: "", maxReplacements: 1).split(separator: "/")
    guard parts.count == 3, let id = Int(parts[2]) else { return nil }
    return ("\(parts[0])/\(parts[1])", id)
  }
  private static func about(_ repo: String, _ id: Int) -> String { "run:\(repo)/\(id)" }

  func isFollowed(_ repo: String, _ id: Int) -> Bool { followed[Self.about(repo, id)] != nil }

  /// *Follow it in the island*.
  func follow(_ run: Detail, _ follows: Bool) {
    let about = Self.about(run.repo, run.id)
    guard follows else {
      followed[about] = nil
      Self.end(about, nil, .immediate)
      return desk.done("It is not followed any more.")
    }
    guard desk.choices.activities, ActivityAuthorizationInfo().areActivitiesEnabled else {
      return desk.says(why: "Live Activities are off, here or in iOS Settings")
    }
    followed[about] = (run.repo, run.id)
    show(run)
    guard
      Activity<StandardsActivityAttributes>.activities.contains(where: {
        $0.attributes.about == about && $0.activityState == .active
      })
    else {
      followed[about] = nil
      return desk.says(why: "iOS did not let it into the Dynamic Island")
    }
    desk.done("You see it in the Dynamic Island until it ends.")
  }

  /// After a merge main's next run is followed until it is green.
  func merged(_ pull: Pull) { merged[pull.repo] = .now }

  /// The number on the icon.
  func counts() {
    guard let needs = desk.dash.page(.home).value?.needs.count, needs != badge else { return }
    badge = needs
    UNUserNotificationCenter.current().setBadgeCount(needs)
  }

  private func looks() async {
    for (repo, at) in merged {
      if at.timeIntervalSinceNow < -600 { merged[repo] = nil }
      let going = desk.dash.page(.home).value?.going ?? []
      if let run = going.first(where: {
        $0.repo == repo && $0.mode == "main" && $0.created > at - 5
      }) {
        merged[repo] = nil
        if desk.choices.activities { followed[Self.about(repo, run.id)] = (repo, run.id) }
      }
    }
    for run in followed.values {
      let page = desk.dash.page(.run(run.repo, run.id))
      await page.read()
      if let it = page.value { show(it) }
    }
  }

  private func show(_ run: Detail) {
    let about = Self.about(run.repo, run.id)
    let over = run.ended != nil && !run.isGoing
    let jobs = run.jobs.filter { $0.name.isEmpty == false }
    let ended = jobs.count { $0.ended != nil }
    version = max(version + 1, Int(Date.now.timeIntervalSince1970 * 1000))
    let failed = run.failed ?? 0
    let state = StandardsActivityAttributes.ContentState(
      state: run.state, title: run.title,
      text: "\(short(run.repo)) · "
        + (failed > 0
          ? Words.count(failed, "test") + " failed"
          : over ? Words.lamp(run).word : jobs.isEmpty ? "It begins" : "\(ended) of \(jobs.count)"),
      done: jobs.isEmpty ? nil : Double(ended) / Double(jobs.count),
      startedAt: Int(run.started.timeIntervalSince1970), endsAt: nil, version: version)
    let content = Contents(state: state, staleDate: .now + 3600)
    let running = Activity<StandardsActivityAttributes>.activities.first {
      $0.attributes.about == about && $0.activityState == .active
    }
    if over {
      followed[about] = nil
      // (a red one stays until it was looked at, eight hours at most)
      if running != nil {
        Self.end(
          about, content, run.state == "passed" ? .after(.now + 300) : .after(.now + 8 * 3600))
      }
    } else if running != nil {
      Self.update(about, content)
    } else if desk.choices.activities, ActivityAuthorizationInfo().areActivitiesEnabled {
      _ = try? Activity.request(
        attributes: StandardsActivityAttributes(
          what: "run", about: about, url: "/runs/\(run.repo)/\(run.id)"),
        content: content, pushType: desk.ringer.stand == .on ? .token : nil)
    }
  }

  /// (an activity is no value that may go from one thread to another: it is found again)
  nonisolated private static func update(_ about: String, _ to: Contents) {
    Task {
      for one in Activity<StandardsActivityAttributes>.activities
      where one.attributes.about == about { await one.update(to) }
    }
  }
  nonisolated private static func end(
    _ about: String, _ last: Contents?, _ how: ActivityUIDismissalPolicy
  ) {
    Task {
      for one in Activity<StandardsActivityAttributes>.activities
      where one.attributes.about == about { await one.end(last, dismissalPolicy: how) }
    }
  }
  func forgets() {
    followed = [:]
    merged = [:]
    badge = -1
    UNUserNotificationCenter.current().setBadgeCount(0)
    Task {
      for one in Activity<StandardsActivityAttributes>.activities {
        await one.end(nil, dismissalPolicy: .immediate)
      }
    }
  }
}
