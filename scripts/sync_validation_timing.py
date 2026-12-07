"""Synchronize upstream timing-test inputs without changing their assertions."""


def apply_screen_timing_patch(text):
    def replace_once(old, new):
        nonlocal text
        count = text.count(old)
        if count != 1:
            raise ValueError(f"Unsupported MessageCounterScreensTests layout: {count} matches for {old[:100]!r}")
        text = text.replace(old, new)

    replace_once("import Foundation\n", "import Foundation\nimport Dispatch\n")
    replace_once("    private var routed: [(context: Int, keys: Set<MessageCounterKey>)] = []\n",
                 "    private var routed: [(context: Int, keys: Set<MessageCounterKey>)] = []\n"
                 "    private var routeObserver: ((Int, Set<MessageCounterKey>) -> Void)?\n")
    replace_once("            self.routed.append((context, keys))\n",
                 "            self.routed.append((context, keys))\n"
                 "            self.routeObserver?(context, keys)\n")
    replace_once("    private func wait(_ seconds: Double) {\n        Thread.sleep(forTimeInterval: seconds)\n    }",
                 "    private func wait(_ seconds: Double) {\n"
                 "        // Start the timing window after preceding async inputs armed their timers.\n"
                 "        self.queue.sync {}\n"
                 "        Thread.sleep(forTimeInterval: seconds)\n    }")
    replace_once("""    private func shown(_ screens: MessageCounterScreens, _ context: Int, _ keys: Set<MessageCounterKey>) {
        screens.setShown(context: context, isShown: true)
        screens.update(context: context, keys: keys)
        self.wait(self.showDelay + 0.1)
    }""", """    private func shown(_ screens: MessageCounterScreens, _ context: Int, _ keys: Set<MessageCounterKey>) {
        let routed = DispatchSemaphore(value: 0)
        self.queue.sync {
            self.routeObserver = { routedContext, routedKeys in
                if routedContext == context && routedKeys == keys {
                    routed.signal()
                }
            }
        }
        screens.setShown(context: context, isShown: true)
        screens.update(context: context, keys: keys)
        let result = routed.wait(timeout: .now() + 5.0)
        self.queue.sync { self.routeObserver = nil }
        XCTAssertEqual(result, .success, "A shown screen did not route its exact keys before the deadline")
    }""")
    # Keep every existing sleep/assertion, but do not assume a due GCD timer has
    # reached its serial queue merely because the test thread's sleep elapsed.
    helper = """    private func waitForLog(_ expected: [String]) {
        let routed = DispatchSemaphore(value: 0)
        self.queue.sync { self.routeObserver = { _, _ in routed.signal() } }
        defer { self.queue.sync { self.routeObserver = nil } }
        let deadline = DispatchTime.now() + 5.0
        while true {
            let actual = self.log()
            if actual == expected { return }
            guard expected.starts(with: actual) else {
                XCTFail("Unexpected route history while waiting for exact ordered callbacks")
                return
            }
            let result = routed.wait(timeout: deadline)
            if result != .success {
                XCTAssertEqual(result, .success, "Expected route callbacks were not delivered before the deadline")
                return
            }
        }
    }

"""
    boundary = "    /// Batch 6: a context is hidden"
    replace_once(boundary, helper + boundary)
    cases = {
        "testAShowIsRoutedOnceItHasLasted": [('self.showDelay + 0.1', '["1:a"]')],
        "testAShowUndoneWithinItsDelayRoutesNothing": [('self.hideDelay + 0.2', '["1:a", "1:"]')],
        "testAScreenReplacingAnotherRoutesTheSharedKeysBeforeTheOtherLeaves": [('self.hideDelay + 0.2', '["1:a,b", "2:a", "1:"]')],
        "testAHideIsRoutedOnceItHasLasted": [('self.hideDelay + 0.2', '["1:a", "1:"]'), ('self.showDelay + 0.1', '["1:a", "1:", "1:a"]')],
        "testTheBackgroundHidesAndTheForegroundShowsAgain": [('self.hideDelay + 0.2', '["1:a", "1:"]'), ('self.showDelay + 0.1', '["1:a", "1:", "1:a"]')],
        "testAForegroundDuringACycleAsksOnce": [('self.hideDelay + 0.2', '["1:a", "1:"]'), ('self.showDelay + 0.1', '["1:a", "1:", "1:a"]')],
        "testAForegroundJustBeforeACycleAsksOnce": [('self.hideDelay + 0.2', '["1:a", "1:"]'), ('self.showDelay + 0.1', '["1:a", "1:", "1:a"]')],
        "testAHiddenContextIsNotReAskedAtACycleEnd": [('self.hideDelay + 0.2', '["1:a", "1:"]')],
    }
    for name, waits in cases.items():
        signature = '    func ' + name + '() {'
        start = text.index(signature)
        end = text.index('\n    }', start) + 6
        original = text[start:end]
        patched = original
        for duration, expected in waits:
            old = '        self.wait(' + duration + ')\n'
            if patched.count(old) != 1:
                raise ValueError('Unsupported direct timing test layout: ' + name)
            patched = patched.replace(old, old + '        self.waitForLog(' + expected + ')\n', 1)
        text = text[:start] + patched + text[end:]
    return text


def apply_launch_backoff_timing_patch(text):
    start = text.index("    func testAFirstLaunchResetThatWritesNothingAsksGetStateAgainAfterTheBackoff() {")
    stop = text.index("\n    }", start) + 6
    original = text[start:stop]
    patched = original

    def replace_once(old, new):
        nonlocal patched
        if patched.count(old) != 1:
            raise ValueError("Unsupported first-launch backoff test layout: " + old[:100])
        patched = patched.replace(old, new)

    replace_once("        self.server.always(Name.getState, { _ in .result(self.firstLaunchState) })", """        let retrySentAt = Atomic<Double?>(value: nil)
        let retryObserved = DispatchSemaphore(value: 0)
        self.server.always(Name.getState, { _ in
            let now = ProcessInfo.processInfo.systemUptime
            let _ = retrySentAt.modify { $0 ?? now }
            retryObserved.signal()
            return .result(self.firstLaunchState)
        })""")
    replace_once("        XCTAssertTrue(self.server.release(Name.getDialogs, with: .result(StateSyncApi.dialogs())))", """        // Anchor before releasing the held page, not after this test thread
        // gets scheduled again. The server handler records the actual retry.
        let releasedAt = ProcessInfo.processInfo.systemUptime
        XCTAssertTrue(self.server.release(Name.getDialogs, with: .result(StateSyncApi.dialogs())))""")
    replace_once('        XCTAssertFalse(self.server.waitForRequest(Name.getState, count: 2, timeout: 0.15), "getState again before the backoff: \\(self.server.requestNames)")\n', "")
    anchor = '        XCTAssertTrue(self.server.waitForRequest(Name.getState, count: 2, timeout: 5.0), "no getState after the backoff: \\(self.server.requestNames)")'
    replace_once(anchor, anchor + """
        XCTAssertEqual(retryObserved.wait(timeout: .now() + 5.0), .success, "The retry handler was not called")
        if let sentAt = retrySentAt.with({ $0 }) {
            XCTAssertGreaterThanOrEqual(sentAt - releasedAt, 0.2, "getState was sent before the first-miss backoff elapsed")
        } else {
            XCTFail("The retry request did not record its send time")
        }""")
    return text[:start] + patched + text[stop:]
