# Execute the actual cloud state machine with only its activation HTTP boundary replaced.
from pathlib import Path
import subprocess,tempfile
ROOT=Path(__file__).resolve().parents[1]

def source():
    cloud=(ROOT/'native/VisualGramCloudSync.swift').read_text(encoding='utf-8')
    old='private let defaults = UserDefaults.standard'
    assert cloud.count(old)==1
    cloud=cloud.replace(old,'private let defaults = syncTestDefaults')
    return HARNESS+cloud+CHECKS

HARNESS=r'''
import Foundation
import CryptoKit
let suite="DuckGram.sync-state.tests."+UUID().uuidString
let syncTestDefaults=UserDefaults(suiteName:suite)!
func encode(_ object: Any) -> Data { try! JSONSerialization.data(withJSONObject:object,options:[.sortedKeys]) }
func object(_ data: Data) -> [String:Any] { try! JSONSerialization.jsonObject(with:data) as! [String:Any] }
let syncKey=Data(repeating:7,count:32)
func encrypt(_ data: Data, id: Int64) -> String {
    try! AES.GCM.seal(data,using:SymmetricKey(data:syncKey),authenticating:Data("duckgram-account-v1:\(id)".utf8)).combined!.base64EncodedString()
}
func decrypt(_ value: String, id: Int64) -> Data {
    try! AES.GCM.open(AES.GCM.SealedBox(combined:Data(base64Encoded:value)!),using:SymmetricKey(data:syncKey),authenticating:Data("duckgram-account-v1:\(id)".utf8))
}
struct TestRequest { let path:String;let id:Int64;let body:[String:Any] }
final class VisualGramActivation {
    static let shared=VisualGramActivation()
    static let changed=Notification.Name("activation.tests.changed")
    var isForegroundForCloud=false
    var hasAccess=true
    var requests:[TestRequest]=[]
    var remote:[Int64:Data]=[:]
    var revisions:[Int64:Int64]=[:]
    var deliveries:[Int64:[[String:Any]]]=[:]
    var heldIds=Set<Int64>()
    var held:[(Int64,()->Void)]=[]
    var conflictOnce=Set<Int64>()
    var unauthorizedOnce=Set<Int64>()
    func refresh(_ completion:@escaping(String?)->Void) { completion(nil) }
    func cloudRequest(_ path:String,body:[String:Any],completion:@escaping(Result<[String:Any],Error>)->Void) {
        let short=String(path.split(separator:"/").last!)
        let id=Int64((body["account_token"] as? String ?? "").replacingOccurrences(of:"token-",with:"").trimmingCharacters(in:.whitespaces)) ?? Int64(body["init_data"] as? String ?? "") ?? 0
        requests.append(TestRequest(path:short,id:id,body:body))
        switch short {
        case "challenge":completion(.success(["nonce":"abcdefgh12345678"]))
        case "auth":completion(.success(["account_id":id,"account_token":"token-"+String(id)+String(repeating:" ",count:32),"key":syncKey.base64EncodedString()]))
        case "pull":
            // account tokens are opaque strings; fixture token IDs ignore trailing padding.
            let response={ [self] in
                if unauthorizedOnce.remove(id) != nil { completion(.failure(NSError(domain:"HTTP",code:401)));return }
                var result:[String:Any]=["revision":revisions[id] ?? 0,"deliveries":deliveries[id] ?? []]
                if let data=remote[id] { result["ciphertext"]=encrypt(data,id:id) }
                completion(.success(result))
            }
            if heldIds.contains(id) { held.append((id,response)) } else { response() }
        case "push":
            if conflictOnce.remove(id) != nil { completion(.success(["conflict":true,"revision":revisions[id] ?? 0]));return }
            let next=(revisions[id] ?? 0)+1
            remote[id]=decrypt(body["ciphertext"] as! String,id:id);revisions[id]=next
            completion(.success(["revision":next]))
        case "public":completion(.success(["profiles":[String:Any]()]))
        default:completion(.success(["ok":true]))
        }
    }
}
'''

