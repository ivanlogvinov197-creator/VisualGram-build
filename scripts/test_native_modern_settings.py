"""Reject dropped local/native action boundaries in modern profile hosts."""
import argparse
from pathlib import Path


def verify(files):
    orbits = files["PageCore/ProfileOrbitGiftsSource.swift"]
    for token in ("let worn = combineLatest(", "VisualGramLocalAppearance.shared.changes",
                  "displayPeer(peer, accountId: context.account.peerId)",
                  "combineLatest(queue: Queue.mainQueue(), giftsContext.state, worn)",
                  "model = file", "pattern = file", "gift.slug", "wornGiftId: wornId, limit: limit"):
        if token not in orbits:
            raise AssertionError("Native orbit status/resources must retain local changes: " + token)
    local = "VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) != nil"
    for name in ("Actions/ProfileGiftHandler.swift", "Actions/ProfileHeaderTapHandler.swift"):
        if "visualGram: " + local not in files[name]:
            raise AssertionError("Native wallet send must route the local balance: " + name)
    if "walletAvailable: (" + local + " || WalletConfiguration" not in files["ProfileSnapshotAdapter.swift"]:
        raise AssertionError("Native user menu must offer the local wallet")
    if "f.walletAvailable = " + local + " || WalletConfiguration" not in files["Settings/SettingsRowViews.swift"]:
        raise AssertionError("Native settings must offer the local wallet")
    wallet = files["Settings/SettingsActions.swift"]
    entry = wallet[wallet.index("        case .wallet:"):]
    if entry.index("if " + local) > entry.index("guard WalletConfiguration"):
        raise AssertionError("Local wallet must precede the remote availability refresh")
    header = files["Actions/ProfileHeaderTapHandler.swift"]
    for token in ("appearance(accountId: context.account.peerId, targetPeerId: peerId)",
                  "$0.direction == .received && $0.isHistoryOnly != true", "$0.savedToProfile != false",
                  "$0.profileGift(accountId: peerId, sender: nil)",
                  "localGifts + (profileGifts?.currentState?.gifts ?? [])",
                  "subject: .profileGift(peerId, gift)", "updateSavedToProfile:", "convertToStars:",
                  "dropOriginalDetails:", "transferGift:", "upgradeGift:", "buyGift:", "shareStory:"):
        if token not in header:
            raise AssertionError("Native gift sheet scope/actions missing: " + token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    profile = args.root / "submodules/TelegramUI/Components/PeerInfo/ProfileScreen/Sources"
    paths = ("Actions/ProfileGiftHandler.swift", "Actions/ProfileHeaderTapHandler.swift", "ProfileSnapshotAdapter.swift",
             "Settings/SettingsRowViews.swift", "Settings/SettingsActions.swift", "PageCore/ProfileOrbitGiftsSource.swift")
    files = {path: (profile / path).read_text(encoding="utf-8") for path in paths}
    verify(files)
    mutations = [(name, "visualGram: VisualGramLocalAppearance.shared.localGramBalance") for name in paths[:2]]
    mutations += [(paths[1], "targetPeerId: peerId"), (paths[1], "localGifts + (profileGifts?.currentState?.gifts ?? [])"),
                  (paths[1], "transferGift:"), (paths[1], "$0.savedToProfile != false")]
    mutations += [(paths[5], "VisualGramLocalAppearance.shared.changes"),
                  (paths[5], "displayPeer(peer, accountId: context.account.peerId)")]
    for path, token in mutations:
        broken = dict(files)
        broken[path] = broken[path].replace(token, "REMOVED_NATIVE_BOUNDARY", 1)
        try:
            verify(broken)
        except (AssertionError, ValueError):
            pass
        else:
            raise AssertionError("Native action regression escaped: " + token)
    print("PASS modern native wallet, scoped gift sheet and orbit status; eight negative mutations rejected")
