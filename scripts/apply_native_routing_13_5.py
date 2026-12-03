"""Route local profile preferences through the native Telegram 13.5 screens."""
from prepare_native import replace


def apply_routing_13_5(root):
    shared = root / "submodules/TelegramUI/Sources/SharedAccountContext.swift"
    replace(shared,
        "debugFlag: context.sharedContext.immediateExperimentalUISettings.profileV2, botHasProfileWidget: false,",
        "debugFlag: VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId).profileV2Enabled ?? true, botHasProfileWidget: false,")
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
