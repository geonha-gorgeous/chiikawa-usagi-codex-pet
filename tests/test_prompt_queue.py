"""Run the macOS replay queue across processes without a screen or speakers."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "Requires Swift on macOS")
class PromptQueueTest(unittest.TestCase):
    def test_overlapping_submissions_keep_clip_and_gain_in_order(self):
        source = (Path(__file__).resolve().parents[1] / "hooks/UsagiReplay.swift").read_text()
        audio = source[source.index("struct QueuedCue {"):source.index("func attribute(")]
        queue = source[source.index("final class ReplayQueue {"):source.index("struct SpriteMatcher {")]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            swift = folder / "main.swift"
            exe = folder / "queue"
            for name in ("puriyaha.mp3", "birthday-spell-v2.wav", "huh.mp3", "wuyayiha.mp3",
                         "wula-high.mp3", "ura.mp3", "red-yaha.wav"):
                (folder / name).touch()
            swift.write_text(STUB + audio + queue + CHECKS)
            subprocess.run(["swiftc", str(swift), "-o", str(exe)], check=True, timeout=90)
            subprocess.run([str(exe), "atlas", str(folder / "puriyaha.mp3"), "0.324"],
                           check=True, cwd=folder, timeout=30)

    def test_waiting_frames_at_pet_sizes(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "hooks/UsagiReplay.swift").read_text()
        atlas = source[source.index("func spriteRow("):source.index("final class ReplayQueue {")]
        matcher = source[source.index("struct SpriteMatcher {"):source.index("func petPanel(")]
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "main.swift"
            main.write_text("import AppKit\nimport Accelerate\nimport CoreMedia\nimport ImageIO\n"
                            + atlas + matcher + FRAME_CHECKS)
            exe = main.with_suffix("")
            subprocess.run(["swiftc", str(main), "-o", str(exe)], check=True, timeout=90)
            subprocess.run([str(exe), str(root / "pet/usagi/spritesheet.webp")], check=True, timeout=30)


STUB = r"""
import Foundation
func report(_ text: String) {}
final class AVAudioPlayer {
    var volume: Float = 0
    var currentTime = 0.0
    var isPlaying = false
    let duration: Double
    init(contentsOf file: URL) throws {
        switch file.lastPathComponent {
        case "birthday-spell-v2.wav": duration = 3.59
        case "puriyaha.mp3": duration = 1.532
        case "wuyayiha.mp3": duration = 2.795
        default: duration = 0.732
        }
    }
    func prepareToPlay() -> Bool { true }
    func play() -> Bool { true } // No real audio device.
}
"""

CHECKS = r"""
let args = CommandLine.arguments
let q = ReplayQueue()
guard let v = voice else { fatalError("missing voice") }
v.prepare()
precondition(v.queuedCue.clip == 2 && v.milliseconds == 1640 && v.row == 7)
precondition(!q.takeNext(keepIfEmpty: true))
precondition(FileManager.default.fileExists(atPath: ReplayQueue.currentPath()!))
let expected: [(String, Float, UInt32, Int)] = [
    ("red-yaha.wav", 0.45, 7, 6000),
    ("birthday-spell-v2.wav", 0.45, 1, 3590),
    ("huh.mp3", 0.45, 3, 6000),
    ("wuyayiha.mp3", 0.45, 4, 6000),
    ("puriyaha.mp3", 0.324, 2, 1640),
    ("wula-high.mp3", 0.351, 5, 6000),
    ("ura.mp3", 0.2025, 6, 6000),
    ("birthday-spell-v2.wav", 0.25, 1, 3590)
]
for (file, gain, _, _) in expected {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: args[0])
    p.arguments = ["atlas", URL(fileURLWithPath: file).path, String(gain)]
    try p.run()
    p.waitUntilExit()
    precondition(p.terminationStatus == 8)
}
for (_, gain, clip, ms) in expected {
    precondition(q.takeNext(keepIfEmpty: v.isQuestion))
    precondition(v.queuedCue.clip == clip && v.queuedCue.gain == gain)
    precondition(v.milliseconds == ms)
    precondition(v.row == (clip > 2 ? 6 : 7))
    precondition(v.loops == (clip > 2 ? 6 : 3))
    let previous = v.starts
    v.start()
    var played = [0]
    for loop in 1..<v.loops {
        let count = v.starts
        v.repeatIfDue(afterLoops: loop)
        if v.starts > count { played.append(loop * ms / v.loops) }
    }
    precondition(played == (clip == 7 ? [0, 3000] : [0]))
    precondition(v.starts - previous == played.count)
}
// A question can arrive just after the fairy panel closes. The prior owner
// must keep the queue until it has finished checking the native pet.
precondition(v.row == 7)
for check in [0.04, 0.46] {
    precondition(!q.takeNext(keepIfEmpty: true))
    precondition(q.handoff(elapsed: 0.0) == .wait)
    let late = Process()
    late.executableURL = URL(fileURLWithPath: args[0])
    late.arguments = ["atlas", URL(fileURLWithPath: "red-yaha.wav").path, "0.45"]
    try late.run()
    late.waitUntilExit()
    precondition(late.terminationStatus == 8)
    precondition(q.handoff(elapsed: check) == .play)
    precondition(v.row == 6 && v.milliseconds == 6000)
    let count = v.starts
    v.start()
    for n in 1..<v.loops { v.repeatIfDue(afterLoops: n) }
    precondition(v.starts == count + 2)
}
precondition(q.handoff(elapsed: 0.459) == .wait)
precondition(q.handoff(elapsed: 0.46) == .complete)
precondition(!FileManager.default.fileExists(atPath: ReplayQueue.currentPath()!))
"""

FRAME_CHECKS = r"""
let atlas = CommandLine.arguments[1]
let poses = spriteRow(atlas, row: 6)
precondition(poses.count == 6)
let matcher = SpriteMatcher(poses, waiting: true)
for width in [64, 80, 96, 108, 128, 144, 160, 192, 224, 256, 284, 288, 302, 320, 384] {
    let height = width * 208 / 192
    var buffer: CVPixelBuffer?
    CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_32BGRA, nil, &buffer)
    let pixel = buffer!
    for (i, image) in (poses + spriteRow(atlas, row: 7)).enumerated() {
        CVPixelBufferLockBaseAddress(pixel, [])
        let canvas = CGContext(data: CVPixelBufferGetBaseAddress(pixel), width: width, height: height,
            bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pixel),
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
        let rect = CGRect(x: 0, y: 0, width: width, height: height)
        canvas.setFillColor(red: 0.2, green: 0.2, blue: 0.2, alpha: 1)
        canvas.fill(rect)
        canvas.interpolationQuality = .high
        canvas.draw(image, in: rect)
        CVPixelBufferUnlockBaseAddress(pixel, [])
        precondition(matcher.frame(pixel) == (i < 6 ? i : nil), "width \\(width), pose \\(i)")
    }
}
"""
