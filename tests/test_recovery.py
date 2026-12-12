"""Exercise the native detector without starting AppKit or accessing a display."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("swiftc"), "The optional replay helper requires Swift")
class IdleRecoveryTest(unittest.TestCase):
    def test_still_pose(self):
        source = Path(__file__).resolve().parents[1] / "hooks/UsagiReplay.swift"
        swift = source.read_text()
        start = swift.index("struct StillPose {")
        end = swift.index("\n}", start) + 2
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "main.swift"
            exe = path.with_name("detector")
            path.write_text(swift[start:end] + "\n" + CHECKS)
            subprocess.run(["swiftc", str(path), "-o", str(exe)], check=True, timeout=60)
            subprocess.run([str(exe)], check=True, timeout=10)


CHECKS = r"""
// Idle cells 5 and 0 share ID 0 across the wrap. Each full cycle is 6.60 s.
for step in [250, 500] {
    var normal = StillPose()
    for ms in stride(from: 0, through: 39_600, by: step) {
        let p = [3600, 4260, 4920, 5760, 6600].firstIndex { ms % 6600 < $0 }!
        precondition(!normal.sample(p, at: Double(ms) / 1000), "ordinary idle at \(ms)")
    }
    var fairy = StillPose()
    for ms in stride(from: 0, through: 12_000, by: step) {
        let p = 5 + min(5, (ms % 1200) / 175)
        precondition(!fairy.sample(p, at: Double(ms) / 1000), "ordinary fairy at \(ms)")
    }
    for p in [nil, -1] + (0...73).map({ Optional($0) }) {
        var state = StillPose()
        let limit = p == 0 ? 4600 : ((1...10).contains(p ?? -1) || (56...71).contains(p ?? -1)) ? 1800 : Int.max
        for ms in stride(from: 0, through: 12_000, by: step) {
            let held = state.sample(p, at: Double(ms) / 1000)
            precondition(held == (ms >= limit), "held \(String(describing: p)) at \(ms)")
        }
        let t = 12.0 + Double(step) / 1000
        precondition(!state.sample(p == 0 ? 1 : 0, at: t))
        precondition(!state.sample(p, at: t + 0.1))
    }
    print("PASS \(step)ms: idle x6, fairy x10, 12s holds, change and restart")
}
// Previously unhandled: 577 identical native lookB5 samples over 16 seconds.
var frozen = StillPose()
for i in 0...576 {
    let ms = Double(i) * 16000 / 576
    let active = frozen.sample(68, at: ms / 1000)
    precondition(active == (ms >= 1800))
}
precondition(!frozen.sample(67, at: 16.25))
var tracking = StillPose()
for direction in 56...71 {
    for tick in 0..<7 {
        let ms = (direction - 56) * 1750 + tick * 250
        precondition(!tracking.sample(direction, at: Double(ms) / 1000))
    }
    precondition(StillPose.firstIdleFrame(after: direction) == 1)
}
for p in [0, 1, 5, 10, 56, 68, 71] {
    var state = StillPose()
    for i in 0...12 { _ = state.sample(p, at: Double(i) / 2) }
    precondition(state.sample(p, at: 7.25)) // Gap exactly 1.25 s is accepted.
    precondition(!state.sample(p, at: 8.501))
    precondition(!state.sample(p, at: 20.501))
    precondition(!state.sample(nil, at: 21))
    precondition(!state.sample(p, at: 21.25))
}
print("PASS gap >1.25s, 12s without samples, unknown resets")
"""
