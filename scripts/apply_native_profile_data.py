"""Share local presentation with every native 13.5 profile/settings consumer."""
import re

from prepare_native import replace


def wrap_source(path, name):
    text = path.read_text(encoding="utf-8")
    start = text.index("public func " + name + "(")
    end = text.index(") -> Signal<PeerInfoScreenData, NoError> {", start)
    end += len(") -> Signal<PeerInfoScreenData, NoError> {")
    signature = text[start:end]
    declarations = "\n".join(line for line in signature.splitlines() if not line.lstrip().startswith("//"))
    parameters = re.findall(r"(?:\(\s*|,\s*)(\w+):", declarations)
    expected = 18 if name == "peerInfoScreenData" else 10
    if len(parameters) != expected:
        raise ValueError(f"{name} arguments changed: {parameters}")
    arguments = ", ".join(f"{key}: {key}" for key in parameters)
    wrapper = signature + f"""
    return combineLatest(visualGramServer_{name}({arguments}), VisualGramLocalAppearance.shared.changes)
    |> map {{ serverData, _ in
        return visualGramProfileData(serverData, accountId: context.account.peerId, peerId: peerId)
    }}
}}

"""
    private_signature = signature.replace("public func " + name, "private func visualGramServer_" + name, 1)
    replace(path, signature, wrapper + private_signature)


def apply_profile_data(root, project):
    data = root / "submodules/TelegramUI/Components/PeerInfo/PeerInfoData/Sources/PeerInfoData.swift"
    for property_name in ("starsState: StarsContext.State?", "tonState: StarsContext.State?", "walletBalance: Int64?"):
        replace(data, "    public let " + property_name + "\n", "    public var " + property_name + "\n",
                expected=2 if property_name.startswith("walletBalance") else 1)
    wrap_source(data, "peerInfoScreenData")
    wrap_source(data, "peerInfoScreenSettingsData")
    with data.open("a", encoding="utf-8", newline="\n") as output:
        output.write('''
// Presentation-only copies: cached/server peer records are never written back.
private func visualGramProfileData(_ serverData: PeerInfoScreenData, accountId: EnginePeer.Id, peerId: EnginePeer.Id) -> PeerInfoScreenData {
    let data = serverData.visualGramCopy()
    data.forceIsContact = serverData.forceIsContact
    let store = VisualGramLocalAppearance.shared
    let appearance = store.appearance(accountId: accountId, targetPeerId: peerId)
    data.peer = store.displayPeer(data.serverPeer, accountId: accountId)
    guard appearance.enabled else { return data }
    if let verification = appearance.verification, let cached = data.cachedData as? CachedUserData {
        data.cachedData = cached.withUpdatedVerification(verification)
    }
    if let rating = appearance.starRating, let cached = data.cachedData as? CachedUserData {
        let now = Int32(clamping: Int64(Date().timeIntervalSince1970))
        if let pending = appearance.pendingStarRating, pending.timestamp <= now {
            data.cachedData = cached.withUpdatedStarRating(pending.rating).withUpdatedPendingStarRating(nil)
        } else {
            data.cachedData = cached.withUpdatedStarRating(rating).withUpdatedPendingStarRating(appearance.pendingStarRating)
        }
    }
    if var cached = data.cachedData as? CachedUserData {
        if appearance.overridesBusinessHours == true { cached = cached.withUpdatedBusinessHours(appearance.businessHours) }
        if appearance.overridesBusinessLocation == true { cached = cached.withUpdatedBusinessLocation(appearance.businessLocation) }
        cached = cached.withUpdatedWalletCard(store.displayWalletCard(accountId: accountId, peerId: peerId, server: cached.walletCard))
        data.cachedData = cached
    }
    let owned = appearance.gifts.filter { gift in
        gift.direction == .received && gift.isHistoryOnly != true && (peerId == accountId || gift.savedToProfile != false)
    }
    if !owned.isEmpty {
        if let cached = data.cachedData as? CachedUserData {
            let serverCount = max(0, cached.starGiftsCount ?? 0)
            data.cachedData = cached.withUpdatedStarGiftsCount(Int32(clamping: Int64(serverCount) + Int64(owned.count)))
        }
        if data.profileGiftsContext != nil && data.profileGiftsCollectionsContext != nil && !data.availablePanes.contains(.gifts) {
            data.availablePanes.append(.gifts)
        }
    }
    if peerId == accountId {
        data.starsState = store.profileStarsState(data.starsState, accountId: accountId, ton: false)
        data.tonState = store.profileStarsState(data.tonState, accountId: accountId, ton: true)
        if let balance = store.localGramBalance(accountId: accountId) { data.walletBalance = balance }
    }
    return data
}
''')
    core = root / "submodules/TelegramCore/Sources/VisualGramProfilePresentation.swift"
    core.write_text('''import Foundation

public extension VisualGramLocalAppearance {
    func profileStarsState(_ server: StarsContext.State?, accountId: EnginePeer.Id, ton: Bool) -> StarsContext.State? {
        let appearance = self.appearance(accountId: accountId)
        guard appearance.enabled, let balance = ton ? appearance.grams : appearance.stars else { return server }
        var state = server ?? StarsContext.State(flags: [], balance: .zero, subscriptions: [], canLoadMoreSubscriptions: false, transactions: [], canLoadMoreTransactions: false, isLoading: false)
        state.balance = StarsAmount(value: balance, nanos: 0)
        state.flags.remove(.isPendingBalance)
        return state
    }
}
''', encoding="utf-8", newline="\n")
    # This same function feeds Settings v2. Keep wallet facts and labels consistent.
    rows = root / "submodules/TelegramUI/Components/PeerInfo/ProfileScreen/Sources/Settings/SettingsRowViews.swift"
    replace(rows, "if showsBalance, let balance = data.globalSettings?.walletBalance {",
            "if showsBalance, let balance = VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) ?? data.globalSettings?.walletBalance {")
    replace(rows, "        f.walletBalanceNano = settings.walletBalance\n",
            "        f.walletBalanceNano = VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) ?? settings.walletBalance\n")
    adapter = rows.parent.parent / "ProfileSnapshotAdapter.swift"
    replace(adapter, "        self.walletBalanceNano = cachedUserData?.walletCard?.balance\n", '''        let localWallet = VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId, targetPeerId: user.id)
        self.walletBalanceNano = (localWallet.enabled ? localWallet.grams : nil) ?? cachedUserData?.walletCard?.balance
''')
