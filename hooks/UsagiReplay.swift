// A short, click-through replay at the existing Usagi mascot's screen position.
// Build on macOS with swiftc -O UsagiReplay.swift -o usagi-replay.
import Accelerate
import AppKit
import AVFAudio
import ApplicationServices
import CoreMedia
import ImageIO
import ScreenCaptureKit
import QuartzCore

let started = CACurrentMediaTime()
func report(_ text: String) {
    if ProcessInfo.processInfo.environment["USAGI_REPLAY_DEBUG"] == "1" {
        let ms = Int((CACurrentMediaTime() - started) * 1000)
        FileHandle.standardError.write(Data("\(ms) \(text)\n".utf8))
    }
}

// Only the panel owner plays sound. Pending submissions store a clip ID
// and gain in the process-local queue, never file paths or message text.
struct QueuedCue {
    // Only questions send these attention clips to the helper. Permission
    // requests use the standalone audio player and never enter this queue.
    static let questions = ["huh.mp3", "wuyayiha.mp3", "wula-high.mp3", "ura.mp3", "red-yaha.wav"]
    static let names = ["birthday-spell-v2.wav", "puriyaha.mp3"] + questions
    var clip: UInt32 = 0
    var gain: Float = 0
}

final class ReplayVoice {
    private var file: URL
    private var volume: String
    private var player: AVAudioPlayer?
    private var fallback: Process?
    private(set) var starts = 0
    private(set) var failed = false
    private(set) var milliseconds = 2460

    init?(_ args: [String]) {
        guard args.count == 4, let gain = Double(args[3]), gain.isFinite, (0...1).contains(gain) else { return nil }
        file = URL(fileURLWithPath: args[2])
        volume = args[3]
    }

    var isQuestion: Bool { QueuedCue.questions.contains(file.lastPathComponent) }
    var row: Int { isQuestion ? 6 : 7 }
    var loops: Int { isQuestion ? 6 : 3 }

    var queuedCue: QueuedCue {
        guard let index = QueuedCue.names.firstIndex(of: file.lastPathComponent) else { return QueuedCue() }
        return QueuedCue(clip: UInt32(index + 1), gain: Float(volume) ?? 0)
    }

    func select(_ cue: QueuedCue) {
        guard cue.clip > 0, cue.clip <= QueuedCue.names.count, (0...1).contains(cue.gain) else { return }
        let next = QueuedCue.names[Int(cue.clip) - 1]
        if next == file.lastPathComponent && cue.gain == Float(volume) { return }
        let url = file.deletingLastPathComponent().appendingPathComponent(next)
        guard FileManager.default.isReadableFile(atPath: url.path) else { return }
        file = url
        volume = String(cue.gain)
        player = nil
        fallback = nil
        prepare()
    }

    func prepare() {
        // The short question voice does not determine the pose duration.
        milliseconds = isQuestion ? 6000 : (file.lastPathComponent == "puriyaha.mp3" ? 1640 : 2460)
        guard let audio = try? AVAudioPlayer(contentsOf: file) else { return }
        audio.volume = Float(volume) ?? 0.45
        milliseconds = max(milliseconds, Int((audio.duration * 1000).rounded()))
        if audio.prepareToPlay() { player = audio }
        report("voice length \(milliseconds)")
    }

    // If there is no pet window, play independently so the helper can exit.
    func voiceOnly() {
        let child = Process()
        child.executableURL = URL(fileURLWithPath: "/usr/bin/afplay")
        child.arguments = ["-v", volume, file.path]
        child.standardInput = FileHandle.nullDevice
        child.standardOutput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        do {
            try child.run()
            starts += 1
            fallback = child
            report("audio only")
        } catch {
            failed = true
            report("audio launch failed")
        }
    }

    func start() {
        guard let player else { voiceOnly(); return }
        if player.currentTime != 0 { player.currentTime = 0 }
        guard player.play() else { voiceOnly(); return }
        starts += 1
        report("voice started \(starts)")
    }

    // The queue is checked first. Repeat only the short red Usagi clip,
    // never the attention rotation, an interrupted prompt or the fairy.
    func repeatIfDue(afterLoops loopsPlayed: Int) {
        guard file.lastPathComponent == "red-yaha.wav", loopsPlayed == loops / 2,
              !running, !failed else { return }
        start()
    }

    var positionMs: Int? {
        // A second utterance resets the player clock, not the 6 s animation.
        if isQuestion { return nil }
        guard let player, player.isPlaying else { return nil }
        return Int((player.currentTime * 1000).rounded())
    }

    var running: Bool {
        if player?.isPlaying == true { return true }
        guard let fallback else { return false }
        if fallback.isRunning { return true }
        if fallback.terminationStatus != 0 { failed = true }
        return false
    }
}

let voice = ReplayVoice(CommandLine.arguments)

func quitBeforePlayback(_ status: Int32) -> Never {
    // Keep the normal voice-only path if the pet is hidden or unavailable.
    if voice?.starts == 0 && voice?.failed == false { voice?.voiceOnly() }
    exit(voice?.failed == true ? 13 : status)
}

func attribute(_ node: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    AXUIElementCopyAttributeValue(node, key as CFString, &value)
    return value
}

func bounds(_ node: AXUIElement) -> CGRect? {
    var origin = CGPoint.zero, size = CGSize.zero
    guard let p = attribute(node, kAXPositionAttribute), CFGetTypeID(p) == AXValueGetTypeID(),
          let s = attribute(node, kAXSizeAttribute), CFGetTypeID(s) == AXValueGetTypeID(),
          AXValueGetValue(p as! AXValue, .cgPoint, &origin),
          AXValueGetValue(s as! AXValue, .cgSize, &size) else { return nil }
    return CGRect(origin: origin, size: size)
}

