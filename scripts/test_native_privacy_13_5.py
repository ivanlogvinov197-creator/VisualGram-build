"""Guard the migrated 13.5 receipt graph; reject missing privacy boundaries.

These source integration checks complement runtime model tests. They do not
claim that an iPhone network trace or live privacy test has been performed.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile


FILES = {
    "pending": "State/PendingThreadReads.swift",
    "core": "State/Core/SyncCoreReadStateExecutors.swift",
    "legacy": "State/ManagedSynchronizePeerReadStates.swift",
    "sync": "State/SynchronizePeerReadState.swift",
    "mentions": "State/ManagedConsumePersonalMessagesActions.swift",
    "counters": "State/MessageCounterReadAll.swift",
    "reads": "TelegramEngine/Messages/ApplyMaxReadIndexInteractively.swift",
    "reply": "TelegramEngine/Messages/ReplyThreadHistory.swift",
    "executor": "State/MessageCounterExecutors.swift",
    "consume": "State/ManagedSynchronizeConsumeMessageContentsOperations.swift",
    "bulk": "State/ManagedSynchronizeMarkAllUnseenPersonalMessagesOperations.swift",
}


def require(condition, description):
    if not condition:
        raise AssertionError(description)


def verify(files):
    pending = files["pending"]
    enqueue = pending[pending.index("func addPendingThreadRead("):pending.index("/// Completes once")]
    require("guard !VisualGramLocalAppearance.shared.hidesActivity(in: transaction) else { return }" in enqueue,
            "thread receipts must be suppressed in the enqueue transaction")
    require(enqueue.index("hidesActivity") < enqueue.index("updatePreferencesEntry"), "enqueue guard is too late")
    wrapper = pending[pending.index("func managedThreadReadPushes("):pending.index("private func managedVisualGramVisibleThreadReadPushes(")]
    for token in ("VisualGramLocalAppearance.shared.changes", "|> distinctUntilChanged", "|> mapToSignal { hidden",
                  "stateManager?.showReadStates([:], threads: true)", "PendingThreadReads(items: [])"):
        require(token in wrapper, "thread sender must cancel and clear persisted receipts: " + token)
    require(wrapper.index("if hidden") < wrapper.index("PendingThreadReads(items: [])") <
            wrapper.index("return managedVisualGramVisibleThreadReadPushes"), "hidden thread path must not start sender")

    core = files["core"]
    send = core[core.index("    func syncCoreReadStateSend("):core.index("    /// `commit`:")]
    for token in ("hidesActivitySignal(accountId: self.accountPeerId)", "|> mapToSignal { hidden",
                  '.failed(error: .definite(code: 0, description: "Local activity privacy"))',
                  "|> take(1)", "set(activityProtectedSignal.start("):
        require(token in send, "Lean read sender privacy/cancellation missing: " + token)
    require(send.index("if hidden") < send.index("return signal"), "Lean guard must run before the request subscription")

    legacy = files["legacy"]
    require("combineLatest(postbox.synchronizePeerReadStatesView(), VisualGramLocalAppearance.shared.hidesActivitySignal" in legacy,
            "legacy sender must observe toggles")
    require("for operation in strongSelf.activeOperations.values { operation.disposable.dispose() }" in legacy,
            "legacy in-flight subscriptions must cancel")
    require("!keepsReadState || VisualGramLocalAppearance.shared.hidesActivity" in files["sync"],
            "legacy queued receipts must settle locally")
    require(files["mentions"].count("visualGramProtectActivityRequest(privacy: localOnly ? .single(true) : VisualGramLocalAppearance.shared.hidesActivitySignal") == 4,
            "private and channel mention/reaction workers must honor persisted localOnly")
    for key, count in (("consume", 2), ("bulk", 3)):
        require(files[key].count("visualGramProtectActivityRequest(privacy: VisualGramLocalAppearance.shared.hidesActivitySignal") == count,
                key + " must cancel the complete retrying request and still emit a local answer")
    executor = files["executor"]
    helper = extract_helper(executor)
    for token in ("|> castError(E.self)", "|> mapToSignal { hidden", "hidden ? .single(localResult) : request", "|> take(1)"):
        require(token in helper, "retry cancellation/settlement missing: " + token)
    lean = executor[executor.index("func requestMessageCounterReadAll("):executor.index("/// A read-all's write half,")]
    for token in ("VisualGramLocalAppearance.shared.changes", "hidesActivity(in: transaction)", "|> distinctUntilChanged",
                  "return visualGramProtectActivityRequest(privacy: privacy, localResult: MessageCounterReadAllRequest.definite(", "request: protectedRequest)"):
        require(token in lean, "Lean read-all privacy cancellation/definite settlement missing: " + token)
    counters = files["counters"]
    require("ConsumePersonalMessageAction(localOnly: VisualGramLocalAppearance.shared.hidesActivity(in: transaction))" in counters,
            "new counter helper must persist local-only mentions")
    require(counters.count("if !VisualGramLocalAppearance.shared.hidesActivity(in: transaction)") == 3,
            "all three read-all counter producers must suppress enqueue")
    for key in ("reads", "reply"):
        require("addPendingThreadRead(" in files[key], "13.5 thread queue producer missing")
        require("Api.functions.messages.readDiscussion(" not in files[key] and
                "Api.functions.messages.readSavedHistory(" not in files[key], "unexpected unguarded direct thread RPC")


def extract_helper(executor):
    start = executor.index("func visualGramProtectActivityRequest<")
    return executor[start:executor.index("\n}\n", start) + 3]


def runtime_test(root, files):
    # Compile real SwiftSignalKit and Telegram's real retry loop, rather than a
    # signal stub: cancellation must dispose the scheduled retry before it fires.
    kit = root / "submodules/SSignalKit/SwiftSignalKit/Source"
    retry = (root / "submodules/TelegramCore/Sources/State/RetryingOnError.swift").read_text(encoding="utf-8")
    retry = retry.replace("import SwiftSignalKit\n", "")
    fixture = r'''
enum RequestError { case transient }
func waitForRetries() { Thread.sleep(forTimeInterval: 0.15) }
let pipe = ValuePipe<Bool>()
let privacy = Signal<Bool, NoError>.single(false) |> then(pipe.signal())
var attempts = 0
var disposed = 0
var acknowledgements = [Int]()
var completed = false
let raw = Signal<Int, RequestError> { subscriber in
    attempts += 1
    subscriber.putError(.transient)
    return ActionDisposable { disposed += 1 }
}
let retrying = retryingOnError(raw, retryDelay: { _, _ in 0.05 })
let running = visualGramProtectActivityRequest(privacy: privacy, localResult: -1, request: retrying)
    .start(next: { acknowledgements.append($0) }, completed: { completed = true })
assert(attempts == 1)
pipe.putNext(true)
assert(completed && acknowledgements == [-1] && disposed == 1)
waitForRetries()
pipe.putNext(false)
waitForRetries()
assert(attempts == 1 && acknowledgements == [-1], "hidden operation must not retry or replay after mode is disabled")
running.dispose()

// Initially hidden: no RPC subscription, one local result and queue completion.
var forbiddenSubscriptions = 0
let forbidden = Signal<Int, RequestError> { _ in
    forbiddenSubscriptions += 1
    return EmptyDisposable
}
var hiddenCompleted = false
var hiddenResults = [Int]()
let hidden = visualGramProtectActivityRequest(privacy: .single(true), localResult: -2, request: forbidden)
    .start(next: { hiddenResults.append($0) }, completed: { hiddenCompleted = true })
assert(forbiddenSubscriptions == 0 && hiddenCompleted && hiddenResults == [-2])
hidden.dispose()

// In-flight request cancellation happens before local bookkeeping is acknowledged.
let inFlightPrivacy = ValuePipe<Bool>()
var active = false
var acknowledgedAfterDisposal = false
let inFlight = Signal<Int, RequestError> { _ in
    active = true
    return ActionDisposable { active = false }
}
let cancellable = visualGramProtectActivityRequest(privacy: .single(false) |> then(inFlightPrivacy.signal()), localResult: -3, request: inFlight)
    .start(next: { _ in acknowledgedAfterDisposal = !active })
assert(active)
inFlightPrivacy.putNext(true)
assert(!active && acknowledgedAfterDisposal)
cancellable.dispose()

// Visible success retains the server answer, acknowledges once and terminates.
var successResults = [Int]()
var successCompleted = false
let success = visualGramProtectActivityRequest(privacy: privacy, localResult: -1, request: Signal<Int, RequestError>.single(42))
    .start(next: { successResults.append($0) }, completed: { successCompleted = true })
pipe.putNext(true)
assert(successCompleted && successResults == [42])
success.dispose()
print("PASS real SwiftSignalKit: retry timer cancellation, in-flight disposal, local settlement, no replay, visible success")
'''
    with tempfile.TemporaryDirectory(prefix="duckgram-privacy-runtime-") as folder:
        main = Path(folder) / "main.swift"
        executable = Path(folder) / "privacy-runtime"
        main.write_text("import Foundation\n" + extract_helper(files["executor"]) + "\n" + retry + fixture, encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-module-name", "SwiftSignalKit",
                        *map(str, sorted(kit.glob("*.swift"))), str(main), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True, timeout=30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--static-only", action="store_true", help="Source guards only; skips the Mac Swift runtime check")
    args = parser.parse_args()
    root = args.source / "submodules/TelegramCore/Sources"
    files = {key: (root / relative).read_text(encoding="utf-8") for key, relative in FILES.items()}
    verify(files)
    mutations = [
        ("pending", "guard !VisualGramLocalAppearance.shared.hidesActivity(in: transaction) else { return }"),
        ("pending", "stateManager?.showReadStates([:], threads: true)"),
        ("pending", "PendingThreadReads(items: [])"),
        ("core", "set(activityProtectedSignal.start("),
        ("core", "hidesActivitySignal(accountId: self.accountPeerId)"),
        ("legacy", "for operation in strongSelf.activeOperations.values { operation.disposable.dispose() }"),
        ("mentions", "visualGramProtectActivityRequest(privacy: localOnly ? .single(true) : VisualGramLocalAppearance.shared.hidesActivitySignal"),
        ("consume", "visualGramProtectActivityRequest(privacy: VisualGramLocalAppearance.shared.hidesActivitySignal"),
        ("bulk", "visualGramProtectActivityRequest(privacy: VisualGramLocalAppearance.shared.hidesActivitySignal"),
        ("executor", "hidden ? .single(localResult) : request"),
        ("executor", "return visualGramProtectActivityRequest(privacy: privacy, localResult: MessageCounterReadAllRequest.definite("),
        ("counters", "ConsumePersonalMessageAction(localOnly: VisualGramLocalAppearance.shared.hidesActivity(in: transaction))"),
    ]
    for key, token in mutations:
        broken = dict(files)
        require(token in broken[key], "mutation does not target the installed patch")
        broken[key] = broken[key].replace(token, "REMOVED_PRIVACY_BOUNDARY", 1)
        try:
            verify(broken)
        except (AssertionError, ValueError):
            pass
        else:
            raise AssertionError("privacy regression escaped detection: " + key)
    print(f"PASS: Telegram 13.5 thread/core/legacy/counter receipt boundaries; {len(mutations)} negative mutations rejected")
    if not args.static_only:
        runtime_test(args.source, files)


if __name__ == "__main__":
    main()
