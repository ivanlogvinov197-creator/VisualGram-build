"""Wire per-account activity privacy into outbound Telegram state, keeping local reads intact."""
import re

from prepare_native import replace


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
    # Direct readDiscussion and readSavedHistory RPCs in the forum/monoforum chat list.
    thread_rpc = r"^([ \t]+)(let _ = network\.request\(Api\.functions\.messages\.(?:readDiscussion|readSavedHistory)\([^\n]+\.start\(\))$"
    contents, changed = re.subn(thread_rpc, r"\1if !viewTracker.hidesOutgoingActivity {\n\1    \2\n\1}", reads.read_text(encoding="utf-8"), flags=re.M)
    if changed != 6:
        raise ValueError("Unsupported forum/monoforum read request layout")
    reads.write_text(contents, encoding="utf-8", newline="\n")
    reply = reads.with_name("ReplyThreadHistory.swift")
    replace(reply, "            if let subPeerId {\n                let signal = strongSelf.account.network.request(Api.functions.messages.readSavedHistory",
            f"""            if {store}.hidesActivity(accountId: strongSelf.account.peerId) {{
                strongSelf.readDisposable.set(nil)
                return
            }}
            if let subPeerId {{
                let signal = strongSelf.account.network.request(Api.functions.messages.readSavedHistory""")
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
    signature = "private func synchronizeConsumeMessageContents(transaction: Transaction, network: Network, stateManager: AccountStateManager, peerId: PeerId, operation: SynchronizeConsumeMessageContentsOperation) -> Signal<Void, NoError> {"
    replace(consume, signature, signature + f"\n    if {store}.hidesActivity(accountId: stateManager.accountPeerId) {{ return .complete() }}")
    mentions = consume.with_name("ManagedConsumePersonalMessagesActions.swift")
    private_rpc = "network.request(Api.functions.messages.readMessageContents(id: [id.id]))"
    channel_rpc = "network.request(Api.functions.channels.readMessageContents(channel: inputChannel, id: [id.id]))"
    private_pattern = r"return " + re.escape(private_rpc) + r"\n[ \t]+\|> map\(Optional.init\)"
    contents, count = re.subn(private_pattern, lambda match:
        f"return (localOnly || {store}.hidesActivity(accountId: stateManager.accountPeerId) ? Signal<Api.messages.AffectedMessages?, MTRpcError>.single(nil) : ({private_rpc} |> map(Optional.init)))",
        mentions.read_text(encoding="utf-8"))
    if count != 2:
        raise ValueError("Unsupported private read receipt sites")
    mentions.write_text(contents, encoding="utf-8", newline="\n")
    replace(mentions, "return " + channel_rpc, f"return (localOnly || {store}.hidesActivity(accountId: stateManager.accountPeerId) ? Signal<Api.Bool, MTRpcError>.single(.boolTrue) : {channel_rpc})", expected=2)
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
    apply_accounts_and_icons(root)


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
        ("State/AccountViewTracker.swift", 1, 1),
        ("State/ManagedSynchronizeMarkAllUnseenPersonalMessagesOperations.swift", 1, 1),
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
    bulk = core / "State/AccountViewTracker.swift"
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

