"""Keep local money and gift actions on Telegram 13.5's native profile hosts."""
from prepare_native import replace


def apply_modern_settings(root):
    profile = root / "submodules/TelegramUI/Components/PeerInfo/ProfileScreen/Sources"
    orbits = profile / "PageCore/ProfileOrbitGiftsSource.swift"
    replace(orbits, """    let worn = context.engine.data.subscribe(TelegramEngine.EngineData.Item.Peer.Peer(id: peerId))
    |> map { peer -> Int64? in""", """    let worn = combineLatest(
        context.engine.data.subscribe(TelegramEngine.EngineData.Item.Peer.Peer(id: peerId)),
        VisualGramLocalAppearance.shared.changes
    )
    |> map { peer, _ -> Int64? in
        let peer = VisualGramLocalAppearance.shared.displayPeer(peer, accountId: context.account.peerId)""")
    for relative in ("Actions/ProfileGiftHandler.swift", "Actions/ProfileHeaderTapHandler.swift"):
        path = profile / relative
        replace(path, "peer: peer, walletContext: walletContext, allowOpenRecipientChat: false, completed:",
                "peer: peer, walletContext: walletContext, visualGram: VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) != nil, allowOpenRecipientChat: false, completed:")
    adapter = profile / "ProfileSnapshotAdapter.swift"
    replace(adapter,
            "walletAvailable: WalletConfiguration.with(appConfiguration: context.currentAppConfiguration.with { $0 }).isAvailable && context.walletContext != nil,",
            "walletAvailable: (VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) != nil || WalletConfiguration.with(appConfiguration: context.currentAppConfiguration.with { $0 }).isAvailable) && context.walletContext != nil,")
    rows = profile / "Settings/SettingsRowViews.swift"
    replace(rows, "        f.walletAvailable = WalletConfiguration.with(appConfiguration: appConfiguration).isAvailable",
            "        f.walletAvailable = VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) != nil || WalletConfiguration.with(appConfiguration: appConfiguration).isAvailable")
    actions = profile / "Settings/SettingsActions.swift"
    replace(actions, "        case .wallet:\n            guard WalletConfiguration", """        case .wallet:
            if VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) != nil {
                self.trimPush(context.sharedContext.makeWalletScreen(context: context))
                return
            }
            guard WalletConfiguration""")
    header = profile / "Actions/ProfileHeaderTapHandler.swift"
    replace(header, """        if let profileGifts = environment.data?.profileGiftsContext, let state = profileGifts.currentState {
            for gift in state.gifts {""", """        let profileGifts = environment.data?.profileGiftsContext
        let appearance = VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId, targetPeerId: peerId)
        // Match only the displayed profile's received, visible local gift. Keep
        // the native sheet and its guarded actions, including when server gifts
        // have not loaded yet. Never resolve a slug from another target profile.
        let localGifts: [ProfileGiftsContext.State.StarGift] = appearance.enabled ? appearance.gifts.filter {
            $0.direction == .received && $0.isHistoryOnly != true && (peerId == context.account.peerId || $0.savedToProfile != false)
        }.map { $0.profileGift(accountId: peerId, sender: nil) } : []
        let displayedGifts = localGifts + (profileGifts?.currentState?.gifts ?? [])
        if !displayedGifts.isEmpty {
            for gift in displayedGifts {""")
