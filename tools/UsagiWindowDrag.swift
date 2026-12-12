// A foreground-only workaround for a Usagi window that lets clicks through.
// Build and run explicitly. No input tap, screen capture or startup service.
import AppKit
import ApplicationServices
import QuartzCore

// Give the app time to enable interaction on hover. Relinquish control when
// the native window receives input again, or the pet is no longer visible.
struct Route {
    private var since: Double?
    private var nativeSince: Double?
    enum Choice: Equatable { case wait, help, leave }
    mutating func decide(now: Double, visible: Bool, inside: Bool, forwarded: Bool, button: Bool) -> Choice {
        if !visible { return .leave }
        guard inside else {
            since = nil
            nativeSince = nil
            return .wait
        }
        if !forwarded {
            since = nil
            if nativeSince == nil { nativeSince = now }
            return now - (nativeSince ?? now) > 0.4 ? .leave : .wait
        }
        nativeSince = nil
        if since == nil { since = now }
        return !button && now - (since ?? now) > 0.14 ? .help : .wait
    }
}

struct Motion {
    let anchor: CGPoint
    let native: CGRect
    let pet: CGRect
    let screen: CGRect
    // Keep the target inside the sprite, clear of the chat controls below it.
    static func area(_ pet: CGRect) -> CGRect {
        CGRect(
            x: pet.minX + pet.width * 0.23, y: pet.minY + pet.height * 0.38, width: pet.width * 0.54,
            height: pet.height * 0.41
        ).integral
    }
    func point(_ p: CGPoint) -> CGPoint {
        let x = min(max(p.x - anchor.x, ceil(screen.minX - pet.minX)), floor(screen.maxX - pet.maxX))
        let y = min(max(p.y - anchor.y, ceil(screen.minY - pet.minY)), floor(screen.maxY - pet.maxY))
        return CGPoint(x: native.minX + x.rounded(), y: native.minY + y.rounded())
    }
}

final class PetDragArea: NSView {
    var begin: ((CGPoint) -> Motion?)?
    var commit: ((CGPoint) -> Bool)?
    var finish: (() -> Void)?
    private(set) var motion: Motion?
    private var changed = false
    private var last: CGPoint?

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var acceptsFirstResponder: Bool { false }
    override func mouseDown(with event: NSEvent) {
        guard event.buttonNumber == 0,
            event.modifierFlags.intersection([.control, .command, .option, .shift]).isEmpty,
            let start = origin(event)
        else { return }
        guard let m = begin?(start), Motion.area(m.pet).contains(start) else { return }
        motion = m
        last = m.native.origin
        changed = false
    }
    private func origin(_ event: NSEvent) -> CGPoint? {
        guard let w = window else { return nil }
        let p = w.convertPoint(toScreen: event.locationInWindow)
        return CGPoint(x: p.x, y: CGDisplayBounds(CGMainDisplayID()).height - p.y)
    }
    override func mouseDragged(with event: NSEvent) {
        guard let m = motion, let p = origin(event) else { return }
        if !changed && hypot(p.x - m.anchor.x, p.y - m.anchor.y) < 3 { return }
        let destination = m.point(p)
        if destination == last { return }
        guard commit?(destination) == true else {
            end()
            return
        }
        last = destination
        changed = true
    }
    override func mouseUp(with event: NSEvent) {
        if changed { mouseDragged(with: event) }
        end()
    }
    func end() {
        if motion == nil { return }
        motion = nil
        last = nil
        changed = false
        finish?()
    }
}

func macRect(_ b: CGRect) -> CGRect {
    return CGRect(
        x: b.minX, y: CGDisplayBounds(CGMainDisplayID()).height - b.maxY, width: b.width, height: b.height)
}

func installArea(_ view: PetDragArea, rect: CGRect) -> NSPanel {
    let panel = NSPanel(
        contentRect: macRect(rect), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false
    )
    panel.isReleasedWhenClosed = false
    panel.isOpaque = false
    // A fully transparent window does not receive mouse events on macOS.
    panel.backgroundColor = NSColor.black.withAlphaComponent(0.008)
    panel.isMovable = false
    panel.hasShadow = false
    panel.hidesOnDeactivate = false
    panel.animationBehavior = .none
    panel.collectionBehavior = [.transient, .fullScreenAuxiliary, .ignoresCycle, .stationary]
    panel.level = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue + 2)
    panel.contentView = view
    return panel
}

#if !DRAG_TEST
func attribute(_ node: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    AXUIElementCopyAttributeValue(node, key as CFString, &value)
    return value
}

