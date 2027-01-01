import AVFoundation
import CoreHaptics
import UIKit

/// What is heard: a signal box. Everything is made here from a few tones and noise.
nonisolated enum Sound: String, CaseIterable, Sendable {
  case relay, key, latch, lever, bell, bells, stop, joint, by, brake, rise, glass
}

/// What is felt.
nonisolated enum Haptic: String, CaseIterable, Sendable {
  case tick, tap, thud, rise, success, warning, error
}

/// `Feel.play(.tap, .latch)`. Sounds follow the silent switch and go beside music.
enum Feel {
  /// The two switches of Settings.
  static var sound: Bool {
    get { UserDefaults.standard.object(forKey: "feel.sound") as? Bool ?? true }
    set { UserDefaults.standard.set(newValue, forKey: "feel.sound") }
  }
  static var haptics: Bool {
    get { UserDefaults.standard.object(forKey: "feel.haptics") as? Bool ?? true }
    set { UserDefaults.standard.set(newValue, forKey: "feel.haptics") }
  }

  static func play(_ haptic: Haptic?, _ sound: Sound? = nil) {
    if let haptic, haptics { Hand.shared.play(haptic) }
    if let sound, self.sound { Shop.shared.play(sound) }
  }
  static func play(_ sound: Sound) { play(nil, sound) }

  /// Makes the sounds ready, away from the main thread. Once, while the opening runs.
  static func ready() {
    Shop.shared.make()
    Hand.shared.ready()
  }
}

// MARK: - heard

/// One small noise or tone of a sound. Times in seconds.
nonisolated private enum Piece: Sendable {
  enum Wave { case sine, triangle, square, saw }
  /// White noise through a band-pass whose middle goes from `from` to `to`.
  case noise(at: Double, long: Double, loud: Double, from: Double, to: Double, q: Double)
  case tone(from: Double, to: Double, at: Double, long: Double, loud: Double, wave: Wave)

  var end: Double {
    switch self {
    case .noise(let at, let long, _, _, _, _): at + long
    case .tone(_, _, let at, let long, _, _): at + long
    }
  }
}

nonisolated private func noise(
  _ at: Double, _ long: Double, _ loud: Double, _ from: Double, _ q: Double, to: Double? = nil
) -> Piece { .noise(at: at, long: long, loud: loud, from: from, to: to ?? from, q: q) }
nonisolated private func tone(
  _ from: Double, _ to: Double, _ at: Double, _ long: Double, _ loud: Double,
  _ wave: Piece.Wave = .sine
) -> Piece { .tone(from: from, to: to, at: at, long: long, loud: loud, wave: wave) }
/// Brass: five tones, the higher the shorter.
nonisolated private func brass(_ f: Double, _ at: Double, _ loud: Double, _ long: Double) -> [Piece]
{
  [(1, 1), (2.02, 0.5), (2.76, 0.34), (4.1, 0.2), (5.4, 0.1)].map { k, a in
    tone(f * k, f * k, at, long / k.squareRoot(), loud * a)
  }
}

