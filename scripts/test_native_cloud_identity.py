"""Exercise production cloud callbacks with actual upstream Postbox PeerId encoding."""
from pathlib import Path
import subprocess,sys,tempfile
from test_native_account_sync import identity_source
ROOT=Path(__file__).resolve().parents[1]

def source(upstream):
    peer=(Path(upstream)/'submodules/Postbox/Sources/Peer.swift').read_text(encoding='utf-8')
    peer=peer[peer.index('public struct PeerId:'):peer.index('public protocol Peer:')]
    # Omit only the two unrelated buffer I/O methods, retaining the actual ID codec.
    a=peer.index('    public static func encodeArrayToBuffer(');b=peer.index('    public var description:',a);peer=peer[:a]+peer[b:]
    a=peer.index('    public func encodeToBuffer(');b=peer.index('    public static func <',a);peer=peer[:a]+peer[b:]
    native=(ROOT/'native/VisualGramLocalAppearance.swift').read_text(encoding='utf-8')
    cloud=(ROOT/'native/VisualGramCloudSync.swift').read_text(encoding='utf-8')
    merge=cloud[cloud.index('enum VisualGramCloudMerge {'):cloud.index('public final class VisualGramCloudSync {')]
    markers=[('export','        VisualGramCloudSync.shared.configure(export: { [weak self] account in\n','        }, install:', '(Int64) -> Data?'),
             ('install','        }, install: { [weak self] account, remote, expected in\n','        }, publish:', '(Int64, Data, Data) -> Bool'),
             ('receive','        }, receive: { [weak self] account, deliveries in\n','        }, installPublic:', '(Int64, [[String: Any]]) -> Bool'),
             ('installPublic','        }, installPublic: { [weak self] account, profiles in\n','        }, sent:', '(Int64, [String: Any]) -> Void'),
             ('sent','        }, sent: { [weak self] account, id in\n','        })', '(Int64, String) -> Void')]
    callbacks=[]
    params={'export':'account','install':'account, remote, expected','receive':'account, deliveries','installPublic':'account, profiles','sent':'account, id'}
    for name,start,end,kind in markers:
        a=native.index(start)+len(start);b=native.index(end,a)
        callbacks.append('    lazy var '+name+': '+kind+' = { [weak self] '+params[name]+' in\n'+native[a:b]+'    }\n')
    read=native[native.index('    public func appearance('):native.index('    public func update(accountId:')]
    return 'import Foundation\n'+peer+identity_source()+merge+HARNESS+'\n'.join(callbacks)+read+'}\n'+CHECKS