struct Pet {
    let node: AXUIElement
    let rect: CGRect
    let window: CGWindowID
    let owner: pid_t
    let level: Int

    static func locateWhenReady() -> Pet? {
        // The accessibility tree can briefly disappear while the overlay is rebuilt.
        // Never reuse an old screen position if all three queries fail.
        for delay in [0, 80, 160] {
            if delay > 0 { usleep(useconds_t(delay * 1000)) }
            if let pet = locate() { return pet }
        }
        return nil
    }

    static func locate() -> Pet? {
        guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.openai.codex").first,
              let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], 0)
                as? [[String: Any]] else { return nil }
        let pid = app.processIdentifier
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.15)
        let windows = attribute(root, kAXWindowsAttribute) as? [AXUIElement] ?? []
        // Restrict the AX lookup to floating windows owned by the running app.
        for entry in list where entry[kCGWindowOwnerPID as String] as? pid_t == pid {
            guard let level = entry[kCGWindowLayer as String] as? Int, level == NSWindow.Level.floating.rawValue,
                  let id = entry[kCGWindowNumber as String] as? CGWindowID,
                  let dict = entry[kCGWindowBounds as String] as? [String: Any],
                  let frame = CGRect(dictionaryRepresentation: dict as CFDictionary),
                  let window = windows.first(where: { bounds($0)?.integral == frame.integral }) else { continue }
            var stack = [window]
            for _ in 0..<120 {
                guard let child = stack.popLast() else { break }
                if attribute(child, kAXRoleAttribute) as? String == kAXImageRole,
                   let title = attribute(child, kAXTitleAttribute) as? String,
                   ["Usagi 펫", "Usagi pet"].contains(title),
                   let rect = bounds(child), frame.contains(rect),
                   (32...384).contains(rect.width), abs(rect.width / rect.height - 192.0 / 208.0) < 0.025 {
                    return Pet(node: child, rect: rect, window: id, owner: pid, level: level)
                }
                stack += attribute(child, kAXChildrenAttribute) as? [AXUIElement] ?? []
            }
        }
        return nil
    }
}

func spriteRow(_ file: String, row: Int) -> [CGImage] {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: file) as CFURL, nil),
          let atlas = CGImageSourceCreateImageAtIndex(src, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary),
          atlas.width == 1536, atlas.height >= 9 * 208 else { return [] }
    return (0..<6).compactMap { atlas.cropping(to: CGRect(x: $0*192, y: row*208, width: 192, height: 208)) }
}

// Overlapping submissions share one panel and a FIFO of fixed-size records.
// The kernel releases the owner's exclusive lock even after a crash.
final class ReplayQueue {
    private let mutex: Int32
    private let entries: Int32
    private var readOffset: off_t = 0
    private let recordSize = MemoryLayout<QueuedCue>.size
    private let file: String
    private var owner = false

    static func currentPath() -> String? {
        var st = stat()
        guard stat(CommandLine.arguments[0], &st) == 0 else { return nil }
        return FileManager.default.temporaryDirectory
            .appendingPathComponent("usagi-\(st.st_dev)-\(st.st_ino).queue").path
    }

    init() {
        mutex = open(CommandLine.arguments[0], O_RDONLY | O_CLOEXEC)
        var executable = stat()
        guard mutex >= 0, fstat(mutex, &executable) == 0 else { quitBeforePlayback(6) }
        file = FileManager.default.temporaryDirectory
            .appendingPathComponent("usagi-\(executable.st_dev)-\(executable.st_ino).queue").path
        guard flock(mutex, LOCK_EX) == 0 else { quitBeforePlayback(6) }
        defer { flock(mutex, LOCK_UN) }
        entries = open(file, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0o600)
        var state = stat()
        guard entries >= 0, fstat(entries, &state) == 0, state.st_uid == geteuid(),
              state.st_nlink == 1, state.st_mode & S_IFMT == S_IFREG else { quitBeforePlayback(6) }
        if flock(entries, LOCK_EX | LOCK_NB) == 0 {
            // A fresh owner discards requests left behind after a crash.
            guard ftruncate(entries, 0) == 0 else { quitBeforePlayback(6) }
            owner = true
        } else {
            guard errno == EWOULDBLOCK else { quitBeforePlayback(6) }
            var cue = voice?.queuedCue ?? QueuedCue()
            guard pwrite(entries, &cue, recordSize, state.st_size) == recordSize else {
                _ = ftruncate(entries, state.st_size)
                quitBeforePlayback(6)
            }
            report("queued")
            exit(8)
        }
    }

    enum Handoff { case play, wait, complete }

    // Read and release under the same lock so even a cue arriving on the
    // final check either belongs to this owner or starts a new one.
    func handoff(elapsed: TimeInterval) -> Handoff {
        let waiting = elapsed < 0.46
        if takeNext(keepIfEmpty: waiting) { return .play }
        return waiting ? .wait : .complete
    }

    func takeNext(orStop stop: Bool = false, keepIfEmpty: Bool = false) -> Bool {
        guard owner, flock(mutex, LOCK_EX) == 0 else { return false }
        var cue = QueuedCue()
        if !stop, pread(entries, &cue, recordSize, readOffset) == recordSize {
            readOffset += off_t(recordSize)
            alarm(7)
            flock(mutex, LOCK_UN)
            voice?.select(cue)
            return true
        }
        if keepIfEmpty && !stop {
            flock(mutex, LOCK_UN)
            return false
        }
        owner = false
        unlink(file)
        flock(entries, LOCK_UN)
        flock(mutex, LOCK_UN)
        return false
    }
}

