"""Feed the native Telegram 13.5 chat list with the same local rows as legacy."""
from prepare_native import replace


def apply_chat_list_v2(root):
    page = root / "submodules/TelegramUI/Components/ChatList/ChatListV2Screen/Sources/ChatListV2PageData.swift"
    replace(page, "        let animationHistory = ChatListV2AnimationHistory()\n", """        let localPreviews: Signal<[EnginePeer.Id: VisualGramChatListPreview], NoError>
        if case .chatList = mode, case .chatList = location {
            localPreviews = VisualGramLocalAppearance.shared.changes
            |> mapToSignal { _ -> Signal<[EnginePeer.Id: VisualGramChatListPreview], NoError> in
                let ids = visualGramChatPreviewPeerIds(accountId: accountPeerId)
                guard !ids.isEmpty else { return .single([:]) }
                return context.engine.data.subscribe(
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Peer.Peer.init)),
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Messages.ChatListIndex.init)),
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Messages.ChatListGroup.init)),
                    TelegramEngine.EngineData.Item.Peer.Peer(id: accountPeerId),
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Messages.PeerReadCounters.init)),
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Peer.NotificationSettings.init)),
                    EngineDataMap(ids.map(TelegramEngine.EngineData.Item.Peer.Presence.init)),
                    TelegramEngine.EngineData.Item.NotificationSettings.Global()
                )
                |> map { peers, indices, groups, accountPeer, readCounters, notificationSettings, presences, globalSettings in
                    let now = Int32(clamping: Int64(Date().timeIntervalSince1970))
                    var result: [EnginePeer.Id: VisualGramChatListPreview] = [:]
                    for (id, peer) in peers {
                        guard let peer, let message = visualGramChatGiftMessages(
                            accountPeerId: accountPeerId, peer: peer, accountPeer: accountPeer,
                            fromTimestamp: nil, throughTimestamp: now
                        ).max(by: { $0.index < $1.index }) else { continue }
                        // These rows can represent a remote chat outside the Postbox
                        // window. Keep its actual unread and notification state.
                        let isMuted = notificationSettings[id]?._asNotificationSettings().isRemovedFromTotalUnreadCount(default: !globalSettings.privateChats.enabled) ?? !globalSettings.privateChats.enabled
                        var readState = readCounters[id]
                        readState?.isMuted = isMuted
                        result[id] = VisualGramChatListPreview(peer: peer, message: message,
                            serverIndex: indices[id] ?? nil, group: groups[id] ?? nil,
                            readState: readState, isMuted: isMuted, presence: presences[id] ?? nil)
                    }
                    return result
                }
            }
        } else {
            localPreviews = .single([:])
        }
        let viewsAndPreviews = combineLatest(views, localPreviews)
        let animationHistory = ChatListV2AnimationHistory()
""")
    replace(page, "combineLatest(queue: self.queue, views, hideArchivedFolderByDefault,", "combineLatest(queue: self.queue, viewsAndPreviews, hideArchivedFolderByDefault,")
    replace(page, "            let (update, request) = viewAndRequest\n", "            let ((update, request), localPreviews) = viewAndRequest\n")
    replace(page, "accountPeerId: accountPeerId, isMainTab: isMainTab)\n", "accountPeerId: accountPeerId, isMainTab: isMainTab, localPreviews: localPreviews, includeLocalOnlyChats: (viewFilter == nil || viewFilter == .allChats) && location == .chatList(groupId: .root) && !isSideList && !request.unreadOnly)\n")

    # Both native 13.5 and legacy headers must follow the visual status signal.
    # Explicitly clearing a visual status means no icon, including no Premium fallback.
    for relative in [
        "submodules/TelegramUI/Components/ChatList/ChatListV2Screen/Sources/ChatListV2HeaderModel.swift",
        "submodules/ChatListUI/Sources/ChatListController.swift",
    ]:
        header = root / relative
        replace(header, """            peerStatus = context.engine.data.subscribe(TelegramEngine.EngineData.Item.Peer.Peer(id: context.account.peerId))
            |> map { peer -> NetworkStatusTitle.Status? in
""", """            peerStatus = combineLatest(context.engine.data.subscribe(TelegramEngine.EngineData.Item.Peer.Peer(id: context.account.peerId)), VisualGramLocalAppearance.shared.changes)
            |> map { peer, _ -> NetworkStatusTitle.Status? in
                // DuckGram: the own visual status overrides the server status, including nil.
                let local = VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId)
                if local.enabled, local.overridesEmojiStatus {
                    if let status = local.emojiStatus, status.expirationDate.map({ $0 > Int32(Date().timeIntervalSince1970) }) ?? true {
                        return .emoji(status)
                    }
                    return nil
                }
""")
