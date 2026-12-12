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
            for name in ("puriyaha.mp3", "birthday-spell-v2.wav"):
                (folder / name).touch()
            swift.write_text(STUB + audio + queue + CHECKS)
            subprocess.run(["swiftc", str(swift), "-o", str(exe)], check=True, timeout=90)
            subprocess.run([str(exe), "atlas", str(folder / "puriyaha.mp3"), "0.324"],
                           check=True, cwd=folder, timeout=30)


STUB = r"""
import Foundation
func report(_ text: String) {}
final class AVAudioPlayer {
    var volume: Float = 0
    var currentTime = 0.0
    var isPlaying = false
    let duration: Double
    init(contentsOf file: URL) throws {
        duration = file.lastPathComponent == "puriyaha.mp3" ? 1.532 : 3.59
    }
    func prepareToPlay() -> Bool { true }
    func play() -> Bool { fatalError("queue test must stay silent") }
}
"""

CHECKS = r"""
let args = CommandLine.arguments
let q = ReplayQueue()
guard let v = voice else { fatalError("missing voice") }
v.prepare()
precondition(v.queuedCue.clip == 2 && v.milliseconds == 1640)
let expected: [(String, Float, UInt32, Int)] = [
    ("birthday-spell-v2.wav", 0.45, 1, 3590),
    ("puriyaha.mp3", 0.324, 2, 1640),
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
    precondition(q.takeNext())
    precondition(v.queuedCue.clip == clip && v.queuedCue.gain == gain)
    precondition(v.milliseconds == ms && v.starts == 0)
}
precondition(!q.takeNext())
precondition(!FileManager.default.fileExists(atPath: ReplayQueue.currentPath()!))
"""
