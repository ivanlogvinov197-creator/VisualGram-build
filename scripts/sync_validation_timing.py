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
    return text
