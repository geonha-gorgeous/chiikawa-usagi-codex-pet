"""Exercise the optional drag helper without sending input to any application."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "Requires Swift on macOS")
class WindowDragTest(unittest.TestCase):
    def test_requires_explicit_mode_before_accessing_the_pet(self):
        source = Path(__file__).resolve().parents[1] / "tools/UsagiWindowDrag.swift"
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "window-drag"
            subprocess.run(["swiftc", str(source), "-o", str(exe)], check=True, timeout=90)
            for args in ([], ["--unknown"], ["--check", "--until-hidden"]):
                result = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Usage:", result.stdout)

    def test_routing_motion_and_hidden_panel(self):
        source = Path(__file__).resolve().parents[1] / "tools/UsagiWindowDrag.swift"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            main = folder / "main.swift"
            exe = folder / "drag-tests"
            main.write_text(source.read_text() + "\n" + CHECKS)
            subprocess.run(["swiftc", "-D", "DRAG_TEST", str(main), "-o", str(exe)],
                           cwd=folder, check=True, timeout=90)
            subprocess.run([str(exe)], cwd=folder, check=True, timeout=15)


CHECKS = r"""
import AppKit

func checkRouting() {
    var route = Route()
    func check(_ time: Double, _ expected: Route.Choice, visible: Bool = true,
               inside: Bool = true, forwarded: Bool = true, button: Bool = false) {
        let result = route.decide(now: time, visible: visible, inside: inside,
                                  forwarded: forwarded, button: button)
        precondition(result == expected, "Unexpected routing at \(time)")
    }
    check(0, .wait, inside: false)
    check(1, .wait)
    check(1.1, .wait)
    check(1.3, .wait, button: true)
    check(1.5, .help)
    check(2, .wait, inside: false)
    check(3, .wait)
    check(3.3, .help)
    check(4, .wait, forwarded: false)
    check(4.1, .wait)
    check(4.4, .help)
    check(5, .wait, forwarded: false)
    check(5.2, .wait, forwarded: false)
    check(5.6, .leave, forwarded: false)
    route = Route()
    check(6, .wait)
    check(6.3, .help)
    check(7, .leave, visible: false)
}

func checkDragging() {
    // The floating window can extend off screen while its pet remains fully visible.
    let screen = CGRect(x: 0, y: 24, width: 1024, height: 720)
    let frame = CGRect(x: -80, y: -64, width: 960, height: 896)
    let pet = CGRect(x: 280, y: 160, width: 96, height: 104)
    let body = Motion.area(pet)
    let center = CGPoint(x: pet.midX, y: pet.midY)
    precondition(pet.contains(body) && body.contains(center))
    precondition(!body.contains(CGPoint(x: pet.minX + 1, y: pet.minY + 1)))
    let motion = Motion(anchor: center, native: frame, pet: pet, screen: screen)
    for x in [-2048, 2048] {
        for y in [-2048, 2048] {
            let dest = motion.point(CGPoint(x: x, y: y))
            let moved = pet.offsetBy(dx: dest.x - frame.minX, dy: dest.y - frame.minY)
            precondition(screen.contains(moved))
            precondition(x < 0 ? moved.minX == screen.minX : moved.maxX == screen.maxX)
            precondition(y < 0 ? moved.minY == screen.minY : moved.maxY == screen.maxY)
        }
    }

    NSApplication.shared.setActivationPolicy(.prohibited)
    let view = PetDragArea()
    let panel = installArea(view, rect: body)
    precondition(!panel.isVisible)
    var moves = [CGPoint]()
    var finishes = 0
    var present = true
    view.begin = { p in present ? Motion(anchor: p, native: frame, pet: pet, screen: screen) : nil }
    view.commit = { p in
        guard present else { return false }
        moves.append(p)
        return true
    }
    view.finish = { finishes += 1 }

    // Dispatch to the hidden view directly. Never post events to the system.
    func send(_ type: NSEvent.EventType, _ dx: CGFloat = 0, _ dy: CGFloat = 0) {
        let point = CGPoint(x: view.bounds.midX + dx, y: view.bounds.midY + dy)
        let event = NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                                      timestamp: 0, windowNumber: panel.windowNumber,
                                      context: nil, eventNumber: 1, clickCount: 1, pressure: 1)!
        switch type {
        case .leftMouseDown: view.mouseDown(with: event)
        case .leftMouseDragged: view.mouseDragged(with: event)
        case .leftMouseUp: view.mouseUp(with: event)
        default: preconditionFailure()
        }
    }
    send(.leftMouseDown)
    send(.leftMouseDragged, 1)
    send(.leftMouseUp)
    precondition(moves.isEmpty && finishes == 1)

    send(.leftMouseDown)
    send(.leftMouseDragged, 20, 12)
    send(.leftMouseDragged, 20, 12)
    send(.leftMouseUp)
    precondition(moves == [frame.offsetBy(dx: 20, dy: -12).origin, frame.origin])
    precondition(finishes == 2 && view.motion == nil)

    send(.leftMouseDown)
    present = false
    send(.leftMouseDragged, 10)
    send(.leftMouseUp)
    send(.leftMouseDown)
    send(.leftMouseDragged, 10)
    send(.leftMouseUp)
    precondition(finishes == 3 && moves.count == 2 && view.motion == nil)
    precondition(!panel.isVisible)
}

checkRouting()
checkDragging()
"""
