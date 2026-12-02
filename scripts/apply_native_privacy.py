"""Wire per-account activity privacy into outbound Telegram state, keeping local reads intact."""
import re

from prepare_native import replace


ACTIVITY_REQUEST_HELPER = """// Switch outside the retrying request, so hiding activity disposes its retry timer
// and its current RPC. Emit one local answer so the caller still acknowledges
// its pending action/operation; completing without an answer can strand a queue.
func visualGramProtectActivityRequest<T, E>(privacy: Signal<Bool, NoError>, localResult: T, request: Signal<T, E>) -> Signal<T, E> {
    return privacy
    |> castError(E.self)
    |> mapToSignal { hidden -> Signal<T, E> in
        return hidden ? .single(localResult) : request
    }
    |> take(1)
}
"""


def replace_block(path, first, end, replacement, marker):
    source = path.read_text(encoding="utf-8")
    if source.count(first) != 1:
        raise ValueError(f"Unsupported start in {path.name}: {first}")
    start = source.index(first)
    stop = source.index(end, start)
    old = source[start:stop]
    if marker not in old:
        raise ValueError(f"Unsupported block in {path.name}: {marker}")
    replace(path, old, replacement)


def apply_privacy(root):
    core = root / "submodules/TelegramCore/Sources"
    store = "VisualGramLocalAppearance.shared"
    account = core / "Account/Account.swift"
    # Keep transport, push delivery, and the state manager in normal foreground mode.
    replace(account, "        self.accountPresenceManager = AccountPresenceManager(shouldKeepOnlinePresence: self.shouldKeepOnlinePresence.get(), network: network)", f"""        let visiblePresence = combineLatest(self.shouldKeepOnlinePresence.get(), {store}.hidesActivitySignal(accountId: peerId))
        |> map {{ foreground, hidden in foreground && !hidden }}
        self.accountPresenceManager = AccountPresenceManager(shouldKeepOnlinePresence: visiblePresence, network: network)""")

    typing = core / "State/ManagedLocalInputActivities.swift"
    replace(typing, "        let disposable = activities.start(next: { activities in", f"""        let disposable = combineLatest(activities, {store}.hidesActivitySignal(accountId: accountPeerId)).start(next: {{ rawActivities, hidden in
            let activities = hidden ? [:] : rawActivities""")
    # A cancel clears an already broadcast typing indicator; never transmit a new one while hidden.
    replace(typing, "            if peerId == accountPeerId {", f"""            if activity != nil && {store}.hidesActivity(accountId: accountPeerId) {{ return .complete() }}
            if peerId == accountPeerId {{""")

    # Carry the local-only decision inside the same Postbox transaction which advances the read index.
    # A suppressed read must never become an operation that is delivered after the preference turns off.
    postbox = root / "submodules/Postbox/Sources/Postbox.swift"
    replace(postbox, "public func applyInteractiveReadMaxIndex(_ messageIndex: MessageIndex)",
            "public func applyInteractiveReadMaxIndex(_ messageIndex: MessageIndex, synchronize: Bool = true)")
    replace(postbox, "postbox.applyInteractiveReadMaxIndex(messageIndex: messageIndex)",
            "postbox.applyInteractiveReadMaxIndex(messageIndex: messageIndex, synchronize: synchronize)")
    replace(postbox, "fileprivate func applyInteractiveReadMaxIndex(messageIndex: MessageIndex)",
            "fileprivate func applyInteractiveReadMaxIndex(messageIndex: MessageIndex, synchronize: Bool)")
    replace(postbox, "self.messageHistoryTable.applyInteractiveMaxReadIndex(postbox: self, messageIndex:",
            "self.messageHistoryTable.applyInteractiveMaxReadIndex(postbox: self, synchronize: synchronize, messageIndex:", expected=3)
    history = postbox.with_name("MessageHistoryTable.swift")
    replace(history, "func applyInteractiveMaxReadIndex(postbox: PostboxImpl, messageIndex:",
            "func applyInteractiveMaxReadIndex(postbox: PostboxImpl, synchronize: Bool = true, messageIndex:")
    replace(history, "        switch result {\n            case let .Push(thenSync):\n                self.synchronizeReadStateTable.set(messageIndex.id.peerId",
            "        guard synchronize else { return messageIds }\n        switch result {\n            case let .Push(thenSync):\n                self.synchronizeReadStateTable.set(messageIndex.id.peerId")

    reads = core / "TelegramEngine/Messages/ApplyMaxReadIndexInteractively.swift"
    replace(reads, "let messageIds = transaction.applyInteractiveReadMaxIndex(index)",
            f"let messageIds = transaction.applyInteractiveReadMaxIndex(index, synchronize: !{store}.hidesActivity(accountId: stateManager.accountPeerId))")
    tracker = core / "State/AccountViewTracker.swift"
    replace(tracker, "    private let accountPeerId: PeerId\n", f"""    private let accountPeerId: PeerId
    var hidesOutgoingActivity: Bool {{ {store}.hidesActivity(accountId: self.accountPeerId) }}
""")
    replace(tracker, "increment: .boolTrue))", f"increment: {store}.hidesActivity(accountId: accountPeerId) ? .boolFalse : .boolTrue))")
    replace(tracker, "                                let request: Signal<Bool, MTRpcError>\n                                switch inputPeer", f"""                                if {store}.hidesActivity(accountId: account.peerId) {{ return .complete() }}
                                let request: Signal<Bool, MTRpcError>
                                switch inputPeer""")
    replace(reads, "principalNamespace: principalNamespace)\n                viewTracker.updateMarkAllMentionsSeen",
            "principalNamespace: principalNamespace, synchronize: !viewTracker.hidesOutgoingActivity)\n                viewTracker.updateMarkAllMentionsSeen")
    replace(reads, "func _internal_readPeerHistoryToTopInteractively(transaction: Transaction, peer: Peer, principalNamespace: MessageId.Namespace)",
            "func _internal_readPeerHistoryToTopInteractively(transaction: Transaction, peer: Peer, principalNamespace: MessageId.Namespace, synchronize: Bool = true)")
    replace(reads, "principalNamespace, value: true, interactive: true", "principalNamespace, value: true, interactive: !viewTracker.hidesOutgoingActivity")
    replace(reads, "principalNamespace, value: false, interactive: true", "principalNamespace, value: false, interactive: synchronize")
    replace(reads, "transaction.applyInteractiveReadMaxIndex(readIndex)", "transaction.applyInteractiveReadMaxIndex(readIndex, synchronize: synchronize)")
    apply_thread_and_core_reads(root, core, store)
    sync = core / "State/SynchronizePeerReadState.swift"
    replace(sync, "        if !keepsReadState {\n            return confirmSynchronized",
            f"        if !keepsReadState || {store}.hidesActivity(accountId: stateManager.accountPeerId) {{\n            return confirmSynchronized")
    enqueue = core / "PendingMessages/EnqueueMessage.swift"
    replace(enqueue, "transaction.applyInteractiveReadMaxIndex(index)", f"transaction.applyInteractiveReadMaxIndex(index, synchronize: !{store}.hidesActivity(accountId: account.peerId))")
    mark = reads.with_name("MarkAllChatsAsRead.swift")
    replace(mark, "            var signals: [Signal<Void, NoError>] = []", f"""            let hidden = {store}.hidesActivity(accountId: stateManager.accountPeerId)
            var signals: [Signal<Void, NoError>] = []""")
    replace(mark, "                    if peerId.namespace == Namespaces.Peer.CloudChannel {", """                    if hidden {
                        if let peer = transaction.getPeer(peerId) {
                            _internal_readPeerHistoryToTopInteractively(transaction: transaction, peer: peer, principalNamespace: Namespaces.Message.Cloud, synchronize: false)
                        }
                        continue
                    }
                    if peerId.namespace == Namespaces.Peer.CloudChannel {""")

    # Media and mention workers still complete their local bookkeeping without remote read receipts.
    consume = core / "State/ManagedSynchronizeConsumeMessageContentsOperations.swift"
    signature = "private func synchronizeConsumeMessageContents(transaction: Transaction, network: Network, stateManager: AccountStateManager, peerId: PeerId, operation: SynchronizeConsumeMessageContentsOperation, once: SyncCoreOutboxAttempt? = nil) -> Signal<Void, NoError> {"
    replace(consume, signature, signature + f"\n    if {store}.hidesActivity(accountId: stateManager.accountPeerId) {{ return .complete() }}")
    mentions = consume.with_name("ManagedConsumePersonalMessagesActions.swift")
    for api, response, expected in (("messages", "Api.messages.AffectedMessages?", 2), ("channels", "Api.Bool", 2)):
        text = mentions.read_text(encoding="utf-8")
        pattern = r"return (requestRetryingTransientErrors\(network\.request\(Api\.functions\." + api + r"\.readMessageContents\([^\n]+)"
        def protect(match):
            request = match.group(1)
            if api == "messages":
                return f"return visualGramProtectActivityRequest(privacy: localOnly ? .single(true) : {store}.hidesActivitySignal(accountId: stateManager.accountPeerId), localResult: Optional<Api.messages.AffectedMessages>.none, request: {request} |> map(Optional.init))"
            return f"return visualGramProtectActivityRequest(privacy: localOnly ? .single(true) : {store}.hidesActivitySignal(accountId: stateManager.accountPeerId), localResult: Api.Bool.boolTrue, request: {request})"
        if api == "messages":
            pattern += r"\n[ \t]+\|> map\(Optional.init\)"
        text, count = re.subn(pattern, protect, text)
        if count != expected:
            raise ValueError(f"Unsupported {api} read receipt sites: {count}")
        mentions.write_text(text, encoding="utf-8", newline="\n")
    for action, function in (("ConsumePersonalMessageAction", "synchronizeConsumeMessageContents"), ("ReadReactionAction", "synchronizeReadMessageReactionsOrPollVotes")):
        replace(mentions, f"if let _ = entry.action as? {action}", f"if let action = entry.action as? {action}")
        replace(mentions, f"{function}(transaction: transaction, postbox: postbox, network: network, stateManager: stateManager, id: entry.id)",
                f"{function}(transaction: transaction, postbox: postbox, network: network, stateManager: stateManager, id: entry.id, localOnly: action.localOnly)")
        replace(mentions, f"func {function}(transaction: Transaction, postbox: Postbox, network: Network, stateManager: AccountStateManager, id: MessageId)",
                f"func {function}(transaction: Transaction, postbox: Postbox, network: Network, stateManager: AccountStateManager, id: MessageId, localOnly: Bool)")
    hide_queued_activity(core, store)
    bulk = consume.with_name("ManagedSynchronizeMarkAllUnseenPersonalMessagesOperations.swift")
    for method in ("synchronizeMarkAllUnseen", "synchronizeMarkAllUnseenReactions", "synchronizeMarkAllUnseenPollVotes"):
        signature = next(line for line in bulk.read_text(encoding="utf-8").splitlines() if line.startswith("private func " + method + "("))
        replace(bulk, signature, signature + f"\n    if {store}.hidesActivity(accountId: stateManager.accountPeerId) {{ return .complete() }}")
    protect_retrying_activity(core, store)
    apply_accounts_and_icons(root)


