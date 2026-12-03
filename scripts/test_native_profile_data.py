"""Exercise the installed profile display bridge and native orbit selection."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def source_files(root):
    ui = root / "submodules/TelegramUI"
    peer = ui / "Components/PeerInfo"
    return {
        "data": (peer / "PeerInfoData/Sources/PeerInfoData.swift").read_text(encoding="utf-8"),
        "core": (root / "submodules/TelegramCore/Sources/VisualGramProfilePresentation.swift").read_text(encoding="utf-8"),
        "route": (ui / "Sources/SharedAccountContext.swift").read_text(encoding="utf-8"),
        "tabs": (ui / "Sources/TelegramRootController.swift").read_text(encoding="utf-8"),
        "orbits": (peer / "ProfileScreen/Sources/PageCore/ProfileOrbitGiftsSource.swift").read_text(encoding="utf-8"),
        "header": (peer / "ProfileScreen/Sources/Actions/ProfileHeaderTapHandler.swift").read_text(encoding="utf-8"),
    }


def verify(files):
    data = files["data"]
    for name in ("peerInfoScreenData", "peerInfoScreenSettingsData"):
        start = data.index("public func " + name + "(")
        end = data.index("private func visualGramServer_" + name, start)
        wrapper = data[start:end]
        for token in ("combineLatest(visualGramServer_", "VisualGramLocalAppearance.shared.changes",
                      "visualGramProfileData(serverData, accountId: context.account.peerId, peerId: peerId)"):
            assert token in wrapper, (name, token)
    for token in ("serverData.visualGramCopy()", "targetPeerId: peerId", "guard appearance.enabled else { return data }",
                  "gift.direction == .received && gift.isHistoryOnly != true", "gift.savedToProfile != false",
                  "data.availablePanes.append(.gifts)", "data.cachedData = cached.withUpdatedStarGiftsCount",
                  "store.displayWalletCard", "appearance.overridesBusinessHours", "appearance.pendingStarRating"):
        assert token in data, token
    route = files["route"]
    start = route.index("private func profileScreenRoute(")
    end = route.index("@MainActor", start)
    routing = route[start:end]
    assert ".profileV2Enabled ?? true, botHasProfileWidget: false," in routing
    assert "targetPeerId: peer.id).enabled" not in routing
    assert "ProfileV2Killswitch.opensProfileV2" in routing
    tabs = files["tabs"]
    assert "if !showNewsTab {\n            controllers.append(contactsController)\n        }" in tabs
    assert "if !showNewsTab {\n            controllers.append(self.contactsController!)\n        }" in tabs
    assert "settingsV2Enabled == true,\n" not in tabs
    for token in ("giftsContext.state, worn", "displayPeer(peer, accountId: context.account.peerId)"):
        assert token in files["orbits"], token
    assert "localGifts + (profileGifts?.currentState?.gifts ?? [])" in files["header"]


def fixture(root, files):
    bridge = files["data"][files["data"].index("private func visualGramProfileData("):]
    orbit = (root / "submodules/TelegramUI/Components/PeerInfo/ProfileModel/Sources/ProfileGiftOrbits.swift").read_text(encoding="utf-8")
    orbit = orbit[orbit.index("public struct ProfileOrbitGiftCandidate"):orbit.index("/// The profiles that draw gifts")]
    return '''import Foundation
public enum EnginePeer { public typealias Id = Int; case user(Int) }
public protocol EngineCachedPeerData {}
struct Rating: Equatable { let value: Int }
struct Pending { let timestamp: Int32; let rating: Rating }
public struct StarsAmount: Equatable { var value: Int64; var nanos: Int32; static let zero = Self(value: 0, nanos: 0) }
public enum StarsContext {
 public struct State {
  struct Flags: OptionSet { let rawValue: Int; static let isPendingBalance = Self(rawValue: 1) }
  var flags: Flags; var balance: StarsAmount; var subscriptions: [Int]; var canLoadMoreSubscriptions: Bool
  var transactions: [Int]; var canLoadMoreTransactions: Bool; var isLoading: Bool
 }
}
final class CachedUserData: EngineCachedPeerData {
 var starGiftsCount: Int32? = 0; var rating: Rating?; var pending: Pending?; var verification: Int?
 var hours: Int?; var location: Int?; var walletCard: Int64?
 func copy() -> CachedUserData { let c = CachedUserData(); c.starGiftsCount = starGiftsCount; c.rating = rating; c.pending = pending; c.verification = verification; c.hours = hours; c.location = location; c.walletCard = walletCard; return c }
 func withUpdatedStarRating(_ x: Rating?) -> CachedUserData { let c = copy(); c.rating = x; return c }
 func withUpdatedPendingStarRating(_ x: Pending?) -> CachedUserData { let c = copy(); c.pending = x; return c }
 func withUpdatedVerification(_ x: Int?) -> CachedUserData { let c = copy(); c.verification = x; return c }
 func withUpdatedBusinessHours(_ x: Int?) -> CachedUserData { let c = copy(); c.hours = x; return c }
 func withUpdatedBusinessLocation(_ x: Int?) -> CachedUserData { let c = copy(); c.location = x; return c }
 func withUpdatedWalletCard(_ x: Int64?) -> CachedUserData { let c = copy(); c.walletCard = x; return c }
 func withUpdatedStarGiftsCount(_ x: Int32?) -> CachedUserData { let c = copy(); c.starGiftsCount = x; return c }
}
enum Pane: Equatable { case media, gifts }
final class PeerInfoScreenData {
 var peer: EnginePeer?; var serverPeer: EnginePeer?; var cachedData: EngineCachedPeerData?
 var forceIsContact = false; var availablePanes: [Pane] = [.media]
 var profileGiftsContext: Int? = 1; var profileGiftsCollectionsContext: Int? = 1
 var starsState: StarsContext.State?; var tonState: StarsContext.State?; var walletBalance: Int64?
 init(_ cached: CachedUserData) { cachedData = cached; peer = .user(2); serverPeer = peer }
 func visualGramCopy() -> PeerInfoScreenData { let c = PeerInfoScreenData(cachedData as! CachedUserData); c.peer = peer; c.serverPeer = serverPeer; c.availablePanes = availablePanes; c.profileGiftsContext = profileGiftsContext; c.profileGiftsCollectionsContext = profileGiftsCollectionsContext; c.starsState = starsState; c.tonState = tonState; c.walletBalance = walletBalance; return c }
}
struct Gift { enum Direction { case received, sent }; var direction: Direction = .received; var isHistoryOnly: Bool?; var savedToProfile: Bool? = true }
struct Appearance {
 var enabled = false; var verification: Int?; var starRating: Rating?; var pendingStarRating: Pending?
 var overridesBusinessHours: Bool?; var businessHours: Int?; var overridesBusinessLocation: Bool?; var businessLocation: Int?
 var gifts: [Gift] = []; var stars: Int64?; var grams: Int64?
}
public final class VisualGramLocalAppearance {
 static let shared = VisualGramLocalAppearance(); var values: [String: Appearance] = [:]
 func appearance(accountId: Int, targetPeerId: Int? = nil) -> Appearance { values["\\(accountId):\\(targetPeerId ?? accountId)"] ?? Appearance() }
 func displayPeer(_ peer: EnginePeer?, accountId: Int) -> EnginePeer? { peer }
 func displayWalletCard(accountId: Int, peerId: Int, server: Int64?) -> Int64? { appearance(accountId: accountId, targetPeerId: peerId).grams ?? server }
 func localGramBalance(accountId: Int) -> Int64? { let a = appearance(accountId: accountId); return a.enabled ? a.grams : nil }
}
''' + files["core"].replace("import Foundation\n", "") + bridge + orbit + '''
let store = VisualGramLocalAppearance.shared
let cached = CachedUserData(); cached.starGiftsCount = 3
let server = PeerInfoScreenData(cached); server.forceIsContact = true
var local = Appearance(); local.enabled = true; local.starRating = .init(value: 7)
local.overridesBusinessHours = true; local.businessHours = 9; local.grams = 123
local.gifts = [Gift(), Gift(direction: .sent), Gift(isHistoryOnly: true), Gift(savedToProfile: false)]
store.values["1:2"] = local
let shown = visualGramProfileData(server, accountId: 1, peerId: 2)
assert((shown.cachedData as! CachedUserData).starGiftsCount == 4 && shown.availablePanes == [.media, .gifts])
assert((shown.cachedData as! CachedUserData).rating == .init(value: 7) && (shown.cachedData as! CachedUserData).hours == 9)
assert(cached.starGiftsCount == 3 && cached.rating == nil && server.availablePanes == [.media], "server data must not be mutated")
assert(shown.forceIsContact)
assert((visualGramProfileData(server, accountId: 9, peerId: 2).cachedData as! CachedUserData).starGiftsCount == 3, "account scope")
assert((visualGramProfileData(server, accountId: 1, peerId: 3).cachedData as! CachedUserData).starGiftsCount == 3, "target scope")
store.values["2:2"] = local
assert((visualGramProfileData(server, accountId: 2, peerId: 2).cachedData as! CachedUserData).starGiftsCount == 5, "own hidden gifts stay available")
store.values["1:2"]!.enabled = false
assert((visualGramProfileData(server, accountId: 1, peerId: 2).cachedData as! CachedUserData).starGiftsCount == 3, "disable returns server data")
local.stars = 55; local.grams = 99; store.values["1:1"] = local
let money = visualGramProfileData(server, accountId: 1, peerId: 1)
assert(money.starsState?.balance.value == 55 && money.tonState?.balance.value == 99 && money.walletBalance == 99)
let own = StarsContext.State(flags: [.isPendingBalance], balance: .zero, subscriptions: [1], canLoadMoreSubscriptions: true, transactions: [4], canLoadMoreTransactions: true, isLoading: false)
let overlaid = store.profileStarsState(own, accountId: 1, ton: false)!
assert(overlaid.transactions == [4] && overlaid.subscriptions == [1] && !overlaid.flags.contains(.isPendingBalance))
local.stars = 88; store.values["1:1"] = local
assert(visualGramProfileData(server, accountId: 1, peerId: 1).starsState?.balance.value == 88, "subsequent change uses fresh snapshot")
let candidates: [ProfileOrbitGiftCandidate] = [.init(id: "local-pepe", isPinned: true, uniqueId: 10), .init(id: "local-cap", isPinned: true, uniqueId: 11), .init(id: "normal", isPinned: true, uniqueId: nil), .init(id: "local-pepe", isPinned: true, uniqueId: 10)]
assert(profileOrbitGifts(candidates, wornGiftId: nil, limit: 6) == ["local-pepe", "local-cap"])
assert(profileOrbitGifts(candidates, wornGiftId: 10, limit: 6) == ["local-cap"])
assert(profileOrbitGifts(candidates, wornGiftId: nil, limit: 1) == ["local-pepe"])
print("PASS actual profile display bridge and native orbit rules: local gifts, scope, hidden/history filtering, server immutability, balances, live edits, pins and worn exclusion")
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--static-only", action="store_true")
    args = parser.parse_args()
    files = source_files(args.root)
    verify(files)
    mutations = [("data", "VisualGramLocalAppearance.shared.changes"), ("data", "targetPeerId: peerId"),
                 ("data", "data.availablePanes.append(.gifts)"), ("route", ".profileV2Enabled ?? true, botHasProfileWidget: false,"),
                 ("orbits", "giftsContext.state, worn"), ("header", "localGifts + (profileGifts?.currentState?.gifts ?? [])")]
    for name, token in mutations:
        broken = dict(files)
        broken[name] = broken[name].replace(token, "REMOVED_PROFILE_BRIDGE")
        try:
            verify(broken)
        except (AssertionError, ValueError):
            continue
        raise AssertionError("Missing regression boundary: " + token)
    swift = fixture(args.root, files)
    print("PASS shared native profile/settings sources and six negative regressions")
    if not args.static_only:
        with tempfile.TemporaryDirectory(prefix="duckgram-native-profile-") as temp:
            source = Path(temp) / "main.swift"
            binary = Path(temp) / "profile-data"
            source.write_text(swift, encoding="utf-8")
            subprocess.run(["xcrun", "swiftc", "-warnings-as-errors", str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