nonisolated extension Sound {
  fileprivate var pieces: [Piece] {
    switch self {
    case .relay: [noise(0, 0.03, 0.5, 3200, 3), tone(1500, 1500, 0, 0.025, 0.1, .square)]
    case .key: [tone(520, 380, 0, 0.06, 0.16, .triangle), noise(0, 0.02, 0.3, 2400, 2)]
    case .latch: [noise(0, 0.04, 0.6, 1700, 4), tone(240, 150, 0, 0.07, 0.3, .square)]
    case .lever:
      [
        noise(0, 0.05, 0.8, 900, 2), tone(180, 70, 0, 0.16, 0.5, .triangle),
        noise(0.055, 0.09, 0.9, 420, 1.5), tone(96, 48, 0.055, 0.26, 0.7),
      ]
    case .bell: brass(988, 0, 0.22, 1.1)
    case .bells: brass(988, 0, 0.2, 1.1) + brass(1319, 0.13, 0.22, 1.4)
    case .stop: brass(494, 0, 0.2, 0.5) + brass(466, 0.16, 0.2, 0.7)
    case .joint:
      [
        tone(110, 60, 0, 0.07, 0.5), noise(0, 0.03, 0.35, 700, 1),
        tone(100, 55, 0.11, 0.08, 0.42), noise(0.11, 0.03, 0.3, 600, 1),
      ]
    case .by:
      [noise(0, 1, 0.5, 300, 0.7, to: 1500)]
        + (0..<6).flatMap { i in
          let at = 0.1 + Double(i) * 0.12
          return [tone(92, 50, at, 0.08, 0.42), tone(86, 48, at + 0.05, 0.08, 0.34)]
        }
    case .brake:
      [noise(0, 0.5, 0.32, 3600, 0.8, to: 900), tone(1900, 900, 0, 0.42, 0.035, .saw)]
    case .rise: [tone(150, 360, 0, 0.5, 0.12, .triangle)]
    case .glass: [tone(2100, 2100, 0, 0.16, 0.06), tone(3150, 3150, 0.02, 0.12, 0.035)]
    }
  }

  /// The whole sound, one channel, at half its loudness and never over the edge.
  func samples(rate: Double) -> [Float] {
    let pieces = self.pieces
    let length = (pieces.map(\.end).max() ?? 0) + 0.02
    var all = [Double](repeating: 0, count: Int(length * rate))
    var seed: UInt64 = 0x9E37_79B9_7F4A_7C15
    for piece in pieces {
      switch piece {
      case .noise(let at, let long, let loud, let from, let to, let q):
        let n = Int(long * rate)
        let start = Int(at * rate)
        var (x1, x2, y1, y2) = (0.0, 0.0, 0.0, 0.0)
        for i in 0..<n where start + i < all.count {
          seed ^= seed << 13
          seed ^= seed >> 7
          seed ^= seed << 17
          let x = Double(seed >> 11) / Double(UInt64(1) << 52) - 1
          let t = Double(i) / Double(n)
          let w = 2 * .pi * from * pow(to / from, t) / rate
          let alpha = sin(w) / (2 * q)
          let y = (alpha * x - alpha * x2 + 2 * cos(w) * y1 - (1 - alpha) * y2) / (1 + alpha)
          (x2, x1, y2, y1) = (x1, x, y1, y)
          all[start + i] += y * loud * pow(0.0004 / loud, t)
        }
      case .tone(let from, let to, let at, let long, let loud, let wave):
        let n = Int(long * rate)
        let start = Int(at * rate)
        let rises = 0.004 * rate
        var phase = 0.0
        for i in 0..<n where start + i < all.count {
          phase += from * pow(to / from, Double(i) / Double(n)) / rate
          let p = phase - phase.rounded(.down)
          let v =
            switch wave {
            case .sine: sin(2 * .pi * p)
            case .triangle: 1 - 4 * abs((p + 0.25).truncatingRemainder(dividingBy: 1) - 0.5)
            case .square: p < 0.5 ? 1.0 : -1.0
            case .saw: 2 * p - 1
            }
          let k = Double(i)
          let loudness =
            k < rises
            ? loud * k / rises : loud * pow(0.0004 / loud, (k - rises) / (Double(n) - rises))
          all[start + i] += v * loudness
        }
      }
    }
    return all.map { Float(tanh($0 * 0.5)) }
  }
}

/// The one engine, and a few voices, so that one sound does not cut off another.
private final class Shop {
  static let shared = Shop()
  private let engine = AVAudioEngine()
  private var voices: [AVAudioPlayerNode] = []
  private var buffers: [Sound: AVAudioPCMBuffer] = [:]
  private var next = 0, asked = false
  private var last = (sound: Sound?.none, at: 0.0)
  private let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1)

  func make() {
    guard !asked else { return }
    asked = true
    Task {
      let made = await Task.detached(priority: .utility) {
        Sound.allCases.map { ($0, $0.samples(rate: 48_000)) }
      }.value
      for (sound, samples) in made { buffers[sound] = buffer(samples) }
      start()
    }
  }

  private func buffer(_ samples: [Float]) -> AVAudioPCMBuffer? {
    guard let format,
      let b = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(samples.count)),
      let to = b.floatChannelData
    else { return nil }
    b.frameLength = AVAudioFrameCount(samples.count)
    for (i, v) in samples.enumerated() { to[0][i] = v }
    return b
  }

  private func start() {
    if voices.isEmpty {
      for _ in 0..<5 {
        let voice = AVAudioPlayerNode()
        engine.attach(voice)
        do { try engine.connectNode(voice, to: engine.mainMixerNode, format: format) } catch {
          continue
        }
        voices.append(voice)
      }
    }
    guard !engine.isRunning else { return }
    try? AVAudioSession.sharedInstance().setCategory(.ambient, options: .mixWithOthers)
    try? engine.start()
  }

  func play(_ sound: Sound) {
    let now = CACurrentMediaTime()
    // the same twice within 40 ms would only be louder
    guard last.sound != sound || now - last.at > 0.04 else { return }
    last = (sound, now)
    make()
    guard UIApplication.shared.applicationState == .active, let buffer = buffers[sound] else {
      return
    }
    // a call or another app may have stopped it
    start()
    guard engine.isRunning, !voices.isEmpty else { return }
    let voice = voices[next % voices.count]
    next += 1
    voice.stop()
    voice.scheduleBuffer(buffer)
    try? voice.playAudio()
  }
}