func bounds(_ node: AXUIElement) -> CGRect? {
    var origin = CGPoint.zero
    var size = CGSize.zero
    guard let p = attribute(node, kAXPositionAttribute), CFGetTypeID(p) == AXValueGetTypeID(),
        let s = attribute(node, kAXSizeAttribute), CFGetTypeID(s) == AXValueGetTypeID(),
        AXValueGetValue(p as! AXValue, .cgPoint, &origin),
        AXValueGetValue(s as! AXValue, .cgSize, &size)
    else { return nil }
    return CGRect(origin: origin, size: size)
}

struct Pet {
    static let titles = ["Usagi 펫", "Usagi pet"]
    let node: AXUIElement
    let rect: CGRect
    let window: CGWindowID
    let owner: pid_t
    let axWindow: AXUIElement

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
        guard
            let app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.openai.codex").first,
            let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], 0)
                as? [[String: Any]]
        else { return nil }
        let pid = app.processIdentifier
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.15)
        let windows = attribute(root, kAXWindowsAttribute) as? [AXUIElement] ?? []
        // Restrict the AX lookup to floating windows owned by the running app.
        for entry in list where entry[kCGWindowOwnerPID as String] as? pid_t == pid {
            guard let level = entry[kCGWindowLayer as String] as? Int,
                level == NSWindow.Level.floating.rawValue,
                let id = entry[kCGWindowNumber as String] as? CGWindowID,
                let dict = entry[kCGWindowBounds as String] as? [String: Any],
                let frame = CGRect(dictionaryRepresentation: dict as CFDictionary),
                let window = windows.first(where: { bounds($0)?.integral == frame.integral })
            else { continue }
            var writable = DarwinBoolean(false)
            guard
                AXUIElementIsAttributeSettable(window, kAXPositionAttribute as CFString, &writable)
                    == .success, writable.boolValue
            else { continue }
            AXUIElementSetMessagingTimeout(window, 0.15)
            var stack = [window]
            for _ in 0..<120 {
                guard let child = stack.popLast() else { break }
                if attribute(child, kAXRoleAttribute) as? String == kAXImageRole,
                    let title = attribute(child, kAXTitleAttribute) as? String,
                    Pet.titles.contains(title),
                    let rect = bounds(child), frame.contains(rect),
                    (32...384).contains(rect.width), abs(rect.width / rect.height - 192.0 / 208.0) < 0.025
                {
                    AXUIElementSetMessagingTimeout(child, 0.15)
                    return Pet(node: child, rect: rect, window: id, owner: pid, axWindow: window)
                }
                stack += attribute(child, kAXChildrenAttribute) as? [AXUIElement] ?? []
            }
        }
        return nil
    }
}

final class WindowDrag {
    private let pet: Pet
    private let screen: CGRect
    private let view = PetDragArea()
    private let panel: NSPanel
    private var rect: CGRect
    private var native: CGRect
    private var route = Route()
    private var lastCheck = 0.0
    private var dragStart = 0.0

    init?() {
        guard let pet = Pet.locateWhenReady(), let frame = bounds(pet.axWindow),
            let visible = NSScreen.screens.map({ macRect($0.visibleFrame) }).first(where: {
                $0.contains(pet.rect)
            })
        else { return nil }
        self.pet = pet
        rect = pet.rect
        screen = visible
        native = frame
        panel = installArea(view, rect: Motion.area(pet.rect))
        view.begin = { [weak self] point in self?.start(point) }
        view.commit = { [weak self] point in self?.move(to: point) ?? false }
        view.finish = { [weak self] in self?.end() }
    }

    // Fail closed if another pet replaces Usagi or the window changes independently.
    private func valid() -> Bool {
        guard let app = NSRunningApplication(processIdentifier: pet.owner), !app.isTerminated, !app.isHidden,
            (CGSessionCopyCurrentDictionary() as? [String: Any])?["CGSSessionScreenIsLocked"] as? Bool != true,
            let rows = CGWindowListCopyWindowInfo(.optionIncludingWindow, pet.window) as? [[String: Any]],
            let item = rows.first,
            item[kCGWindowIsOnscreen as String] as? Bool == true,
            item[kCGWindowOwnerPID as String] as? pid_t == pet.owner,
            item[kCGWindowLayer as String] as? Int == NSWindow.Level.floating.rawValue,
            let raw = item[kCGWindowBounds as String] as? [String: Any],
            let box = CGRect(dictionaryRepresentation: raw as CFDictionary), box.integral == native.integral,
            let title = attribute(pet.node, kAXTitleAttribute) as? String, Pet.titles.contains(title),
            bounds(pet.axWindow) == native, bounds(pet.node) == rect,
            NSScreen.screens.contains(where: { macRect($0.visibleFrame) == screen })
        else { return false }
        return true
    }

