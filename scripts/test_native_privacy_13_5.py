"""Guard the migrated 13.5 receipt graph; reject missing privacy boundaries.

These source integration checks complement runtime model tests. They do not
claim that an iPhone network trace or live privacy test has been performed.
"""
import argparse
from pathlib import Path


FILES = {
    "pending": "State/PendingThreadReads.swift",
    "core": "State/Core/SyncCoreReadStateExecutors.swift",
    "legacy": "State/ManagedSynchronizePeerReadStates.swift",
    "sync": "State/SynchronizePeerReadState.swift",
    "mentions": "State/ManagedConsumePersonalMessagesActions.swift",
    "counters": "State/MessageCounterReadAll.swift",
    "reads": "TelegramEngine/Messages/ApplyMaxReadIndexInteractively.swift",
    "reply": "TelegramEngine/Messages/ReplyThreadHistory.swift",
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
    require(files["mentions"].count("return (localOnly || VisualGramLocalAppearance.shared.hidesActivity") == 4,
            "private and channel mention/reaction workers must honor persisted localOnly")
    counters = files["counters"]
    require("ConsumePersonalMessageAction(localOnly: VisualGramLocalAppearance.shared.hidesActivity(in: transaction))" in counters,
            "new counter helper must persist local-only mentions")
    require(counters.count("if !VisualGramLocalAppearance.shared.hidesActivity(in: transaction)") == 3,
            "all three read-all counter producers must suppress enqueue")
    for key in ("reads", "reply"):
        require("addPendingThreadRead(" in files[key], "13.5 thread queue producer missing")
        require("Api.functions.messages.readDiscussion(" not in files[key] and
                "Api.functions.messages.readSavedHistory(" not in files[key], "unexpected unguarded direct thread RPC")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    root = parser.parse_args().source / "submodules/TelegramCore/Sources"
    files = {key: (root / relative).read_text(encoding="utf-8") for key, relative in FILES.items()}
    verify(files)
    mutations = [
        ("pending", "guard !VisualGramLocalAppearance.shared.hidesActivity(in: transaction) else { return }"),
        ("pending", "stateManager?.showReadStates([:], threads: true)"),
        ("pending", "PendingThreadReads(items: [])"),
        ("core", "set(activityProtectedSignal.start("),
        ("core", "hidesActivitySignal(accountId: self.accountPeerId)"),
        ("legacy", "for operation in strongSelf.activeOperations.values { operation.disposable.dispose() }"),
        ("mentions", "return (localOnly || VisualGramLocalAppearance.shared.hidesActivity"),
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


if __name__ == "__main__":
    main()
