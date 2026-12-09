"""Reproduce the upstream sleep race and exercise its actual patched helper."""
import argparse
import re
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
    # Removing only added observation waits reproduces every original test body.
    boundary = "    /// Batch 6: a context is hidden"
    methods = patched[patched.index(boundary):]
    stripped = re.sub(r'^        self\.waitForLog\([^\n]*\)\n', '', methods, flags=re.M)
    assert original[original.index(boundary):] == stripped
    assert methods.count('self.waitForLog(') == 12
    test_names = re.findall(r'    func (test[A-Za-z0-9_]+)\(\)', methods)
    assert len(test_names) == 19
    tests = methods.rsplit('\n}', 1)[0]
    def extracted(signature):
        start = patched.index(signature)
        return patched[start:patched.index('\n    }', start) + 6]
    wait_helper = extracted('    private func wait(_ seconds: Double)').replace('private func', 'func', 1)
    observed_helper = extracted('    private func waitForLog(').replace('private func', 'func', 1)
    replay = '\n'.join('do { let actual = Harness(); activeScenario = "' + name + '"; activeRouteTrace = { [weak actual] in actual?.trace() ?? "released" }; diagnostic("BEGIN ' + name + '"); let before = assertionFailures; actual.' + name + '(); diagnostic("END ' + name + ' failures=\\(assertionFailures - before)"); activeRouteTrace = nil }' for name in test_names)
    try:
        apply_screen_timing_patch(patched)
    except ValueError:
        pass
    else:
        raise AssertionError("Timing patch must reject an already patched/unsupported layout")
    for anchor in ("private var routed:", "self.routed.append((context, keys))", "private func wait(_ seconds: Double)", "self.wait(self.showDelay + 0.1)"):
        # The last anchor also occurs in manual tests: keep strict helper matching.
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
    return r'''import Foundation
import CoreFoundation
import Dispatch
struct MessageCounterKey: Hashable { let value: Int }
var assertionFailures = 0
var activeScenario = "fixture self-checks with intentional negative cases"
var activeRouteTrace: (() -> String)?
func diagnostic(_ message: String) {
    FileHandle.standardError.write(Data((message + "\n").utf8))
}
func XCTAssertEqual<T: Equatable>(_ actual: T, _ expected: T, _ message: String = "", file: StaticString = #filePath, line: UInt = #line) {
    if actual != expected {
        assertionFailures += 1
        diagnostic("ASSERTION FAILURE scenario=\(activeScenario) line=\(line) expected=\(expected) actual=\(actual) message=\(message) trace=\(activeRouteTrace?() ?? "none")")
    }
}
func XCTFail(_ message: String, file: StaticString = #filePath, line: UInt = #line) {
    assertionFailures += 1
    diagnostic("ASSERTION FAILURE scenario=\(activeScenario) line=\(line) message=\(message) trace=\(activeRouteTrace?() ?? "none")")
}
''' + production + r'''
final class Harness {
    let queue = Queue(name: "MessageCounterTimingFixture")
    let traceOrigin = ProcessInfo.processInfo.systemUptime
    var routeTimes: [(Double, Double)] = []
    var routed: [(context: Int, keys: Set<MessageCounterKey>)] = [] {
        didSet {
            if self.routed.count > oldValue.count {
                self.routeTimes.append((ProcessInfo.processInfo.systemUptime, CFAbsoluteTimeGetCurrent()))
            }
        }
    }
    var routeObserver: ((Int, Set<MessageCounterKey>) -> Void)?
    let hideDelay = 0.2
    let showDelay = 0.15
    let recentlyAsked = 0.3
    let a = MessageCounterKey(value: 1)
    let b = MessageCounterKey(value: 2)
    func makeScreens() -> MessageCounterScreens {
''' + callback + r'''
    }
''' + helper.replace("private func shown(", "func shown(") + r'''
    func trace() -> String {
        var result = ""
        self.queue.sync {
            result = self.routed.enumerated().map { index, entry in
                let stamp = index < self.routeTimes.count ? self.routeTimes[index] : (self.traceOrigin, 0)
                let keys = entry.keys.map { $0 == self.a ? "a" : "b" }.sorted().joined(separator: ",")
                return "t=\(stamp.0-self.traceOrigin),wall=\(stamp.1),context=\(entry.context),keys=\(keys)"
            }.joined(separator: ";")
        }
        return result
    }
    func entries() -> [(context: Int, keys: Set<MessageCounterKey>)] {
        var result: [(context: Int, keys: Set<MessageCounterKey>)] = []
        self.queue.sync { result = self.routed }
        return result
    }
    func log() -> [String] {
        var result: [String] = []
        self.queue.sync {
            result = self.routed.map { entry in
                "\(entry.context):" + entry.keys.map { $0 == self.a ? "a" : "b" }.sorted().joined(separator: ",")
            }
        }
        return result
    }
''' + wait_helper + "\n" + observed_helper + "\n" + tests + r'''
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
assert(old.entries().isEmpty, "the former fixed-sleep helper must reproduce the missed route")
withExtendedLifetime(oldScreens) { Thread.sleep(forTimeInterval: 0.3) }
assert(old.entries().last?.keys == [a])

// The extracted new helper waits for the real callback, including backpressure
// before observer registration, and the next key change is still immediate.
let current = Harness()
let screens = current.makeScreens()
current.queue.async { Thread.sleep(forTimeInterval: 0.35) }
current.shown(screens, 1, [a])
assert(assertionFailures == 0 && current.entries().last?.keys == [a])
screens.update(context: 1, keys: [a, b])
assert(current.entries().last?.keys == [a, b])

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
// Direct positive assertions now wait for the full ordered callback history.
assertionFailures = 0
let direct = Harness()
let directScreens = direct.makeScreens()
direct.queue.async { Thread.sleep(forTimeInterval: 0.35) }
directScreens.setShown(context: 1, isShown: true)
directScreens.update(context: 1, keys: [a])
direct.waitForLog(["1:a"])
assert(assertionFailures == 0)
direct.queue.sync { assert(direct.routeObserver == nil) }
let wrongLog = Harness()
wrongLog.queue.sync { wrongLog.routed.append((99, [b])) }
wrongLog.waitForLog(["1:a"])
assert(assertionFailures == 1, "an unexpected route must fail, not satisfy a partial match")
let absentLog = Harness()
absentLog.waitForLog(["1:a"])
assert(assertionFailures == 2, "an absent exact history must fail its bounded deadline")
assertionFailures = 0
''' + replay + r'''
assert(assertionFailures == 0, "an original upstream screen/cycle assertion failed")
print("PASS actual MessageCounterScreens/SwiftSignalKit: original 19 scenarios, old sleep race, delayed callbacks, ordered history, wrong/missing callback deadlines")
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--static-only", action="store_true", help="Validate extraction and strict anchors without Mac Swift")
    parser.add_argument("--repeat", type=int, default=1, help="Run all scenarios repeatedly; any failed iteration fails the check")
    args = parser.parse_args()
    fixture = swift_fixture(args.root)
    if args.static_only:
        print("PASS strict timing anchors, original 19 methods/assertions/sleeps retained, observer waits, full test replay extraction")
        raise SystemExit(0)
    kit = args.root / "submodules/SSignalKit/SwiftSignalKit/Source"
    with tempfile.TemporaryDirectory(prefix="duckgram-counter-timing-") as folder:
        source = Path(folder) / "main.swift"
        binary = Path(folder) / "counter-timing"
        source.write_text(fixture, encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-module-name", "SwiftSignalKit",
                        *map(str, sorted(kit.glob("*.swift"))), str(source), "-o", str(binary)], check=True)
        if not 1 <= args.repeat <= 20:
            raise ValueError("Repeat count must be between 1 and 20")
        failures = []
        for iteration in range(1, args.repeat + 1):
            print(f"Timing replay {iteration}/{args.repeat}", flush=True)
            try:
                result = subprocess.run([str(binary)], check=False, timeout=60)
                if result.returncode:
                    failures.append(iteration)
            except subprocess.TimeoutExpired:
                failures.append(iteration)
        if failures:
            raise SystemExit("Timing replay failed in iterations: " + ", ".join(map(str, failures)))
