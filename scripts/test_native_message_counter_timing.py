"""Reproduce the upstream sleep race and exercise its actual patched helper."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from sync_validation_timing import apply_screen_timing_patch, apply_launch_backoff_timing_patch


def swift_fixture(root):
    core = root / "submodules/TelegramCore"
    launch_source = (core / "Tests/StateSync/LeanSyncCoreHostTests.swift").read_text(encoding="utf-8")
    launch_patched = apply_launch_backoff_timing_patch(launch_source)
    for token in ("let retrySentAt = Atomic<Double?>(value: nil)", "retryObserved.signal()",
                  "let releasedAt = ProcessInfo.processInfo.systemUptime",
                  "XCTAssertGreaterThanOrEqual(sentAt - releasedAt, 0.2",
                  "count: 2, timeout: 5.0", "XCTAssertNil(self.fixture.accountState())"):
        assert token in launch_patched, token
    name = "    func testAFirstLaunchResetThatWritesNothingAsksGetStateAgainAfterTheBackoff() {"
    start = launch_source.index(name)
    end = launch_source.index("\n    }", start) + 6
    assert launch_source[:start] == launch_patched[:start]
    assert launch_source[end:] == launch_patched[launch_patched.index("\n    }", start) + 6:]
    try:
        apply_launch_backoff_timing_patch(launch_patched)
    except ValueError:
        pass
    else:
        raise AssertionError("Launch timing patch must reject duplicate application")
    original = (core / "Tests/StateSync/MessageCounterScreensTests.swift").read_text(encoding="utf-8")
    patched = apply_screen_timing_patch(original)
    # All test methods, their durations, and assertions are preserved verbatim.
    boundary = "    /// Batch 6: a context is hidden"
    assert original[original.index(boundary):] == patched[patched.index(boundary):]
    try:
        apply_screen_timing_patch(patched)
    except ValueError:
        pass
    else:
        raise AssertionError("Timing patch must reject an already patched/unsupported layout")
    for anchor in ("private var routed:", "self.routed.append((context, keys))", "private func wait(_ seconds: Double)", "self.wait(self.showDelay + 0.1)"):
        # The last anchor also occurs in the manual timing tests: change only
        # the helper's first occurrence, leaving every test method untouched.
        try:
            apply_screen_timing_patch(original.replace(anchor, "UNSUPPORTED_TIMING_LAYOUT", 1))
        except ValueError:
            pass
        else:
            raise AssertionError("Unsupported timing layout escaped strict anchors: " + anchor)
    helper_start = patched.index("    private func shown(")
    helper = patched[helper_start:patched.index("\n    }", helper_start) + 6]
    callback_start = patched.index("        return MessageCounterScreens(")
    callback = patched[callback_start:patched.index("\n    }", callback_start)]
    production = (core / "Sources/State/MessageCounterScreens.swift").read_text(encoding="utf-8")
    production = production.replace("import Postbox\n", "").replace("import SwiftSignalKit\n", "")
    return '''import Foundation
import CoreFoundation
import Dispatch
struct MessageCounterKey: Hashable { let value: Int }
var assertionFailures = 0
func XCTAssertEqual<T: Equatable>(_ actual: T, _ expected: T, _ message: String) {
    if actual != expected { assertionFailures += 1 }
}
''' + production + '''
final class Harness {
    let queue = Queue(name: "MessageCounterTimingFixture")
    var routed: [(context: Int, keys: Set<MessageCounterKey>)] = []
    var routeObserver: ((Int, Set<MessageCounterKey>) -> Void)?
    let hideDelay = 0.2
    let showDelay = 0.15
    let recentlyAsked = 0.3
    func makeScreens() -> MessageCounterScreens {
''' + callback + '''
    }
''' + helper.replace("private func shown(", "func shown(") + '''
    func log() -> [(context: Int, keys: Set<MessageCounterKey>)] {
        var result: [(context: Int, keys: Set<MessageCounterKey>)] = []
        self.queue.sync { result = self.routed }
        return result
    }
}
let a = MessageCounterKey(value: 1)
let b = MessageCounterKey(value: 2)

// Reproduce arm-after-sleep deterministically: hold the input queue through the
// entire old sleep, then enqueue a read before unblocking the inputs/timer arm.
let old = Harness()
let oldScreens = old.makeScreens()
let unlock = DispatchSemaphore(value: 0)
old.queue.async { unlock.wait() }
oldScreens.setShown(context: 1, isShown: true)
oldScreens.update(context: 1, keys: [a])
Thread.sleep(forTimeInterval: old.showDelay + 0.1)
Queue.concurrentDefaultQueue().async {
    Thread.sleep(forTimeInterval: 0.05)
    unlock.signal()
}
assert(old.log().isEmpty, "the former fixed-sleep helper must reproduce the missed route")
withExtendedLifetime(oldScreens) { Thread.sleep(forTimeInterval: 0.3) }
assert(old.log().last?.keys == [a])

// The extracted new helper waits for the real callback, including backpressure
// before observer registration, and the next key change is still immediate.
let current = Harness()
let screens = current.makeScreens()
current.queue.async { Thread.sleep(forTimeInterval: 0.35) }
current.shown(screens, 1, [a])
assert(assertionFailures == 0 && current.log().last?.keys == [a])
screens.update(context: 1, keys: [a, b])
assert(current.log().last?.keys == [a, b])

// Wrong context/keys cannot satisfy the wait. Suppress the actual observation;
// the same extracted helper must report one bounded failure rather than pass.
let missing = Harness()
let missingScreens = MessageCounterScreens(queue: missing.queue, hideDelay: 0.2, showDelay: 0.15, recentlyAsked: 0.3, route: { context, keys in
    missing.routeObserver?(context + 1, keys)
    missing.routeObserver?(context, [b])
})
missing.shown(missingScreens, 1, [a])
assert(assertionFailures == 1, "missing/mismatched callback must fail the deadline")
missing.queue.sync { assert(missing.routeObserver == nil) }
print("PASS actual MessageCounterScreens/SwiftSignalKit: old sleep race reproduced, delayed queue succeeds, exact callback required, missing route fails bounded deadline")
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--static-only", action="store_true", help="Validate extraction and strict anchors without Mac Swift")
    args = parser.parse_args()
    fixture = swift_fixture(args.root)
    if args.static_only:
        print("PASS strict timing anchors, unchanged test methods, helper/callback extraction and unsupported-layout rejection")
        raise SystemExit(0)
    kit = args.root / "submodules/SSignalKit/SwiftSignalKit/Source"
    with tempfile.TemporaryDirectory(prefix="duckgram-counter-timing-") as folder:
        source = Path(folder) / "main.swift"
        binary = Path(folder) / "counter-timing"
        source.write_text(fixture, encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-module-name", "SwiftSignalKit",
                        *map(str, sorted(kit.glob("*.swift"))), str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=30)
