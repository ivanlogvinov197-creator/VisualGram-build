"""Exercise the actual Swift upgrade transaction with lightweight engine types."""
from pathlib import Path
import subprocess
import tempfile


def source():
    root = Path(__file__).resolve().parents[1]
    appearance = (root / "native/VisualGramLocalAppearance.swift").read_text(encoding="utf-8")
    management = (root / "native/VisualGramGiftManagement.swift").read_text(encoding="utf-8")
    model = appearance[appearance.index("public struct VisualGramGift:"):appearance.index("    public func displayGift(")] + "}\n"
    reference = management[management.index("    static func isLocalReference("):management.index("    @discardableResult\n    func updateGift(")]
    trading = (root / "native/VisualGramGiftTrading.swift").read_text(encoding="utf-8")
    ledger = trading[trading.index("    static func recordStarsTransaction("):trading.index("    func localReference(messageId:")]
    return STUBS + model + STORE + reference + ledger + "}\n" + CHECKS


STUBS = r'''
import Foundation
final class VisualGramCloudSync {
    static let shared = VisualGramCloudSync()
    var enabled = false
    func observeProfile(accountId: Int64, peerId: Int64) {}
}
public final class VisualGramActivation {
    public static let shared = VisualGramActivation()
    public var hasAccess = true
    public var appearanceAuthorization: Bool?
    func authorizesAppearance() -> Bool { appearanceAuthorization ?? hasAccess }
    func appearanceStorageKey() -> Data? { authorizesAppearance() ? Data(repeating: 7, count: 32) : nil }
}
public typealias MessageTextEntity = Int
public struct StarsAmount: Codable, Equatable { let value: Int64; let nanos: Int32 }
public struct CurrencyAmount: Codable, Equatable { public enum Currency: Codable { case stars, ton }; let amount: StarsAmount; let currency: Currency }
public enum EnginePeer {
    public struct Id: Codable, Hashable {
        let value: Int64
        public init(_ value: Int64) { self.value = value }
        public func toInt64() -> Int64 { self.value }
    }
}
public enum EngineMessage {
    public struct Id: Hashable { let peerId: EnginePeer.Id; let namespace: Int32; let id: Int32 }
}
public enum StarGiftReference: Equatable, Hashable { case message(messageId: EngineMessage.Id) }
public enum StarGift: Codable, Equatable {
    public struct Gift: Codable, Equatable {
        public struct Availability: Codable, Equatable { var remains: Int32 = 100000; let total: Int32 }
        public struct PerUserLimit: Codable, Equatable { let total: Int32; let remains: Int32 }
        public struct Flags: OptionSet, Codable { public var rawValue: Int32; public init(rawValue: Int32) { self.rawValue = rawValue }; static let isAuction = Flags(rawValue: 8); static let requiresPremium = Flags(rawValue: 2) }
        let id: Int64; let title: String?; let availability: Availability?; let releasedBy: EnginePeer.Id?
        var price: Int64 = 15; var upgradeStars: Int64? = 5; var soldOut: Bool?; var flags: Flags = []; var perUserLimit: PerUserLimit?; var lockedUntilDate: Int32?
    }
    public struct UniqueGift: Codable, Equatable {
        public enum Owner: Codable, Equatable { case peerId(EnginePeer.Id) }
        public struct Availability: Codable, Equatable { let issued: Int32; let total: Int32 }
        public enum Attribute: Codable, Equatable {
            public enum AttributeType { case model, pattern, backdrop, originalInfo }
            case model(String, Int, Int32, Bool), pattern(Int), backdrop(Int), originalInfo(senderPeerId: EnginePeer.Id?, recipientPeerId: EnginePeer.Id?, date: Int32, text: String, entities: [MessageTextEntity]?)
            static func model(_ id: Int) -> Self { .model("Model", id, 1, false) }
            var attributeType: AttributeType {
                switch self { case .model: return .model; case .pattern: return .pattern; case .backdrop: return .backdrop; case .originalInfo: return .originalInfo }
            }
        }
        let id: Int64; let giftId: Int64; let title: String; let number: Int32; let slug: String
        let owner: Owner?; let attributes: [Attribute]; let availability: Availability
        let giftAddress: String?; let resellAmounts: [CurrencyAmount]?; let resellForTonOnly: Bool
        let releasedBy: EnginePeer.Id?; let valueAmount: Int64?; let valueCurrency: String?; let valueUsdAmount: Int64?
        public struct Flags: OptionSet, Codable { public let rawValue: Int32; public init(rawValue: Int32) { self.rawValue = rawValue }; public static let isThemeAvailable = Flags(rawValue: 1); public static let isBurned = Flags(rawValue: 2); public static let isOnchainSale = Flags(rawValue: 4); public static let isFixedSale = Flags(rawValue: 8); public static let isMySale = Flags(rawValue: 16) }
        let flags: Flags; let themePeerId: EnginePeer.Id?; let peerColor: Int?; let hostPeerId: EnginePeer.Id?
        let minOfferStars: Int64?; var minOfferNanotons: Int64? = nil; var feeBps: Int32? = nil; let craftChancePermille: Int32?
    }
    case generic(Gift), unique(UniqueGift)
}
public struct StarGiftUpgradePreview { let attributes: [StarGift.UniqueGift.Attribute] }
public enum ProfileGiftsContext {
    public struct Filters: OptionSet { public let rawValue: Int; public init(rawValue: Int) { self.rawValue = rawValue }; static let displayed = Filters(rawValue: 1); static let hidden = Filters(rawValue: 2); static let unlimited = Filters(rawValue: 4); static let limitedUpgradable = Filters(rawValue: 8); static let limitedNonUpgradable = Filters(rawValue: 16); static let unique = Filters(rawValue: 32) }
    public enum Sorting { case date, value }
    public struct State {
        public struct StarGift { let gift: SwiftGift; let reference: StarGiftReference?; let owner: EnginePeer.Id; var date: Int32 = 0; var savedToProfile = true; var pinnedToTop = false }
        var gifts: [StarGift] = []; var filteredGifts: [StarGift] = []; var count: Int32? = 0; var filter: Filters = [.displayed, .hidden]; var sorting: Sorting = .date
    }
}
public typealias SwiftGift = StarGift
public extension VisualGramGift {
    func profileGift(accountId: EnginePeer.Id, sender: EnginePeer?) -> ProfileGiftsContext.State.StarGift {
        return .init(gift: self.gift, reference: self.reference(accountId: accountId), owner: accountId, date: self.date, savedToProfile: self.savedToProfile ?? true, pinnedToTop: self.pinnedToTop ?? false)
    }
}
'''