// Compare only opaque points in the six existing drawings. Retain neither
// desktop pixels nor snapshots. The second stream is cropped to the same pet.
struct SpriteMatcher {
    private struct Point {
        let x, y, b, g, r: Int
    }
    private let references: [[Point]]

    private let dense: Bool
    private let waiting: Bool
    init(_ images: [CGImage], dense: Bool = false, waiting: Bool = false) {
        self.waiting = waiting
        self.dense = dense
        references = images.map { image -> [Point] in
            guard let canvas = CGContext(data: nil, width: 96, height: 104,
                    bitsPerComponent: 8, bytesPerRow: 96 * 4,
                    space: CGColorSpace(name: CGColorSpace.sRGB)!,
                    bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue),
                  let bytes = canvas.data?.assumingMemoryBound(to: UInt8.self) else { return [] }
            canvas.interpolationQuality = .high
            canvas.draw(image, in: CGRect(x: 0, y: 0, width: 96, height: 104))
            var points = [Point]()
            for y in stride(from: 0, to: 104, by: dense || waiting ? 1 : 2) {
                for x in stride(from: 0, to: 96, by: dense || waiting ? 1 : 2) {
                    let i = 4 * (y * 96 + x)
                    if bytes[i+3] > 250 {
                        points.append(Point(x: x, y: y, b: Int(bytes[i]), g: Int(bytes[i+1]), r: Int(bytes[i+2])))
                    }
                }
            }
            return points
        }
    }

    func frame(_ pixel: CVPixelBuffer, acceptAnyIdle: Bool = false) -> Int? {
        guard CVPixelBufferGetPixelFormatType(pixel) == kCVPixelFormatType_32BGRA,
              CVPixelBufferLockBaseAddress(pixel, .readOnly) == kCVReturnSuccess else { return nil }
        defer { CVPixelBufferUnlockBaseAddress(pixel, .readOnly) }
        guard let bytes = CVPixelBufferGetBaseAddress(pixel)?.assumingMemoryBound(to: UInt8.self) else { return nil }
        let w = CVPixelBufferGetWidth(pixel), h = CVPixelBufferGetHeight(pixel)
        let stride = CVPixelBufferGetBytesPerRow(pixel)
        if dense && (w != 192 || h != 208) { return nil }
        // Waiting poses differ by only a few pixels. Compare at the same
        // resolution as the reference instead of rounding each sample down.
        if waiting {
            var input = vImage_Buffer(data: UnsafeMutableRawPointer(bytes), height: vImagePixelCount(h),
                                      width: vImagePixelCount(w), rowBytes: stride)
            var scaled = [UInt8](repeating: 0, count: 96 * 104 * 4)
            let ok = scaled.withUnsafeMutableBytes { dst in
                var output = vImage_Buffer(data: dst.baseAddress, height: 104, width: 96, rowBytes: 96 * 4)
                return vImageScale_ARGB8888(&input, &output, nil, vImage_Flags(kvImageHighQualityResampling))
            }
            guard ok == kvImageNoError else { return nil }
            return scaled.withUnsafeBufferPointer {
                compare($0.baseAddress!, 96, 104, 96 * 4, acceptAnyIdle)
            }
        }
        return compare(UnsafePointer(bytes), w, h, stride, acceptAnyIdle)
    }

    private func compare(_ bytes: UnsafePointer<UInt8>, _ w: Int, _ h: Int, _ stride: Int, _ acceptAnyIdle: Bool) -> Int? {
        var best = 256.0, next = 256.0, column = 0
        for (n, ref) in references.enumerated() where !ref.isEmpty {
            var error = 0
            for p in ref {
                if dense {
                    let i = p.y * 2 * stride + p.x * 8
                    func channel(_ j: Int) -> Int {
                        let a = Int(bytes[j]) + Int(bytes[j+4])
                        let b = Int(bytes[j+stride]) + Int(bytes[j+stride+4])
                        return (a+b)/4
                    }
                    error += abs(channel(i) - p.b) + abs(channel(i+1) - p.g) + abs(channel(i+2) - p.r)
                    continue
                }
                let i = ((2*p.y + 1) * h / 208) * stride + ((2*p.x + 1) * w / 192) * 4
                error += abs(Int(bytes[i]) - p.b) + abs(Int(bytes[i+1]) - p.g) + abs(Int(bytes[i+2]) - p.r)
            }
            let mae = Double(error) / Double(ref.count * 3)
            if mae < best { next = best; best = mae; column = n }
            else if mae < next { next = mae }
        }
        // The arm and ear positions of neighboring idle frames differ only slightly.
        if acceptAnyIdle { return best < 17 ? column : nil }
        if waiting { return best < 17 && next - best > 0.25 ? column : nil }
        if dense { return best < 17 && next - best > 0.1 ? column : nil }
        return best < 25 && next - best > 3.5 ? column : nil
    }
}

func petPanel(_ pet: Pet, _ background: CALayer, _ sprite: CALayer) -> NSPanel {
    let screenRect = CGRect(x: pet.rect.minX, y: CGDisplayBounds(CGMainDisplayID()).height - pet.rect.maxY,
                            width: pet.rect.width, height: pet.rect.height)
    let panel = NSPanel(contentRect: screenRect, styleMask: [.borderless, .nonactivatingPanel],
                    backing: .buffered, defer: false)
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.isReleasedWhenClosed = false
    panel.hasShadow = false
    panel.hidesOnDeactivate = false
    panel.ignoresMouseEvents = true
    panel.animationBehavior = .none
    panel.collectionBehavior = [.transient, .fullScreenAuxiliary, .ignoresCycle, .stationary]
    panel.level = NSWindow.Level(rawValue: pet.level + 1)
    let view = NSView(frame: CGRect(origin: .zero, size: pet.rect.size))
    view.wantsLayer = true
    panel.contentView = view
    for layer in [background, sprite] {
        layer.frame = view.bounds
        layer.contentsScale = panel.backingScaleFactor
        view.layer?.addSublayer(layer)
    }
    return panel
}