CHECKS=r'''
let api=VisualGramActivation.shared
// Treat the fixture's opaque token as a fixed width decimal identifier.
// Route token parsing through trimmed whitespace without changing production code.
let sync=VisualGramCloudSync.shared
var snapshots:[Int64:Data]=[:]
var installed:[Int64:Int]=[:]
var failInstall=Set<Int64>()
var failReceive=Set<Int64>()
var received:[Int64:[String]] = [:]
var sent:[String] = []
var publicResults:[[String:Any]]=[]
var proofs:[Int64:Int]=[:]
var holdProof=Set<Int64>()
var heldProofs:[Int64:(String?)->Void]=[:]
func wait(_ label:String,_ predicate:()->Bool) {
    let deadline=Date().addingTimeInterval(3)
    while !predicate() && Date()<deadline { RunLoop.main.run(until:Date().addingTimeInterval(0.001)) }
    assert(predicate(),label)
}
func register(_ id:Int64,proof:Int64?=nil) {
    sync.register(accountId:id,authenticate:{ _,done in
        proofs[id,default:0]+=1
        if holdProof.contains(id) { heldProofs[id]=done } else {done(String(proof ?? id))}
    })
}
func count(_ path:String,_ id:Int64)->Int { api.requests.filter{$0.path==path && $0.id==id}.count }
sync.configure(export:{ snapshots[$0] ?? encode([String:Any]()) },install:{ id,data,expected in
    guard !failInstall.contains(id),VisualGramCloudMerge.equal(object(snapshots[id] ?? encode([String:Any]())),object(expected)) else {return false}
    snapshots[id]=data;installed[id,default:0]+=1;return true
},publish:{ id in ["enabled":true,"premium":id==10] },receive:{ id,deliveries in
    guard !failReceive.contains(id) else {return false}
    for row in deliveries { if let value=row["id"] as? String {received[id,default:[]].append(value)} }
    var profile=object(snapshots[id] ?? encode([String:Any]()))
    profile["received"]=received[id] ?? [];snapshots[id]=encode(profile);return true
},installPublic:{ _,profiles in publicResults.append(profiles) },sent:{ _,id in sent.append(id) })
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
api.remote[10]=encode(["own":["premium":true,"stars":500]])
api.revisions[10]=1
snapshots[20]=encode(["own":["premium":false,"stars":20]])
register(10);register(20)
api.isForegroundForCloud=true;sync.synchronize(force:true)
wait("automatic authentication of both accounts") {count("push",10)>0 && count("push",20)>0}
assert(proofs[10]==1 && proofs[20]==1)
assert((object(snapshots[10]!)["own"] as! [String:Any])["stars"] as? Int==500,"reinstall restore lost remote values")
assert((object(api.remote[20]!)["own"] as! [String:Any])["stars"] as? Int==20,"second account data crossed identities")
register(30,proof:31)
wait("wrong claimed identity settles") {count("auth",31)>0}
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
assert(count("pull",31)==0 && count("push",30)==0 && snapshots[30]==nil)
// Toggle off invalidates an already pending pull; its late response cannot install or push.
api.heldIds.insert(40);register(40)
wait("hold in-flight pull") {api.held.contains{$0.0==40}}
sync.enabled=false
for (_,done) in api.held {done()};api.held=[]
wait("disable reached authenticated account after pending pull settled") {count("disable",40)>0}
assert(count("push",40)==0 && snapshots[40]==nil,"late pull survived opt-out")
// Registration while disabled must make no Telegram auth or cloud auth requests.
register(50)
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
assert(proofs[50]==nil)
for id in [Int64(10),20,30,40,50] {sync.unregister(accountId:id)}
sync.enabled=true
// Logging out invalidates late callbacks and removes that account only.
api.heldIds.insert(60);register(60)
wait("hold logout pull") {api.held.contains{$0.0==60}}
sync.unregister(accountId:60)
for (_,done) in api.held {done()};api.held=[]
assert(count("push",60)==0 && snapshots[60]==nil)
// Storage failure cannot acknowledge delivery or publish a snapshot.
failInstall.insert(70);api.deliveries[70]=[["id":"a"]];register(70)
wait("failed install attempted") {count("pull",70)>0}
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
assert(count("push",70)==0 && count("ack",70)==0 && received[70]==nil)
sync.unregister(accountId:70)
// Successful delivery is included in encrypted backup before ack.
api.deliveries[80]=[["id":"delivery-one"]];register(80)
wait("received gift backed up before ack") {count("ack",80)>0}
assert(object(api.remote[80]!)["received"] as? [String]==["delivery-one"])
let routes=api.requests.filter{$0.id==80}.map{$0.path}
assert(routes.firstIndex(of:"push")! < routes.firstIndex(of:"ack")!)
sync.unregister(accountId:80)
// CAS conflicts are retried using a fresh pull, never acknowledged as success early.
api.conflictOnce.insert(90);register(90)
wait("CAS retry succeeded") {count("push",90)==2}
assert(count("pull",90)==2 && api.revisions[90]==1)
sync.unregister(accountId:90)
// A 401 invalidates the account token and requests new Telegram proof on retry.
api.unauthorizedOnce.insert(100);register(100)
wait("first unauthorized pull") {count("pull",100)>0}
sync.synchronize(force:true)
wait("reauthentication after 401") {count("push",100)>0}
assert(proofs[100]==2)
sync.unregister(accountId:100)
// Disabling during the Telegram proof callback must not leave the account busy forever.
holdProof.insert(120);register(120)
wait("hold Telegram proof") {heldProofs[120] != nil}
sync.enabled=false
heldProofs.removeValue(forKey:120)?("120")
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
assert(count("auth",120)==0 && count("push",120)==0)
holdProof.remove(120)
sync.enabled=true
wait("resume after disabled proof") {count("push",120)>0}
assert(proofs[120]==2)
sync.unregister(accountId:120)
// Missing public profiles are explicit tombstones, so old public caches can clear.
register(130)
wait("public test account authenticated") {count("push",130)>0}
sync.observeProfile(accountId:130,peerId:131)
RunLoop.main.run(until:Date().addingTimeInterval(0.01))
sync.synchronize(force:true)
wait("public profile tombstone delivered") {!publicResults.isEmpty}
assert(publicResults.last?["131"] is NSNull)
sync.unregister(accountId:130)
// Queued gifts are acknowledged locally only after the actual gift endpoint succeeds.
register(140)
wait("gift sender account authenticated") {count("push",140)>0}
let giftId="54941C57-D6A3-4134-9865-18E63E8378DF"
sync.queueGift(accountId:140,recipient:141,id:giftId,gift:["kind":"fixture"])
wait("queued gift sent") {sent.contains(giftId)}
assert(count("gift",140)==1)
assert((api.requests.first{$0.path=="gift" && $0.id==140}!.body["recipient"] as? Int64)==141)
sync.unregister(accountId:140)
syncTestDefaults.removePersistentDomain(forName:suite)
print("PASS real cloud state machine: two accounts, reinstall restore, wrong ID, opt-out, logout, persistence failure, delivery backup-before-ack, CAS retry and 401 reauthentication")
'''

def main():
    with tempfile.TemporaryDirectory(prefix='duckgram-real-sync-state-') as folder:
        swift=Path(folder)/'CloudStateTests.swift';swift.write_text(source(),encoding='utf-8')
        binary=Path(folder)/'CloudStateTests'
        subprocess.run(['xcrun','swiftc',str(swift),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True,timeout=40)
if __name__=='__main__':main()