STORE = r'''
public struct VisualGramAppearance: Codable {
    var gifts: [VisualGramGift] = []
    var stars: Int64? = 25
    var starsHistory: [VisualGramGift.StarsTransaction]?
}
public final class VisualGramLocalAppearance {
    var values: [Int64: VisualGramAppearance] = [:]
    func canManageLocalGift(accountId: EnginePeer.Id, reference: StarGiftReference?) -> Bool {
        guard case let .message(id) = reference, id.peerId == accountId else { return false }
        return localGift(accountId: accountId, reference: reference)?.isHistoryOnly != true
    }
    func appearance(accountId: EnginePeer.Id, targetPeerId: EnginePeer.Id? = nil) -> VisualGramAppearance { values[(targetPeerId ?? accountId).toInt64()] ?? VisualGramAppearance() }
    func update(accountId: EnginePeer.Id, targetPeerId: EnginePeer.Id, change: (inout VisualGramAppearance) -> Void) {
        var value = appearance(accountId: accountId, targetPeerId: targetPeerId)
        change(&value); values[targetPeerId.toInt64()] = value
    }
'''

CHECKS = r'''
let owner = EnginePeer.Id(10), viewer = EnginePeer.Id(20)
let store = VisualGramLocalAppearance()
var original = VisualGramGift(gift: .generic(.init(id: 42, title: "Sample Gift", availability: .init(total: 500), releasedBy: nil)), counterpartyId: 30, date: 100, text: "caption")
original.pinnedToTop = true; original.savedToProfile = true; original.collectionIds = [8]
store.values[10] = .init(gifts: [original])
let reference = original.reference(accountId: owner)
let attributes: [StarGift.UniqueGift.Attribute] = [.model(1), .model(2), .pattern(3), .pattern(4), .backdrop(5), .backdrop(6)]
assert(store.upgradeLocalGift(accountId: viewer, reference: reference, preview: .init(attributes: [.model(1)]), keepOriginalInfo: true) == nil, "incomplete preview upgraded")
assert(store.localGift(accountId: viewer, reference: reference)?.gift == original.gift)
assert(store.upgradeLocalGift(accountId: viewer, reference: reference, preview: .init(attributes: attributes), keepOriginalInfo: true) == nil, "non-owner upgraded")
store.values[10]?.stars = 24
assert(store.upgradeLocalGift(accountId: owner, reference: reference, preview: .init(attributes: attributes), keepOriginalInfo: true) == nil)
assert(store.values[10]?.stars == 24 && store.values[10]?.starsHistory == nil)
store.values[10]?.stars = 25
let result = store.upgradeLocalGift(accountId: owner, reference: reference, preview: .init(attributes: attributes), keepOriginalInfo: false)!
assert(result.owner == owner && result.reference == reference, "owner or stable reference changed")
let upgraded = store.localGift(accountId: viewer, reference: reference)!
assert(upgraded.identifier == original.identifier && upgraded.pinnedToTop == true && upgraded.collectionIds == [8] && upgraded.savedToProfile == true)
assert(upgraded.counterpartyId == 30 && upgraded.date == 100 && upgraded.text == "caption", "history metadata lost")
assert(upgraded.hidesOriginalInfo == true)
if case let .unique(unique) = upgraded.gift {
    assert(unique.owner == .peerId(owner) && unique.giftId == 42 && unique.number >= 1 && unique.number <= 500)
    assert(unique.attributes.count == 3 && unique.attributes.allSatisfy { attributes.contains($0) })
} else { assertionFailure("not upgraded") }
assert(store.appearance(accountId: viewer).gifts.isEmpty, "viewer identity received owner's gift")
assert(store.upgradeLocalGift(accountId: owner, reference: reference, preview: .init(attributes: attributes), keepOriginalInfo: true) == nil, "upgraded twice")
assert(store.values[10]?.stars == 0)
assert(store.values[10]?.starsHistory?.map { $0.amount } == [-25])
assert(store.values[10]?.starsHistory?.first?.title == "РЈР»СѓС‡С€РµРЅРёРµ РїРѕРґР°СЂРєР°")
let data = try JSONEncoder().encode(store.values)
store.values = try JSONDecoder().decode([Int64: VisualGramAppearance].self, from: data)
assert(store.localGift(accountId: viewer, reference: reference)?.gift == upgraded.gift, "upgrade lost after restart")
var combinations = Set<String>()
for _ in 0..<100 {
    store.values[10] = .init(gifts: [original])
    let random = store.upgradeLocalGift(accountId: owner, reference: reference, preview: .init(attributes: attributes), keepOriginalInfo: true)!
    if case let .unique(unique) = random.gift { combinations.insert(String(describing: unique.attributes)) }
}
assert(combinations.count > 1, "all random results identical")
original.direction = .sent; store.values[10] = .init(gifts: [original])
assert(store.upgradeLocalGift(accountId: viewer, reference: original.reference(accountId: owner), preview: .init(attributes: attributes), keepOriginalInfo: true) == nil, "outgoing gift upgraded in sender's profile")
print("PASS: random supported attributes, incomplete preview, owner, stable references, history, pins, collections, restart and single upgrade")
'''


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="visualgram-upgrade-") as folder:
        swift = Path(folder) / "UpgradeTests.swift"
        executable = Path(folder) / "upgrade-tests"
        swift.write_text(source(), encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", str(swift), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)