// The desktop holds the identical first and last idle drawing for 3.60 s.
// The other idle poses last at most 840 ms. Never count an unknown sample,
// active tracking or another animation as a stalled idle. The two final
// rows contain the 16 static pointer poses. A stale look can outlive hover.
struct StillPose {
    static let looks = 56..<72
    static func firstIdleFrame(after pose: Int) -> Int {
        // Static looks can be held indefinitely. Avoid the long rest on entry.
        if looks.contains(pose) { return 1 }
        return pose < 5 ? (pose + 1) % 5 : 0
    }
    private(set) var pose: Int?
    private var since = 0.0
    private var last = 0.0

    mutating func sample(_ value: Int?, at time: Double) -> Bool {
        defer { last = time }
        if value != pose || time - last > 1.25 {
            pose = value
            since = time
        }
        guard let pose, (0..<11).contains(pose) || Self.looks.contains(pose) else { return false }
        return time - since >= (pose == 0 ? 4.6 : 1.8)
    }
}

func stillImages(_ file: String) -> [CGImage] {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: file) as CFURL, nil),
          let atlas = CGImageSourceCreateImageAtIndex(src, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary),
          atlas.width == 1536, atlas.height >= 9 * 208 else { return [] }
    // Idle 0...4 (slots 0 and 5 are identical), fairy 5...10, other
    // animations 11...55, then both eight-direction look rows 56...71.
    var result = [CGImage]()
    for (row, count) in [(0,5),(7,6),(1,8),(2,8),(3,4),(4,5),(5,8),(6,6),(8,6),(9,8),(10,8)]
        where row < atlas.height/208 {
        for column in 0..<count {
            guard let image = atlas.cropping(to: CGRect(x: column*192, y: row*208, width: 192, height: 208)) else { return [] }
            result.append(image)
        }
    }
    return result
}

// This process has no audio and never joins the replay queue. It reads
// only the app's Usagi image. No user input or application activation is sent.
@available(macOS 14.0, *)
@MainActor final class IdleRecovery: NSObject, SCStreamOutput, SCStreamDelegate {
    private var pet: Pet
    let images: [CGImage]
    let matcher: SpriteMatcher
    let queuePath: String
    private var detector = StillPose()
    private var observer: SCStream?
    private var backdrop: SCStream?
    private var panel: NSPanel?
    private let background = CALayer()
    private let sprite = CALayer()
    private var surface: CVPixelBuffer?
    private var pending = false
    private var lastFrame = 0.0
    private var showing = false
    private var generation = 0
    private var lastCheck = 0.0
    private var suspended = false
    private var missingChecks = 0

    // The app can replace its AX image node while the visible window remains.
    // Never show a panel at unverified coordinates while reconnecting.
    private func validatePosition() -> Bool {
        if bounds(pet.node) == pet.rect,
           let title = attribute(pet.node, kAXTitleAttribute) as? String,
           ["Usagi 펫", "Usagi pet"].contains(title) { return true }
        if let fresh = Pet.locate(), fresh.owner == pet.owner, fresh.window == pet.window,
           fresh.rect == pet.rect { pet = fresh; return true }
        return false
    }

    init(_ pet: Pet, _ images: [CGImage], _ queuePath: String) {
        self.pet = pet
        self.images = images
        self.matcher = SpriteMatcher(images, dense: true)
        self.queuePath = queuePath
    }

    private var shouldYield: Bool {
        guard let pointer = CGEvent(source: nil)?.location else { return true }
        return pet.rect.insetBy(dx: -60, dy: -60).contains(pointer)
            || FileManager.default.fileExists(atPath: queuePath)
    }

    private func clear() {
        detector = StillPose()
        guard pending || panel != nil else { return }
        generation += 1
        pending = false
        panel?.orderOut(nil)
        panel = nil
        sprite.removeAllAnimations()
        sprite.removeFromSuperlayer()
        background.removeFromSuperlayer()
        background.contents = nil
        surface = nil
        backdrop?.stopCapture { _ in }
        backdrop = nil
        if showing { report("native resumed or yielded") }
        showing = false
    }

    private func read(_ pixel: CVPixelBuffer) {
        let now = CACurrentMediaTime()
        lastFrame = now
        guard !suspended, !shouldYield else { clear(); return }
        let current = matcher.frame(pixel)
        if detector.pose != current {
            report("native pose \(current ?? -1)")
            clear()
        }
        guard detector.sample(current, at: now) else {
            if pending || panel != nil { clear() }
            return
        }
        if !pending, panel == nil, let pose = current {
            pending = true
            let token = generation
            Task { @MainActor in
                do { try await self.cover(pose, token) }
                catch { if token == self.generation { self.clear() } }
            }
        }
    }