def protect_retrying_activity(core, store):
    # Keep cancellation outside retry/restart. Each hidden result travels through
    # the worker's existing acknowledgement and operation-log removal path.
    consume = core / "State/ManagedSynchronizeConsumeMessageContentsOperations.swift"
    text = consume.read_text(encoding="utf-8")
    pattern = r"return (requestRetryingTransientErrors\(network\.request\(Api\.functions\.(messages|channels)\.readMessageContents\([^\n]+)\n[ \t]+\|> map\(Optional.init\)"
    def protect_consume(match):
        response = "Api.messages.AffectedMessages" if match.group(2) == "messages" else "Api.Bool"
        return f"return visualGramProtectActivityRequest(privacy: {store}.hidesActivitySignal(accountId: stateManager.accountPeerId), localResult: Optional<{response}>.none, request: {match.group(1)} |> map(Optional.init))"
    text, count = re.subn(pattern, protect_consume, text)
    if count != 2:
        raise ValueError(f"Unsupported retrying consume receipts: {count}")
    consume.write_text(text, encoding="utf-8", newline="\n")
    bulk = consume.with_name("ManagedSynchronizeMarkAllUnseenPersonalMessagesOperations.swift")
    text = bulk.read_text(encoding="utf-8")
    pattern = r"let signal = (requestRetryingTransientErrors\(request, [^\n]+)\n[ \t]+\|> map\(Optional.init\)"
    text, count = re.subn(pattern, lambda match: f"let signal = visualGramProtectActivityRequest(privacy: {store}.hidesActivitySignal(accountId: stateManager.accountPeerId), localResult: Optional<Api.messages.AffectedHistory>.none, request: {match.group(1)} |> map(Optional.init))", text)
    if count != 3:
        raise ValueError(f"Unsupported retrying read-all receipts: {count}")
    bulk.write_text(text, encoding="utf-8", newline="\n")
    counters = core / "State/MessageCounterExecutors.swift"
    replace(counters, "/// The unread counters' executors,", ACTIVITY_REQUEST_HELPER + "\n/// The unread counters' executors,")
    # Lean counters use their own once/commit protocol. A definite local answer
    # removes the stored read-all without confirming a server counter or replaying.
    replace(counters, '        return sendMessageCounterRequest(request, mode: .once, logTag: "SynchronizeMarkAllUnseen",', '''        let privacy = VisualGramLocalAppearance.shared.changes
        |> mapToSignal { _ -> Signal<Bool, NoError> in
            return postbox.transaction { transaction in
                return VisualGramLocalAppearance.shared.hidesActivity(in: transaction)
            }
        }
        |> distinctUntilChanged
        let protectedRequest = sendMessageCounterRequest(request, mode: .once, logTag: "SynchronizeMarkAllUnseen",''')
    replace(counters, """            }
        }
    }
}

/// A read-all's write half,""", """            }
        }
        return visualGramProtectActivityRequest(privacy: privacy, localResult: MessageCounterReadAllRequest.definite(MTRpcError(errorCode: 0, errorDescription: "Local activity privacy"), stored), request: protectedRequest)
    }
}

/// A read-all's write half,""")


