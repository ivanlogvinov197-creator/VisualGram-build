"""Keep per-peer visual overlays on their integrated profile implementation."""
from prepare_native import replace


def apply_routing_13_5(root):
    shared = root / "submodules/TelegramUI/Sources/SharedAccountContext.swift"
    replace(shared,
        "private func profileScreenRoute(context: AccountContext, peer: EnginePeer) -> ProfileScreenRoute {\n",
        """private func profileScreenRoute(context: AccountContext, peer: EnginePeer) -> ProfileScreenRoute {
    // Visual settings are keyed by the target peer, not inherited globally.
    // Keep the integrated profile for that peer; unmodified peers and widget
    // bots retain Telegram's native routing and server killswitch behavior.
    if VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId, targetPeerId: peer.id).enabled {
        return .today
    }
""")
    controller = root / "submodules/TelegramUI/Sources/TelegramRootController.swift"
    replace(controller,
        "        if (self.context.sharedContext as? SharedAccountContextImpl)?.settingsV2Enabled == true {\n",
        """        if (self.context.sharedContext as? SharedAccountContextImpl)?.settingsV2Enabled == true,
           !VisualGramLocalAppearance.shared.appearance(accountId: self.context.account.peerId).enabled {
""")
    settings = root / "submodules/TelegramUI/Components/Settings/SettingsModel/Sources/SettingsRows.swift"
    replace(settings, "    return (count, limit, count >= limit)\n",
            "    return (count, limit, false)\n")

    gift = root / "submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewScreen.swift"
    signatures = {
        "func canSellOnchain(_ gift: StarGift.UniqueGift) -> Bool": "false",
        "func isMyListedOnchainSale(_ gift: StarGift.UniqueGift) -> Bool": "false",
        "func onchainProfileDisplayState(_ gift: StarGift.UniqueGift) -> Bool?": "nil",
        "func unlistGiftOnchain(_ gift: StarGift.UniqueGift)": "",
        "private func unlistGiftOnchainWithSigningAccess(_ gift: StarGift.UniqueGift)": "",
        "func resellGiftOnchain(_ gift: StarGift.UniqueGift, update: Bool)": "",
        "private func resellGiftOnchainWithSigningAccess(_ gift: StarGift.UniqueGift, update: Bool)": "",
        "func openGiftOnchainBuyOffer()": "",
    }
    for signature, result in signatures.items():
        entry = "        " + signature + " {\n"
        replace(gift, entry, entry + f"            guard !self.isVisualGramGift else {{ return {result} }}\n")