    private func cover(_ pose: Int, _ token: Int) async throws {
        guard let current = Pet.locate(), current.rect == pet.rect, current.window == pet.window,
              current.owner == pet.owner, !shouldYield else { clear(); return }
        guard token == generation else { return }
        let overlay = petPanel(pet, background, sprite)
        sprite.isHidden = true
        self.panel = overlay
        overlay.orderFrontRegardless()
        guard overlay.frame.origin == CGPoint(x: pet.rect.minX, y: CGDisplayBounds(CGMainDisplayID()).height - pet.rect.maxY)
            else { clear(); return }
        let share = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        guard token == generation else { return }
        guard let display = share.displays.first(where: { $0.frame.contains(pet.rect) && CGDisplayIsAsleep($0.displayID) == 0 }),
              let own = share.windows.first(where: { $0.windowID == overlay.windowNumber }),
              let native = share.windows.first(where: { $0.windowID == pet.window && $0.isOnScreen && $0.owningApplication?.processID == pet.owner }),
              bounds(pet.node) == pet.rect, !shouldYield else { clear(); return }
        let config = SCStreamConfiguration()
        config.sourceRect = pet.rect.offsetBy(dx: -display.frame.minX, dy: -display.frame.minY)
        config.width = Int(pet.rect.width * overlay.backingScaleFactor)
        config.height = Int(pet.rect.height * overlay.backingScaleFactor)
        config.showsCursor = false
        config.capturesAudio = false
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.queueDepth = 3
        config.pixelFormat = kCVPixelFormatType_32BGRA
        let filter = SCContentFilter(display: display, excludingWindows: [own, native])
        let capture = SCStream(filter: filter, configuration: config, delegate: self)
        backdrop = capture
        try capture.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
        // Resume at the next existing pose. No extra spell, gesture or sound.
        let start = StillPose.firstIdleFrame(after: pose)
        let slots = (0..<5).map { (start + $0) % 5 }
        let lengths = [3600, 660, 660, 840, 840]
        let animation = CAKeyframeAnimation(keyPath: "contents")
        animation.calculationMode = .discrete
        animation.values = slots.map { images[$0] }
        var ms = 0
        let times = slots.map { i in
            defer { ms += lengths[i] }
            return NSNumber(value: Double(ms) / 6600)
        }
        animation.keyTimes = times + [1]
        animation.duration = 6.6
        animation.repeatCount = .infinity
        sprite.contents = images[start]
        sprite.add(animation, forKey: "idle")
        try await capture.startCapture()
        if generation != token { try? await capture.stopCapture(); return }
        try await Task.sleep(nanoseconds: 1_000_000_000)
        if generation == token && !showing { clear() }
    }

    // Both streams deliver to the main queue.
    nonisolated func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, buffer.isValid,
              let info = CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
              let status = info.first?[.status] as? Int, status == SCFrameStatus.complete.rawValue,
              let pixel = buffer.imageBuffer else { return }
        MainActor.assumeIsolated {
            if stream === observer { read(pixel); return }
            guard stream === backdrop, let value = CVPixelBufferGetIOSurface(pixel)?.takeUnretainedValue() else { return }
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            surface = pixel
            background.contents = value
            if !showing {
                report("idle recovery visible")
                showing = true
                pending = false
                sprite.isHidden = false
            }
            CATransaction.commit()
        }
    }

    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) {
        Task { @MainActor in
            if stream === self.observer { self.clear(); exit(0) }
            if stream === self.backdrop { report("backdrop stopped"); self.clear() }
        }
    }

    func run() async throws {
        // Another prompt can arrive or the pet can move during initialization.
        guard !FileManager.default.fileExists(atPath: queuePath),
              ReplayQueue.currentPath() == queuePath, validatePosition() else { return }
        let share = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        guard let display = share.displays.first(where: { $0.frame.contains(pet.rect) }),
              let native = share.windows.first(where: { $0.windowID == pet.window && $0.isOnScreen && $0.owningApplication?.processID == pet.owner }) else { return }
        let filter = SCContentFilter(display: display, including: [native])
        let config = SCStreamConfiguration()
        config.sourceRect = pet.rect.offsetBy(dx: -display.frame.minX, dy: -display.frame.minY)
        config.width = 192
        config.height = 208
        config.showsCursor = false
        config.capturesAudio = false
        config.minimumFrameInterval = CMTime(value: 1, timescale: 4)
        config.pixelFormat = kCVPixelFormatType_32BGRA
        config.queueDepth = 3
        let watch = SCStream(filter: filter, configuration: config, delegate: self)
        observer = watch
        try watch.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
        try await watch.startCapture()
        report("watch started")
        while true {
            // Stop even if a capture request or a window query hangs.
            alarm(8)
            let now = CACurrentMediaTime()
            if now - lastCheck > (panel == nil ? 0.45 : 0.18) {
                lastCheck = now
                guard !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion,
                      CGDisplayIsAsleep(display.displayID) == 0,
                      (CGSessionCopyCurrentDictionary() as? [String: Any])?["CGSSessionScreenIsLocked"] as? Bool != true,
                      let info = CGWindowListCopyWindowInfo(.optionIncludingWindow,pet.window) as? [[String: Any]],
                      info.first?[kCGWindowIsOnscreen as String] as? Bool == true,
                      ReplayQueue.currentPath() == queuePath,
                      FileManager.default.fileExists(atPath: CommandLine.arguments[1]) else { break }
                if !validatePosition() {
                    clear()
                    suspended = true
                    missingChecks += 1
                    if missingChecks >= 3 { break }
                    lastCheck = 0
                    try await Task.sleep(nanoseconds: 150_000_000)
                    continue
                }
                missingChecks = 0
            }
            // The next spell takes precedence and starts a fresh watch at handoff.
            if FileManager.default.fileExists(atPath: queuePath) { break }
            suspended = shouldYield
            if suspended { clear() }
            else if now - lastFrame > 0.7 {
                // Static windows may stop producing complete buffers. Confirm
                // again from the same isolated surface, never from the overlay.
                if let sample = try? await SCScreenshotManager.captureSampleBuffer(contentFilter: filter, configuration: config),
                   let pixel = sample.imageBuffer {
                    if now >= lastFrame { read(pixel) }
                } else {
                    // A transient failure must not permanently disable recovery.
                    clear()
                    lastFrame = CACurrentMediaTime()
                }
            }
            try await Task.sleep(nanoseconds: panel == nil ? 200_000_000 : 60_000_000)
        }
        clear()
        alarm(1)
        try? await watch.stopCapture()
        report("watch stopped")
    }
}

