import Metal
import QuartzCore
import UIKit

/// The one clock of everything that moves here, and how a picture can be held still.
enum Motion {
  private static var began = CACurrentMediaTime()
  /// For a picture test: every picture stands at this moment.
  static var frozen: Double?
  static var now: Double { frozen ?? CACurrentMediaTime() - began }
  /// The same at a moment that is to come: that of a picture which is being drawn.
  static func at(_ time: CFTimeInterval) -> Double { frozen ?? time - began }
  /// Sets the clock, so that the opening ends with the first train where Home has it.
  static func set(_ now: Double) { began = CACurrentMediaTime() - now }
  /// What a picture shows that stands still.
  static let stands = 3.1
  /// Whether the phone asks for less: pictures then stand.
  static var spares: Bool { ProcessInfo.processInfo.isLowPowerModeEnabled }
}

/// The one place where the railway is drawn. Nil where there is no graphics chip: nothing is then drawn, and nothing
/// waits for it.
final class RailWorks {
  static let shared = RailWorks()

  struct Built {
    var scenery: Scenery
    var corners: any MTLBuffer
  }
  private struct Air {
    var whole = Mat(), sun = Mat()
    var eye = V4.zero, ahead = V4.zero, middle = V4.zero, across = V4.zero, up = V4.zero
    var sunWay = V4.zero, sunLight = V4.zero, above = V4.zero, below = V4.zero, mist = V4.zero
    var skyTop = V4.zero, sky = V4.zero
  }

  let device: any MTLDevice
  /// A chip of 2019 or older: fewer points at the edges, a smaller shadow, 60 a second. It looks the same.
  let old: Bool
  private let queue: any MTLCommandQueue
  private let things, sky, puffs, beams, shadow: any MTLRenderPipelineState
  private let solid, seen: any MTLDepthStencilState
  private let night, day: any MTLBuffer
  private let shadows: any MTLTexture
  private var built: [RailScene: Built] = [:]
  private var building: [RailScene: Task<Scenery, Never>] = [:]
  fileprivate let samples: Int

  private init?() {
    guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue(),
      let all = device.makeDefaultLibrary()
    else { return nil }
    let old = !device.supportsFamily(.apple7)
    let samples = old && device.supportsTextureSampleCount(2) ? 2 : 4
    func pipeline(_ v: String, _ f: String?, adds: Bool = false) -> (any MTLRenderPipelineState)? {
      let d = MTLRenderPipelineDescriptor()
      d.vertexFunction = all.makeFunction(name: v)
      guard d.vertexFunction != nil else { return nil }
      d.depthAttachmentPixelFormat = .depth32Float
      if let f {
        d.fragmentFunction = all.makeFunction(name: f)
        d.rasterSampleCount = samples
        d.colorAttachments[0].pixelFormat = .bgra8Unorm
        if adds {
          d.colorAttachments[0].isBlendingEnabled = true
          d.colorAttachments[0].sourceRGBBlendFactor = .one
          d.colorAttachments[0].destinationRGBBlendFactor = .one
          d.colorAttachments[0].sourceAlphaBlendFactor = .zero
          d.colorAttachments[0].destinationAlphaBlendFactor = .one
        }
      }
      return try? device.makeRenderPipelineState(descriptor: d)
    }
    func depth(writes: Bool) -> (any MTLDepthStencilState)? {
      let d = MTLDepthStencilDescriptor()
      d.depthCompareFunction = .lessEqual
      d.isDepthWriteEnabled = writes
      return device.makeDepthStencilState(descriptor: d)
    }
    func stuffs(_ light: RailLight) -> (any MTLBuffer)? {
      let all = light.stuffs.flatMap { [$0.colour, $0.light] }
      return device.makeBuffer(bytes: all, length: all.count * MemoryLayout<V4>.stride)
    }
    let side = old ? 512 : 1024
    let s = MTLTextureDescriptor.texture2DDescriptor(
      pixelFormat: .depth32Float, width: side, height: side, mipmapped: false)
    s.usage = [.renderTarget, .shaderRead]
    s.storageMode = .private
    guard let things = pipeline("railVertex", "railFragment"),
      let sky = pipeline("railSkyVertex", "railSky"),
      let puffs = pipeline("railPuffVertex", "railPuffFragment", adds: true),
      let beams = pipeline("railBeamVertex", "railBeamFragment", adds: true),
      let shadow = pipeline("railShadow", nil), let solid = depth(writes: true),
      let seen = depth(writes: false), let night = stuffs(.night), let day = stuffs(.day),
      let shadows = device.makeTexture(descriptor: s)
    else { return nil }
    (self.device, self.queue, self.old, self.samples) = (device, queue, old, samples)
    (self.things, self.sky, self.puffs, self.beams, self.shadow) = (
      things, sky, puffs, beams, shadow
    )
    (self.solid, self.seen, self.night, self.day, self.shadows) = (solid, seen, night, day, shadows)
  }