HARNESS=r"""
public enum EnginePeer { public typealias Id = PeerId }
public struct VisualGramGift: Codable, Equatable {
    enum Direction: String, Codable { case received, sent }
    var direction: Direction = .received
    var counterpartyId: Int64?
    var localIdentifier: String?
    var date: Int32 = 0
    var text = ""
    var isHistoryOnly: Bool?
    var savedToProfile: Bool?
    var identifier: String { localIdentifier ?? "fixture" }
}
public struct VisualGramAppearance: Codable, Equatable {
    var enabled = false
    var premium = false
    var gifts: [VisualGramGift] = []
    var cloudGiftOutbox: [VisualGramGift]?
    var cloudDeliveryIds: [String]?
}
final class VisualGramActivation {
    static let shared = VisualGramActivation()
    func authorizesAppearance() -> Bool { true }
}
final class VisualGramCloudSync {
    static let shared = VisualGramCloudSync()
    var enabled = true
    var observed: [(Int64,Int64)] = []
    var queued: [(Int64,Int64,String)] = []
    func observeProfile(accountId: Int64, peerId: Int64) { observed.append((accountId,peerId)) }
    func queueGift(accountId: Int64, recipient: Int64, id: String, gift: [String:Any]) { queued.append((accountId,recipient,id)) }
}
struct TestRevision { func set(_ value: Int32) {} }
enum Queue {
    case main
    static func mainQueue() -> Queue { .main }
    func async(_ action: () -> Void) { action() }
}
final class TestStore {
    let lock = NSLock()
    var values: [String:VisualGramAppearance] = [:]
    var cloudProfiles: [String:VisualGramAppearance] = [:]
    var cloudProfileTimes: [String:TimeInterval] = [:]
    var revisionValue: Int32 = 0
    let revision = TestRevision()
    var vaultKey: Data? = Data([1])
    var allowWrite = true
    var deliveryAccount: Int64?
    func writeProtectedValues(_ candidate: [String:VisualGramAppearance]) -> Bool { allowWrite }
    func cloudDeliveryObject(_ gift: VisualGramGift, account: Int64) -> [String:Any]? {
        deliveryAccount=account
        return ["gift":[:],"direction":"sent","date":gift.date,"text":gift.text,"counterpartyId":gift.counterpartyId ?? 0]
    }
    @discardableResult
    func updateValues(recordOperations: Bool, _ change: (inout [String:VisualGramAppearance]) -> Void) -> Bool {
        guard allowWrite else {return false}
        var candidate=values;change(&candidate);values=candidate;return true
    }
"""
CHECKS=r"""
func user(_ id: Int64) -> PeerId { PeerId(namespace: ._internalFromInt32Value(0),id: ._internalFromInt64Value(id)) }
let rawIds: [Int64] = [1,2100000001,4294967295,4294967296,6300000321,7500000123,(1 << 40)+17,(1 << 52)-1]
for raw in rawIds {
    let local=user(raw)
    assert(VisualGramCloudIdentity.accountId(localPeerId:local.toInt64())==raw)
    assert(VisualGramCloudIdentity.localPeerId(accountId:raw)==local.toInt64())
    assert(PeerId(VisualGramCloudIdentity.localPeerId(accountId:raw)!)==local)
    for ns in Int32(1)...Int32(7) {
        // SecretChat namespace uses signed Int32 IDs; a positive UInt32.max
        // is not a valid round-tripping PeerId in that namespace.
        let namespaceId: Int64 = ns == 3 ? 17 : raw
        let other=PeerId(namespace: ._internalFromInt32Value(ns),id: ._internalFromInt64Value(namespaceId))
        assert(VisualGramCloudIdentity.accountId(localPeerId:other.toInt64())==nil)
    }
}
for signedId in [Int64(Int32.min),Int64(-1),Int64(0),Int64(1),Int64(Int32.max)] {
    let secret=PeerId(namespace: ._internalFromInt32Value(3),id: ._internalFromInt64Value(signedId))
    let packed=secret.toInt64()
    assert(PeerId(packed)==secret)
    assert(VisualGramCloudIdentity.accountId(localPeerId:packed)==nil)
}
for invalid in [Int64(-1),Int64(0),Int64(1) << 52] { assert(VisualGramCloudIdentity.localPeerId(accountId:invalid)==nil) }
let rawA: Int64=7500000123,rawB: Int64=6300000321
let localA=user(rawA).toInt64(),localB=user(rawB).toInt64()
assert(localA != rawA && localB != rawB,"Regression must exercise real packed large IDs")
assert(VisualGramCloudIdentity.accountId(localPeerId:rawA)==nil,"Raw user ID must not be decoded as a packed peer")
let store=TestStore()
var own=VisualGramAppearance();own.enabled=true;own.premium=true
var outgoing=VisualGramGift();outgoing.direction = .sent;outgoing.counterpartyId=localB;outgoing.localIdentifier="54941C57-D6A3-4134-9865-18E63E8378DF"
own.cloudGiftOutbox=[outgoing];store.values[String(localA)]=own
var other=VisualGramAppearance();other.enabled=true;store.values[String(localB)]=other
let snapshot=store.export(rawA)!
let snapshotObject=try! JSONSerialization.jsonObject(with:snapshot) as! [String:Any]
assert((snapshotObject["own"] as! [String:Any])["premium"] as? Bool==true)
assert(VisualGramCloudSync.shared.queued.last!.0==rawA && VisualGramCloudSync.shared.queued.last!.1==rawB)
assert(store.deliveryAccount==localA)
var updated=own;updated.premium=false
let remote=try! JSONEncoder().encode(["own":updated])
store.allowWrite=false;assert(!store.install(rawA,remote,snapshot));assert(store.values[String(localA)]==own)
store.allowWrite=true;assert(store.install(rawA,remote,snapshot));assert(store.values[String(localA)]==updated)
assert(store.values[String(localB)]==other && store.values[String(rawA)]==nil)
_ = store.appearance(accountId:user(rawA),targetPeerId:user(rawB))
assert(VisualGramCloudSync.shared.observed.last!.0==rawA && VisualGramCloudSync.shared.observed.last!.1==rawB)
store.installPublic(rawA,[String(rawB):["enabled":true,"premium":true,"gifts":[]]])
assert(store.cloudProfiles[String(localB)]?.premium==true && store.cloudProfiles[String(rawB)]==nil)
assert(store.appearance(accountId:user(rawA),targetPeerId:user(rawB)).premium)
store.installPublic(rawA,[String(rawB):NSNull()]);assert(store.cloudProfiles[String(localB)]==nil)
let original=store.values[String(localA)]!
store.installPublic(rawA,[String(rawA):["enabled":true,"premium":true,"gifts":[]]])
assert(store.values[String(localA)]==original && store.cloudProfiles[String(localA)]==nil)
var gift=VisualGramGift();gift.localIdentifier="client-gift"
let giftObject=try! JSONSerialization.jsonObject(with:JSONEncoder().encode(gift))
let event=String(repeating:"a",count:64)
let delivery:[String:Any] = ["id":event,"client_id":"client-gift","sender":rawB,"recipient":rawA,"gift":giftObject]
assert(store.receive(rawA,[delivery]) && store.receive(rawA,[delivery]))
let received=store.values[String(localA)]!.gifts
assert(received.count==1 && received[0].counterpartyId==localB && received[0].localIdentifier==event)
assert(store.values[String(rawA)]==nil && store.values[String(localB)]==other)
store.sent(rawA,outgoing.identifier);assert(store.values[String(localA)]?.cloudGiftOutbox?.isEmpty==true)
print("PASS real Postbox PeerId boundaries, high-ID backup callbacks, public-profile cache, gift recipient/sender conversion and dedupe")
"""

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='duckgram-cloud-identity-') as folder:
        swift=Path(folder)/'CloudIdentityTests.swift';swift.write_text(source(sys.argv[1]),encoding='utf-8')
        binary=Path(folder)/'CloudIdentityTests'
        subprocess.run(['xcrun','swiftc','-swift-version','5','-warnings-as-errors',str(swift),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True)