@available(macOS 14.0, *)
final class Replay: NSObject, SCStreamOutput, SCStreamDelegate {
    private var pet: Pet
    let queue: ReplayQueue
    var images: [CGImage] = []
    let panel: NSPanel
    let background = CALayer()
    private var sprite = CALayer()
    var stream: SCStream?
    var playing = false
    var finished = false
    private var lastBackground: CVPixelBuffer?
    var monitor: Timer?
    private let clock = DispatchSource.makeTimerSource(flags: .strict, queue: .main)
    private var index = 0
    private var startedAt = DispatchTime.now()
    private var audioTailChecks = 0

    private var activeRow: Int?
    private func loadPose() -> Bool {
        let row = voice?.row ?? 7
        if row == activeRow { return true }
        let frames = spriteRow(CommandLine.arguments[1], row: row)
        guard frames.count == 6 else { return false }
        images = frames
        matcher = SpriteMatcher(frames, waiting: row == 6)
        activeRow = row
        report("sprite row \(row)")
        return true
    }

    private func startCue() {
        voice?.start()
        startedAt = .now()
        audioTailChecks = 0
        // Leave room for frame retries and the final return-to-pet check.
        alarm(UInt32((voice?.milliseconds ?? 2460) / 1000 + 5))
    }
    private static let frameLengths = [120, 120, 120, 120, 120, 220]
    private var repeatCount: Int { voice?.loops ?? 3 }

    private var observer: SCStream?
    private var matcher: SpriteMatcher?
    private var confirmed = false
    private var confirmedCount = 0
    private var retries = 0
    private var retriedFrame = false
    private var unconfirmed = false
    private var handingBack = false
    private var handbackTime = 0.0
    private var nativeStart: Double?
    private var nativeLast: Double?
    private var nativeColumn: Int?
    private var nativeChanged = false
    private var idleMatcher: SpriteMatcher?
    private var idleVisible = false

    private func petStillPresent() -> Bool {
        if let rect = bounds(pet.node) { return rect == pet.rect }
        // A transient AX element replacement is safe only in the same window at the same position.
        guard let current = Pet.locate(), current.window == pet.window,
              current.owner == pet.owner, current.rect == pet.rect else { return false }
        pet = current
        return true
    }

    private func observe(_ pixel: CVPixelBuffer) {
        guard playing, !finished else { return }
        let now = CACurrentMediaTime()
        if handingBack {
            guard now - handbackTime > 0.075 else { return }
            let column = matcher?.frame(pixel)
            if column == nil, idleMatcher?.frame(pixel, acceptAnyIdle: true) != nil { idleVisible = true }
            if nativeStart == nil { nativeStart = now; nativeColumn = column }
            nativeLast = now
            if let column, let first = nativeColumn, column != first { nativeChanged = true }
        } else if !confirmed, matcher?.frame(pixel) == index % images.count {
            confirmed = true
            confirmedCount += 1
            report("visible \(index + 1)")
        }
    }