// MARK: - felt

nonisolated private struct Beat {
  /// In milliseconds: when, and how long. 0 is a tap.
  var at: Double
  var long = 0.0
  /// How hard it begins, and how it ends.
  var hard: Double
  var ends: Double? = nil
  var sharp: Double
}

nonisolated extension Haptic {
  fileprivate var beats: [Beat] {
    switch self {
    case .tick: [Beat(at: 0, hard: 0.35, sharp: 0.7)]
    case .tap: [Beat(at: 0, hard: 0.55, sharp: 0.5)]
    case .thud:
      [Beat(at: 0, hard: 1, sharp: 0.25), Beat(at: 0, long: 90, hard: 0.5, ends: 0, sharp: 0.1)]
    case .rise: [Beat(at: 0, long: 420, hard: 0.15, ends: 0.8, sharp: 0.3)]
    case .success: [Beat(at: 0, hard: 0.5, sharp: 0.5), Beat(at: 84, hard: 0.9, sharp: 0.6)]
    case .warning: [Beat(at: 0, hard: 0.7, sharp: 0.4), Beat(at: 82, hard: 0.7, sharp: 0.4)]
    case .error:
      [
        Beat(at: 0, hard: 0.8, sharp: 0.8), Beat(at: 78, hard: 0.8, sharp: 0.8),
        Beat(at: 156, hard: 1, sharp: 0.6),
      ]
    }
  }
}

private final class Hand {
  static let shared = Hand()
  private var engine: CHHapticEngine?
  private let can = CHHapticEngine.capabilitiesForHardware().supportsHaptics

  /// Awake before the first touch is felt.
  func ready() {
    guard can, engine == nil else { return }
    engine = try? made()
  }
  private func made() throws -> CHHapticEngine {
    let made = try CHHapticEngine()
    made.playsHapticsOnly = true
    made.isAutoShutdownEnabled = true
    return made
  }

  func play(_ haptic: Haptic) {
    guard can else { return plain(haptic) }
    do {
      if engine == nil { engine = try made() }
      try engine?.start()
      var curves: [CHHapticParameterCurve] = []
      let events = haptic.beats.map { beat in
        let how = [
          CHHapticEventParameter(
            parameterID: .hapticIntensity,
            value: Float(beat.ends == nil ? beat.hard : max(beat.hard, beat.ends ?? 0))),
          CHHapticEventParameter(parameterID: .hapticSharpness, value: Float(beat.sharp)),
        ]
        guard beat.long > 0 else {
          return CHHapticEvent(
            eventType: .hapticTransient, parameters: how, relativeTime: beat.at / 1000)
        }
        if let ends = beat.ends, haptic == .rise {
          let most = max(beat.hard, ends)
          curves.append(
            CHHapticParameterCurve(
              parameterID: .hapticIntensityControl,
              controlPoints: [
                .init(relativeTime: 0, value: Float(beat.hard / most)),
                .init(relativeTime: beat.long / 1000, value: Float(ends / most)),
              ], relativeTime: beat.at / 1000))
        }
        // one that falls to nothing does so by itself
        let fades =
          beat.ends == 0
          ? [
            CHHapticEventParameter(parameterID: .decayTime, value: Float(beat.long / 1000)),
            CHHapticEventParameter(parameterID: .sustained, value: 0),
          ] : []
        return CHHapticEvent(
          eventType: .hapticContinuous, parameters: how + fades, relativeTime: beat.at / 1000,
          duration: beat.long / 1000)
      }
      let pattern = try CHHapticPattern(events: events, parameterCurves: curves)
      try engine?.makePlayer(with: pattern).start(atTime: CHHapticTimeImmediate)
    } catch {
      // the engine was taken away: the next one makes another
      engine = nil
    }
  }

  /// Where there is no such engine.
  private func plain(_ haptic: Haptic) {
    switch haptic {
    case .tick: UISelectionFeedbackGenerator().selectionChanged()
    case .tap: UIImpactFeedbackGenerator(style: .light).impactOccurred()
    case .thud: UIImpactFeedbackGenerator(style: .heavy).impactOccurred()
    case .rise: break
    case .success: UINotificationFeedbackGenerator().notificationOccurred(.success)
    case .warning: UINotificationFeedbackGenerator().notificationOccurred(.warning)
    case .error: UINotificationFeedbackGenerator().notificationOccurred(.error)
    }
  }
}