    private func recipient(_ point: CGPoint, skippingPanel: Bool) -> Int {
        let p = CGPoint(x: point.x, y: CGDisplayBounds(CGMainDisplayID()).height - point.y)
        let skip = skippingPanel && panel.isVisible ? panel.windowNumber : 0
        return NSWindow.windowNumber(at: p, belowWindowWithWindowNumber: skip)
    }

    // Intervene only if the actual recipient is *behind* the verified pet in
    // WindowServer order. A menu or another floating window must keep its input.
    private func forwarded(_ point: CGPoint) -> Bool {
        let target = recipient(point, skippingPanel: true)
        guard target > 0, target != Int(pet.window),
            let rows = CGWindowListCopyWindowInfo(
                [.optionOnScreenBelowWindow, .excludeDesktopElements], pet.window)
                as? [[String: Any]]
        else { return false }
        return rows.contains { ($0[kCGWindowNumber as String] as? Int) == target }
    }

    private func start(_ point: CGPoint) -> Motion? {
        guard panel.isVisible, Motion.area(rect).contains(point), valid(), forwarded(point),
            recipient(point, skippingPanel: false) == panel.windowNumber
        else { return nil }
        dragStart = CACurrentMediaTime()
        return Motion(anchor: point, native: native, pet: rect, screen: screen)
    }

    private func move(to dest: CGPoint) -> Bool {
        let next = rect.offsetBy(dx: dest.x - native.minX, dy: dest.y - native.minY)
        guard screen.contains(next), valid() else { return false }
        var origin = dest
        guard let value = AXValueCreate(.cgPoint, &origin),
            AXUIElementSetAttributeValue(pet.axWindow, kAXPositionAttribute as CFString, value) == .success
        else { return false }
        native.origin = dest
        rect = next
        panel.setFrame(macRect(Motion.area(rect)), display: false)
        return true
    }

    private func end() {
        panel.orderOut(nil)
        route = Route()
        lastCheck = CACurrentMediaTime()
    }

    private func leave() -> Never {
        panel.orderOut(nil)
        exit(0)
    }

    func tick() {
        let now = CACurrentMediaTime()
        if view.motion != nil {
            if now - lastCheck > 0.25 {
                lastCheck = now
                if !valid() { leave() }
            }
            if now - dragStart > 45 || NSEvent.pressedMouseButtons & 1 == 0 { view.end() }
            return
        }
        guard let cursor = CGEvent(source: nil)?.location else { leave() }
        let inside = Motion.area(rect).contains(cursor)
        var visible = true
        if now - lastCheck > (inside ? 0.13 : 0.65) {
            lastCheck = now
            visible = valid()
        }
        let decision = route.decide(
            now: now, visible: visible, inside: inside,
            forwarded: inside && forwarded(cursor), button: NSEvent.pressedMouseButtons != 0)
        switch decision {
        case .leave: leave()
        case .wait: if panel.isVisible { panel.orderOut(nil) }
        case .help:
            guard !panel.isVisible, valid(), NSEvent.pressedMouseButtons == 0,
                  let current = CGEvent(source: nil)?.location, Motion.area(rect).contains(current),
                  forwarded(current) else { return }
            panel.orderFrontRegardless()
        }
    }

    func preflight() -> Bool {
        valid() && !panel.isVisible && panel.frame.integral == macRect(Motion.area(rect)).integral
    }
}

guard CommandLine.arguments.count == 2, ["--check", "--until-hidden"].contains(CommandLine.arguments[1]) else {
    print("Usage: swift tools/UsagiWindowDrag.swift --check | --until-hidden")
    exit(2)
}
guard AXIsProcessTrusted() else {
    print("macOS Accessibility access is required.")
    exit(2)
}
let application = NSApplication.shared
application.setActivationPolicy(.prohibited)
guard let drag = WindowDrag(), drag.preflight() else {
    print("Could not verify a visible, movable Usagi window. Check the pet name and position.")
    exit(2)
}
if CommandLine.arguments[1] == "--check" {
    print("Usagi window located. Position is writable. The drag helper is inactive.")
    exit(0)
}
let lock = open(CommandLine.arguments[0], O_RDONLY | O_CLOEXEC)
guard lock >= 0, flock(lock, LOCK_EX | LOCK_NB) == 0 else {
    print("Could not lock the helper. Check whether it is already running.")
    exit(1)
}
let timer = Timer(timeInterval: 0.045, repeats: true) { _ in drag.tick() }
RunLoop.main.add(timer, forMode: .common)
application.run()
#endif