    private func showFrame(repaint: Bool = false) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        if repaint {
            // Replace the presentation layer instead of assigning an identical
            // image to a layer that may already be stuck in the compositor.
            let fresh = CALayer()
            fresh.frame = sprite.frame
            fresh.contentsScale = sprite.contentsScale
            sprite.superlayer?.replaceSublayer(sprite, with: fresh)
            sprite = fresh
        }
        sprite.contents = images[index % images.count]
        CATransaction.commit()
        CATransaction.flush()
        if repaint {
            panel.orderFrontRegardless()
            panel.displayIfNeeded()
        }
    }

    private func handBack() {
        // Check the visible pet area after the panel is gone. It may still show
        // a birthday pose if the desktop app has paused its own animation.
        handingBack = true
        handbackTime = CACurrentMediaTime()
        panel.orderOut(nil)
        report("panel closed")
        // Keep ownership until the existing native-frame check is done.
        // A question can arrive just as the fairy disappears. Starting a
        // second pair of streams while the first pair closes can fail.
        checkHandBack()
    }

    private func checkHandBack() {
        guard !finished, handingBack else { return }
        switch queue.handoff(elapsed: CACurrentMediaTime() - handbackTime) {
        case .play:
            guard stream != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion,
                  (CGSessionCopyCurrentDictionary() as? [String: Any])?["CGSSessionScreenIsLocked"] as? Bool != true,
                  petStillPresent() else { voice?.voiceOnly(); finish(5); return }
            report("resumed during handback")
            handingBack = false
            nativeStart = nil
            nativeLast = nil
            nativeColumn = nil
            nativeChanged = false
            idleVisible = false
            playNext(reopen: true)
            return
        case .wait:
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(40)) { [self] in
                checkHandBack()
            }
            return
        case .complete:
            break
        }
        // The watcher exits with the pet. No login item or system service.
        var watchFailed = false
        if voice != nil {
            let child = Process()
            child.executableURL = URL(fileURLWithPath: CommandLine.arguments[0])
            child.arguments = [CommandLine.arguments[1], "--watch"]
            child.standardInput = FileHandle.nullDevice
            child.standardOutput = FileHandle.nullDevice
            child.standardError = FileHandle.nullDevice
            do { try child.run() }
            catch { watchFailed = true; report("watch launch failed") }
        }

        report("confirmed \(confirmedCount), retries \(retries), native column \(nativeColumn ?? -1), changed \(nativeChanged)")
        if unconfirmed || observer == nil { finish(9) }
        else if watchFailed || nativeStart == nil { finish(11) }
        else if idleVisible { finish(0) }
        else if nativeColumn == nil { finish(11) }
        else if nativeColumn != nil && !nativeChanged {
            finish((nativeLast ?? 0) - (nativeStart ?? 0) >= 0.30 ? 10 : 11)
        }
        else { finish(0) }
    }

    private func playNext(reopen: Bool) {
        guard loadPose() else { voice?.voiceOnly(); finish(7); return }
        report("next message")
        index = 0
        retries = 0
        startCue()
        showFrame(repaint: reopen)
        report("frame 1")
        scheduleNext()
    }

    private func scheduleNext() {
        let durations = Self.frameLengths
        let cycle = durations.reduce(0, +)
        let end = (index / durations.count) * cycle + durations.prefix(index % durations.count + 1).reduce(0, +)
        let total = cycle * repeatCount
        // Scale the entire timeline, preserving the loop count and the
        // relative hold of each pose. Use one absolute deadline per frame.
        let ms = Int((Double(end) * Double(voice?.milliseconds ?? total) / Double(total)).rounded())
        // A slow accessibility lookup or a delayed display update must not
        // make the timer fire several overdue frames in immediate succession.
        // Use the audio device clock when available. A delayed first buffer
        // must not leave the final word playing over the idle sprite.
        if !retriedFrame, let played = voice?.positionMs {
            startedAt = .now() - .milliseconds(played)
            report("audio position \(played) frame \(index + 1)")
        }
        let minimum = DispatchTime.now() + .milliseconds(80)
        let deadline = startedAt + .milliseconds(ms)
        if deadline < minimum { startedAt = minimum - .milliseconds(ms) }
        clock.schedule(deadline: max(deadline, minimum), leeway: .milliseconds(1))
    }

    private func advance() {
        guard !finished, !handingBack else { return }
        // Do not consume an unpresented frame just because its timer expired.
        // Repaint once per missed frame and bound the delay if hidden or covered.
        if !confirmed && observer != nil && retries < 3 && !retriedFrame {
            retries += 1
            retriedFrame = true
            report("retry frame \(index + 1)")
            showFrame(repaint: true)
            startedAt = startedAt + .milliseconds(120)
            scheduleNext()
            return
        }
        let atEnd = index + 1 == images.count * repeatCount
        if atEnd {
            // The output device may need a short startup time. Do not
            // switch back to idle or begin another cue while the voice ends.
            if voice?.running == true && audioTailChecks < 50 {
                audioTailChecks += 1
                clock.schedule(deadline: .now() + .milliseconds(20), leeway: .milliseconds(1))
                return
            }
            if voice?.running == true { unconfirmed = true }
            report("cue ended, tail checks \(audioTailChecks)")
        }
        if !confirmed { unconfirmed = true }
        confirmed = false
        retriedFrame = false
        index += 1
        // During the silent part of a question, yield at a loop boundary
        // so the next prompt doesn't wait for the full six seconds.
        let mayYield = !atEnd && voice?.isQuestion == true && index % images.count == 0 && voice?.running == false
        if (atEnd || mayYield) && queue.takeNext(keepIfEmpty: true) {
            playNext(reopen: false)
            return
        }
        if atEnd { handBack(); return }
        if mayYield && petStillPresent() {
            voice?.repeatIfDue(afterLoops: index / images.count)
        }
        showFrame()
        report("frame \(index + 1)")
        scheduleNext()
    }

    init(_ pet: Pet, queue: ReplayQueue) {
        self.queue = queue
        self.pet = pet
        panel = petPanel(pet, background, sprite)
        super.init()
    }

    @MainActor private func shareableWindows() async throws -> SCShareableContent {
        for _ in 0..<3 {
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            if content.windows.contains(where: { $0.windowID == panel.windowNumber }) { return content }
            try await Task.sleep(nanoseconds: 25_000_000)
        }
        throw CocoaError(.fileNoSuchFile)
    }

    @MainActor func begin() async throws {
        // List the empty panel so the background stream can exclude both pet windows.
        panel.orderFrontRegardless()
        guard panel.frame.origin == CGPoint(x: pet.rect.minX, y: CGDisplayBounds(CGMainDisplayID()).height - pet.rect.maxY)
        else { finish(3); return }
        report("panel ready")
        // A new clear panel may not yet be listed as on-screen by WindowServer.
        // Ask for all window IDs and wait briefly for this panel to appear.
        async let pending = shareableWindows()
        guard loadPose() else { report("atlas invalid"); finish(7); return }
        voice?.prepare()
        idleMatcher = SpriteMatcher(spriteRow(CommandLine.arguments[1], row: 0))
        report("images loaded")
        let content = try await pending
        report("windows ready")
        guard let display = content.displays.first(where: { $0.frame.contains(pet.rect) && CGDisplayIsAsleep($0.displayID) == 0 }),
              let native = content.windows.first(where: {
                  $0.windowID == pet.window && $0.owningApplication?.processID == pet.owner && $0.isOnScreen
              }), let own = content.windows.first(where: { $0.windowID == panel.windowNumber })
        else { report("Missing display or window"); finish(3); return }
        let filter = SCContentFilter(display: display, excludingWindows: [native, own])
        let config = SCStreamConfiguration()
        // Only the small rectangle behind the pet, without cursor, microphone, audio or storage.
        config.sourceRect = pet.rect.offsetBy(dx: -display.frame.minX, dy: -display.frame.minY)
        config.width = Int(pet.rect.width * panel.backingScaleFactor)
        config.height = Int(pet.rect.height * panel.backingScaleFactor)
        config.showsCursor = false
        config.capturesAudio = false
        config.minimumFrameInterval = CMTime(value: 1, timescale: 30)
        config.queueDepth = 3
        config.pixelFormat = kCVPixelFormatType_32BGRA
        let capture = SCStream(filter: filter, configuration: config, delegate: self)
        stream = capture
        try capture.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
        // Sample the visible result, with no cursor, sound or storage. Unlike
        // the backdrop stream this includes the panel the user actually sees.
        let visible = SCContentFilter(display: display, excludingWindows: [])
        let check = SCStream(filter: visible, configuration: config, delegate: self)
        do {
            observer = check
            try check.addStreamOutput(self, type: .screen, sampleHandlerQueue: .main)
            try await check.startCapture()
        } catch {
            observer = nil
            report("verification unavailable")
        }
        report("starting capture")
        try await capture.startCapture()
        report("stream started")
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { if !self.playing { self.finish(4) } }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        DispatchQueue.main.async {
            if stream === self.observer { self.observer = nil; self.unconfirmed = true }
            else if stream === self.stream {
                self.stream = nil
                if !self.handingBack { self.finish(4) }
            }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard !finished, type == .screen, buffer.isValid,
              let info = CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]], let status = info.first?[.status] as? Int,
              status == SCFrameStatus.complete.rawValue, let pixel = buffer.imageBuffer else { return }
        if stream === observer { observe(pixel); return }
        guard stream === self.stream,
              let surface = CVPixelBufferGetIOSurface(pixel)?.takeUnretainedValue() else { return }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        lastBackground = pixel
        background.contents = surface
        if !playing {
            guard petStillPresent() else { CATransaction.commit(); finish(5); return }
            playing = true
            sprite.contents = images[0]
            report("first frame")
            startCue()
            clock.setEventHandler { [weak self] in self?.advance() }
            scheduleNext()
            clock.activate()
            monitor = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [self] _ in
                guard !handingBack else { return }
                if !petStillPresent() || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
                    report("pet moved or hidden")
                    finish(5)
                }
            }
        }
        CATransaction.commit()
        CATransaction.flush()
    }

    func finish(_ status: Int32) {
        guard !finished else { return }
        finished = true
        if !playing && voice?.starts == 0 && voice?.failed == false { voice?.voiceOnly() }
        let code: Int32 = voice?.failed == true ? 13 : status
        _ = queue.takeNext(orStop: true)
        if playing { clock.cancel() }
        monitor?.invalidate()
        panel.orderOut(nil)
        report("finish \(code)")
        let stopped = DispatchGroup()
        for capture in [stream, observer].compactMap({ $0 }) {
            stopped.enter()
            capture.stopCapture { _ in stopped.leave() }
        }
        stopped.notify(queue: .main) { exit(code) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { exit(code) }
    }
}