  /// Builds a scene away from the main thread, once.
  @discardableResult
  func ready(_ scene: RailScene) async -> Built? {
    if let had = built[scene] { return had }
    let task =
      building[scene]
      ?? Task.detached(priority: scene == .lines ? .userInitiated : .utility) { scene.build() }
    building[scene] = task
    let scenery = await task.value
    building[scene] = nil
    if let had = built[scene] { return had }
    let corners = scenery.solids.corners
    guard
      let buffer = device.makeBuffer(
        bytes: corners, length: corners.count * MemoryLayout<RailCorner>.stride)
    else { return nil }
    var kept = scenery
    // the chip has them now
    kept.solids = Solids()
    let new = Built(scenery: kept, corners: buffer)
    built[scene] = new
    return new
  }
  func has(_ scene: RailScene) -> Built? { built[scene] }
  /// All of them, one after the other, behind the opening.
  static func prepare() async {
    for scene in [RailScene.lines, .pull, .door, .yard, .lost, .broke, .ride] {
      await shared?.ready(scene)
    }
  }

  /// What one view draws into, and where its lists lie: three, so that the chip reads one while the next is written.
  final class Room {
    fileprivate let free = DispatchSemaphore(value: 3)
    fileprivate var airs: [any MTLBuffer] = []
    fileprivate var cells: [any MTLBuffer] = []
    fileprivate var puffs: [any MTLBuffer] = []
    fileprivate var turn = 0
    fileprivate var colour: (any MTLTexture)?
    fileprivate var depth: (any MTLTexture)?
    let shot = RailShot()
    let past = LinesPast()
    init() {}
  }

  /// Draws one moment. `target` gives what it is drawn into, as late as can be. False: nothing was drawn.
  @discardableResult
  func draw(
    _ picture: Railway, _ moment: RailMoment, fades: Bool, in room: Room,
    into target: () -> (texture: any MTLTexture, drawable: (any MTLDrawable)?)?,
    waits: Bool = false
  ) -> Bool {
    guard let built = built[RailScene(picture)] else { return false }
    // the chip has not caught up: this one is left out, and the main thread does not wait
    guard room.free.wait(timeout: .now()) == .success else { return false }
    var sent = false
    defer { if !sent { room.free.signal() } }
    if room.airs.isEmpty {
      for _ in 0..<3 {
        guard let a = device.makeBuffer(length: MemoryLayout<Air>.stride),
          let c = device.makeBuffer(
            length: RailShot.cellsMost * MemoryLayout<RailCell>.stride),
          let p = device.makeBuffer(length: RailShot.puffsMost * MemoryLayout<RailPuff>.stride)
        else { return false }
        room.airs.append(a)
        room.cells.append(c)
        room.puffs.append(p)
      }
    }
    let shot = room.shot
    picture.draw(moment, past: room.past, built.scenery, shot)
    guard let to = target() else { return false }
    let (width, height) = (to.texture.width, to.texture.height)
    if room.colour?.width != width || room.colour?.height != height {
      room.colour = texture(.bgra8Unorm, width, height)
      room.depth = texture(.depth32Float, width, height)
    }
    guard let colour = room.colour, let depth = room.depth,
      let commands = queue.makeCommandBuffer()
    else { return false }
    room.turn = (room.turn + 1) % 3
    let (air, cells, puffs) = (room.airs[room.turn], room.cells[room.turn], room.puffs[room.turn])
    var it = self.air(shot, height: height, fades: fades)
    air.contents().copyMemory(from: &it, byteCount: MemoryLayout<Air>.stride)
    if let from = shot.allCells.baseAddress, shot.cellCount > 0 {
      cells.contents().copyMemory(
        from: from, byteCount: shot.cellCount * MemoryLayout<RailCell>.stride)
    }
    if let from = shot.allPuffs.baseAddress, shot.puffCount > 0 {
      puffs.contents().copyMemory(
        from: from, byteCount: shot.puffCount * MemoryLayout<RailPuff>.stride)
    }

    let first = MTLRenderPassDescriptor()
    first.depthAttachment.texture = shadows
    first.depthAttachment.loadAction = .clear
    first.depthAttachment.clearDepth = 1
    first.depthAttachment.storeAction = .store
    guard let s = commands.makeRenderCommandEncoder(descriptor: first) else { return false }
    s.setRenderPipelineState(shadow)
    s.setDepthStencilState(solid)
    s.setDepthBias(1.5, slopeScale: 1.5, clamp: 0.01)
    s.setVertexBuffer(built.corners, offset: 0, index: 0)
    s.setVertexBuffer(air, offset: 0, index: 1)
    s.setVertexBuffer(cells, offset: 0, index: 2)
    for b in shot.sheets where b.casts { draw(b, s) }
    s.endEncoding()

    let second = MTLRenderPassDescriptor()
    second.colorAttachments[0].texture = colour
    second.colorAttachments[0].resolveTexture = to.texture
    second.colorAttachments[0].loadAction = .clear
    second.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
    second.colorAttachments[0].storeAction = .multisampleResolve
    second.depthAttachment.texture = depth
    second.depthAttachment.loadAction = .clear
    second.depthAttachment.clearDepth = 1
    second.depthAttachment.storeAction = .dontCare
    guard let e = commands.makeRenderCommandEncoder(descriptor: second) else { return false }
    e.setVertexBuffer(built.corners, offset: 0, index: 0)
    e.setVertexBuffer(air, offset: 0, index: 1)
    e.setVertexBuffer(cells, offset: 0, index: 2)
    e.setVertexBuffer(moment.dark ? night : day, offset: 0, index: 3)
    e.setFragmentBuffer(air, offset: 0, index: 1)
    e.setFragmentTexture(shadows, index: 0)
    e.setRenderPipelineState(things)
    e.setDepthStencilState(solid)
    for b in shot.sheets { draw(b, e) }
    e.setDepthStencilState(seen)
    e.setRenderPipelineState(sky)
    e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
    if !shot.beams.isEmpty {
      e.setRenderPipelineState(beams)
      let p = built.scenery.beam
      e.drawPrimitives(
        type: .triangle, vertexStart: p.start, vertexCount: p.count,
        instanceCount: shot.beams.count, baseInstance: shot.beams.lowerBound)
    }
    if shot.puffCount > 0 {
      e.setRenderPipelineState(self.puffs)
      e.setVertexBuffer(puffs, offset: 0, index: 2)
      e.drawPrimitives(
        type: .triangleStrip, vertexStart: 0, vertexCount: 4, instanceCount: shot.puffCount)
    }
    e.endEncoding()
    let free = room.free
    commands.addCompletedHandler { @Sendable _ in free.signal() }
    sent = true
    if let drawable = to.drawable { commands.present(drawable) }
    commands.commit()
    if waits { commands.waitUntilCompleted() }
    return true
  }