def apply_thread_and_core_reads(root, core, store):
    pending = core / "State/PendingThreadReads.swift"
    entry = "func addPendingThreadRead(transaction: Transaction, peerId: PeerId, threadId: Int64, maxId: Int32) {"
    replace(pending, entry, entry + f"\n    guard !{store}.hidesActivity(in: transaction) else {{ return }}")
    signature = "func managedThreadReadPushes(postbox: Postbox, network: Network, stateManager: AccountStateManager? = nil) -> Signal<Void, NoError> {"
    wrapper = """func managedThreadReadPushes(postbox: Postbox, network: Network, stateManager: AccountStateManager? = nil) -> Signal<Void, NoError> {
    return VisualGramLocalAppearance.shared.changes
    |> mapToSignal { _ -> Signal<Bool, NoError> in
        return postbox.transaction { transaction in
            return VisualGramLocalAppearance.shared.hidesActivity(in: transaction)
        }
    }
    |> distinctUntilChanged
    |> mapToSignal { hidden -> Signal<Void, NoError> in
        if hidden {
            // Cancel a running legacy subscription before dropping its persisted
            // queued marks. Lean-core requests have an independent guard below.
            stateManager?.showReadStates([:], threads: true)
            return postbox.transaction { transaction -> Void in
                transaction.updatePreferencesEntry(key: PreferencesKeys.pendingThreadReads, { _ in
                    return PreferencesEntry(PendingThreadReads(items: []))
                })
            }
        }
        return managedVisualGramVisibleThreadReadPushes(postbox: postbox, network: network, stateManager: stateManager)
    }
}

private func managedVisualGramVisibleThreadReadPushes(postbox: Postbox, network: Network, stateManager: AccountStateManager?) -> Signal<Void, NoError> {"""
    replace(pending, signature, wrapper)
    executors = core / "State/Core/SyncCoreReadStateExecutors.swift"
    entry = "        host.readStateInFlight(token).set(signal.start(next: { [weak host] answer in"
    replace(executors, entry, """        let activityProtectedSignal = VisualGramLocalAppearance.shared.hidesActivitySignal(accountId: self.accountPeerId)
        |> mapToSignal { hidden -> Signal<SyncCoreReadStateAnswer, NoError> in
            if hidden {
                // Settle the persisted read operation locally; never retry it
                // after Ghost mode is disabled. Switching also cancels a running
                // request subscription before feeding this definite answer.
                return .single(.failed(error: .definite(code: 0, description: "Local activity privacy")))
            }
            return signal
        }
        |> take(1)
        host.readStateInFlight(token).set(activityProtectedSignal.start(next: { [weak host] answer in""")