if #available(macOS 14.0, *) {
    let watching = CommandLine.arguments.count == 3 && CommandLine.arguments[2] == "--watch"
    guard watching || CommandLine.arguments.count == 2 || voice != nil, AXIsProcessTrusted(), CGPreflightScreenCaptureAccess(),
          !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { report("permissions or reduced motion"); quitBeforePlayback(2) }
    if let state = CGSessionCopyCurrentDictionary() as? [String: Any],
       state["CGSSessionScreenIsLocked"] as? Bool == true { quitBeforePlayback(12) }
    if watching {
        guard let path = ReplayQueue.currentPath() else { exit(0) }
        // Loading the 72 poses and starting ScreenCaptureKit can exceed
        // 10 seconds on a busy Mac. Keep the live 8-second watchdog below.
        alarm(30)
        let lock = open(path + ".watch", O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0o600)
        var lockInfo = stat()
        guard lock >= 0, fstat(lock, &lockInfo) == 0, lockInfo.st_uid == geteuid(),
              lockInfo.st_mode & S_IFMT == S_IFREG, lockInfo.st_nlink == 1,
              flock(lock, LOCK_EX | LOCK_NB) == 0,
              !FileManager.default.fileExists(atPath: path) else { exit(0) }
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        guard let pet = Pet.locateWhenReady() else { exit(0) }
        let images = stillImages(CommandLine.arguments[1])
        guard images.count >= 11 else { exit(0) }
        Task { @MainActor in
            do { try await IdleRecovery(pet, images, path).run() }
            catch { report("native observer unavailable") }
            exit(0)
        }
        app.run()
        exit(0)
    }
    alarm(7)
    let queue = ReplayQueue()
    let activity = ProcessInfo.processInfo.beginActivity(options: [.userInitiatedAllowingIdleSystemSleep, .latencyCritical],
                                                         reason: "Play the Usagi cue")
    report("permissions OK")
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    guard let pet = Pet.locateWhenReady() else {
        _ = queue.takeNext(orStop: true)
        report("Usagi unavailable")
        quitBeforePlayback(3)
    }
    report("pet located")
    let player = Replay(pet, queue: queue)
    Task { @MainActor in
        do { try await player.begin() } catch { report("stream failed"); player.finish(4) }
    }
    withExtendedLifetime(activity) { app.run() }
} else { quitBeforePlayback(2) }