  private func draw(_ b: RailBatch, _ e: any MTLRenderCommandEncoder) {
    e.drawPrimitives(
      type: .triangle, vertexStart: Int(b.start), vertexCount: Int(b.count),
      instanceCount: Int(b.many), baseInstance: Int(b.first))
  }

  /// Kept on the chip alone: nobody reads them afterwards.
  private func texture(_ format: MTLPixelFormat, _ width: Int, _ height: Int) -> (any MTLTexture)? {
    let d = MTLTextureDescriptor.texture2DDescriptor(
      pixelFormat: format, width: width, height: height, mipmapped: false)
    d.usage = .renderTarget
    d.textureType = .type2DMultisample
    d.sampleCount = samples
    #if targetEnvironment(simulator)
      d.storageMode = .private
    #else
      d.storageMode = .memoryless
    #endif
    return device.makeTexture(descriptor: d)
  }

  private func air(_ shot: RailShot, height: Int, fades: Bool) -> Air {
    let light = shot.look
    let eye = shot.eye
    let lens = eye.lens
    func four(_ v: V3, _ w: Float = 0) -> V4 { V4(v.x, v.y, v.z, w) }
    let ahead = unit3(eye.to - eye.at)
    let side = unit3(cross3(ahead, V3(0, 1, 0)))
    let up = cross3(side, ahead)
    var a = Air()
    a.whole = eye.whole
    a.sun = shot.sunWhole
    a.eye = four(eye.at, shot.falls)
    a.ahead = four(ahead, shot.near)
    a.middle = four(ahead + up * (lens.z.y / lens.y.y), shot.far)
    a.across = four(side / lens.x.x, Float(height))
    a.up = four(up / lens.y.y, fades ? 1 : 0)
    a.sunWay = four(unit3(shot.sunAt - shot.sunTo))
    a.sunLight = four(light.sun)
    a.above = four(light.above)
    a.below = four(light.below)
    a.mist = four(light.mist)
    a.skyTop = four(light.skyTop, light.stars)
    a.sky = four(light.sky)
    return a
  }

  #if STEPS
    /// One moment as a picture, without a screen: for a test that looks at each.
    func picture(
      _ picture: Railway, _ moment: RailMoment, fades: Bool = false, scale: Double = 2
    ) async -> UIImage? {
      await ready(RailScene(picture))
      let d = MTLTextureDescriptor.texture2DDescriptor(
        pixelFormat: .bgra8Unorm, width: Int(moment.wide * scale), height: Int(moment.high * scale),
        mipmapped: false)
      d.usage = [.renderTarget, .shaderRead]
      d.storageMode = .shared
      guard let texture = device.makeTexture(descriptor: d),
        draw(
          picture, moment, fades: fades, in: Room(), into: { (texture, nil) }, waits: true)
      else { return nil }
      let row = texture.width * 4
      var bytes = [UInt8](repeating: 0, count: row * texture.height)
      texture.getBytes(
        &bytes, bytesPerRow: row,
        from: MTLRegionMake2D(0, 0, texture.width, texture.height), mipmapLevel: 0)
      let how =
        CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
      guard let space = CGColorSpace(name: CGColorSpace.sRGB),
        let to = CGContext(
          data: &bytes, width: texture.width, height: texture.height, bitsPerComponent: 8,
          bytesPerRow: row, space: space, bitmapInfo: how), let image = to.makeImage()
      else { return nil }
      return UIImage(cgImage: image, scale: scale, orientation: .up)
    }
  #endif
}