def hide_queued_activity(core, store):
    # Persist the decision on a delayed receipt. Reopening the queue after a restart or a
    # quick toggle must still consume the local unread mention, without broadcasting it.
    actions = core / "SyncCore/SyncCore_ConsumePersonalMessageAction.swift"
    replace(actions, "    public init() {\n    }", """    public let localOnly: Bool

    public init(localOnly: Bool = false) {
        self.localOnly = localOnly
    }""", expected=2)
    replace(actions, "public init(decoder: PostboxDecoder) {\n    }", 'public init(decoder: PostboxDecoder) {\n        self.localOnly = decoder.decodeBoolForKey("lo", orElse: false)\n    }', expected=2)
    replace(actions, "public func encode(_ encoder: PostboxEncoder) {\n    }", 'public func encode(_ encoder: PostboxEncoder) {\n        encoder.encodeBool(self.localOnly, forKey: "lo")\n    }', expected=2)
    for name in ("ConsumePersonalMessageAction", "ReadReactionAction"):
        replace(actions, f"if let _ = to as? {name} {{\n            return true", f"if let other = to as? {name} {{\n            return self.localOnly == other.localOnly")
    for relative, mention_count, reaction_count in (
        ("State/AccountViewTracker.swift", 0, 1),
        ("State/ManagedSynchronizeMarkAllUnseenPersonalMessagesOperations.swift", 0, 1),
        ("State/MessageCounterReadAll.swift", 1, 0),
        ("TelegramEngine/Messages/InstallInteractiveReadMessagesAction.swift", 1, 2),
        ("TelegramEngine/Messages/MarkMessageContentAsConsumedInteractively.swift", 1, 2),
    ):
        path = core / relative
        for name, count in (("ConsumePersonalMessageAction", mention_count), ("ReadReactionAction", reaction_count)):
            replace(path, f"action: {name}()", f"action: {name}(localOnly: {store}.hidesActivity(in: transaction))", expected=count)
    content = core / "TelegramEngine/Messages/MarkMessageContentAsConsumedInteractively.swift"
    start = "        if let message = transaction.getMessage(messageId), message.flags.contains(.Incoming) {"
    replace(content, start, start + f"\n            let localOnly = {store}.hidesActivity(in: transaction)")
    replace(content, "if let state = transaction.getPeerChatState(message.id.peerId) as? SecretChatState {",
            "if !localOnly, let state = transaction.getPeerChatState(message.id.peerId) as? SecretChatState {")
    replace(content, "                        } else {\n                            addSynchronizeConsumeMessageContentsOperation",
            "                        } else if !localOnly {\n                            addSynchronizeConsumeMessageContentsOperation")
    replace(content, "                            if let state = state, let layer = layer, let globallyUniqueId = message.globallyUniqueId {",
            "                            if !localOnly, let state = state, let layer = layer, let globallyUniqueId = message.globallyUniqueId {", expected=2)
    bulk = core / "State/MessageCounterReadAll.swift"
    for operation in ("addSynchronizeMarkAllUnseenPersonalMessagesOperation", "addSynchronizeMarkAllUnseenReactionsOperation", "addSynchronizeMarkAllUnseenPollVotesOperation"):
        old = next(line for line in bulk.read_text(encoding="utf-8").splitlines() if operation + "(transaction:" in line)
        indent = old[:old.index(operation)]
        replace(bulk, old, f"{indent}if !{store}.hidesActivity(in: transaction) {{\n    {old}\n{indent}}}")

    # Cancel queued/retrying RPC subscriptions as soon as the privacy mode is switched on.
    manager = core / "State/ManagedSynchronizePeerReadStates.swift"
    replace(manager, "    private var currentState:", "    private var hidingActivity = false\n    private var currentState:")
    replace(manager, "self.disposable = (postbox.synchronizePeerReadStatesView()\n", f"self.disposable = (combineLatest(postbox.synchronizePeerReadStatesView(), {store}.hidesActivitySignal(accountId: stateManager.accountPeerId))\n")
    replace(manager, "start(next: { [weak self] view in", "start(next: { [weak self] view, hidden in")
    replace(manager, "            strongSelf.currentState = view.operations", """            if hidden && !strongSelf.hidingActivity {
                for operation in strongSelf.activeOperations.values { operation.disposable.dispose() }
                strongSelf.activeOperations.removeAll()
                strongSelf.pendingOperations.removeAll()
            }
            strongSelf.hidingActivity = hidden
            strongSelf.currentState = view.operations""")


def apply_accounts_and_icons(root):
    settings = root / "submodules/SettingsUI/Sources"
    # Keep the native account creation entry point (including testingEnvironment), removing the account-count paywall.
    for file, end in (("LogoutOptionsController.swift", "    }, setPasscode:"),
                      ("DeleteAccountOptionsController.swift", "    }, setupPrivacy:")):
        path = settings / file
        start = "        let _ = (activeAccountsAndPeers(context: context)\n"
        replace_block(path, start, end, """        context.sharedContext.beginNewAuth(testingEnvironment: context.account.testingEnvironment)
        dismissImpl?()
""", "maximumAvailableAccounts")
    path = root / "submodules/TelegramUI/Components/PeerInfo/PeerInfoScreen/Sources/PeerInfoScreenSettingsActions.swift"
    replace_block(path, "        case .addAccount:\n", "        case .logout:\n",
                  "        case .addAccount:\n            self.context.sharedContext.beginNewAuth(testingEnvironment: self.context.account.testingEnvironment)\n", "maximumAvailableAccounts")
    utils = root / "submodules/AccountUtils/Sources/AccountUtils.swift"
    replace(utils, "public let maximumNumberOfAccounts = 3\npublic let maximumPremiumNumberOfAccounts = 4", "public let maximumNumberOfAccounts = Int.max\npublic let maximumPremiumNumberOfAccounts = Int.max")
    theme = settings / "Themes/ThemeSettingsController.swift"
    replace(theme, "    var appIcons = context.sharedContext.applicationBindings.getAvailableAlternateIcons()", "    let appIcons = context.sharedContext.applicationBindings.getAvailableAlternateIcons()")
    replace_block(theme, "    let premiumConfiguration = PremiumConfiguration.with(appConfiguration: context.currentAppConfiguration.with { $0 })\n", "    let availableAppIcons:", "", "appIcons.filter")
    replace_block(theme, "    }, selectAppIcon: { icon in\n", "    }, editTheme:", """    }, selectAppIcon: { icon in
        context.sharedContext.applicationBindings.requestSetAlternateIconName(icon.isDefault ? nil : icon.name, { success in
            if success { currentAppIconName.set(icon.name) }
        })
""", "icon.isPremium")
    replace(theme.with_name("ThemeSettingsAppIconItem.swift"), "locked: !item.isPremium && icon.isPremium", "locked: false")
    app = root / "submodules/TelegramUI/Sources/AppDelegate.swift"
    replace(app, """                if buildConfig.isInternalBuild {
                    icons.append(PresentationAppIcon(name: "WhiteFilledIcon", imageName: "WhiteFilledIcon"))
                }""", """                icons.append(PresentationAppIcon(name: "WhiteFilledIcon", imageName: "WhiteFilledIcon"))""")

