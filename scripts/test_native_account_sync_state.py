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
    var failedPush=Set<Int64>()
    var failedGift=Set<Int64>()
    var publicProfiles:[String:Any]=[:]
    var publicFailures:[Int64:Int]=[:]
    var heldPublicIds=Set<Int64>()
    var heldPublic:[(Int64,()->Void)]=[]
    var failedDisable=Set<Int64>()
    var heldDisableIds=Set<Int64>()
    var heldDisable:[(Int64,()->Void)]=[]
    var syncDisabledOnce=Set<Int64>()
    var forbiddenOnce=Set<Int64>()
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
                if syncDisabledOnce.remove(id) != nil { completion(.failure(NSError(domain:"HTTP",code:403,userInfo:["VisualGramServerError":"sync_disabled"])));return }
                if forbiddenOnce.remove(id) != nil { completion(.failure(NSError(domain:"HTTP",code:403,userInfo:["VisualGramServerError":"device_revoked"])));return }
                if unauthorizedOnce.remove(id) != nil { completion(.failure(NSError(domain:"HTTP",code:401)));return }
                var result:[String:Any]=["revision":revisions[id] ?? 0,"deliveries":deliveries[id] ?? []]
                if let data=remote[id] { result["ciphertext"]=encrypt(data,id:id) }
                completion(.success(result))
            }
            if heldIds.contains(id) { held.append((id,response)) } else { response() }
        case "push":
            if failedPush.contains(id) { completion(.failure(NSError(domain:"HTTP",code:503)));return }
            if conflictOnce.remove(id) != nil { completion(.success(["conflict":true,"revision":revisions[id] ?? 0]));return }
            let next=(revisions[id] ?? 0)+1
            remote[id]=decrypt(body["ciphertext"] as! String,id:id);revisions[id]=next
            completion(.success(["revision":next]))
        case "public":
            let peers=body["accounts"] as? [Int64] ?? []
            let profiles=publicProfiles.filter { peers.contains(Int64($0.key) ?? 0) }
            let failure=publicFailures[id]
            let response={
                if let failure {
                    let info:[String:Any]? = failure == 403 ? ["VisualGramServerError":"sync_disabled"] : nil
                    completion(.failure(NSError(domain:"HTTP",code:failure,userInfo:info)))
                }
                else { completion(.success(["profiles":profiles])) }
            }
            if heldPublicIds.contains(id) { heldPublic.append((id,response)) } else { response() }
        case "disable":
            let response={ [self] in
                if failedDisable.contains(id) { completion(.failure(NSError(domain:"HTTP",code:503))) }
                else { completion(.success(["disabled":true])) }
            }
            if heldDisableIds.contains(id) { heldDisable.append((id,response)) } else { response() }
        case "gift":
            if failedGift.contains(id) { completion(.failure(NSError(domain:"HTTP",code:503))) }
            else { completion(.success(["ok":true])) }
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
// Public reads must not depend on a successful own snapshot upload.
let largeViewer:Int64=7500000123,largePeer:Int64=6300000321
api.publicProfiles[String(largePeer)]=["enabled":true,"premium":true,"gifts":[]]
api.failedPush.insert(largeViewer);register(largeViewer)
wait("large-ID own push failed") {count("push",largeViewer)>0}
let initialPublicCount=publicResults.count
sync.observeProfile(accountId:largeViewer,peerId:largePeer)
wait("public read proceeds after own push failure") {publicResults.count>initialPublicCount}
assert(publicResults.last?[String(largePeer)] as? [String:Any] != nil)
assert(count("public",largeViewer)==1 && api.remote[largeViewer]==nil)
sync.unregister(accountId:largeViewer)
// An undeliverable first outbox gift cannot block another user's profile.
let giftBlockedViewer=largeViewer+17
register(giftBlockedViewer)
wait("gift-blocked viewer ready") {count("push",giftBlockedViewer)>0}
api.failedGift.insert(giftBlockedViewer)
let blockedGiftId="693A602E-3AE2-4A65-B792-C070F4B2FD26"
sync.queueGift(accountId:giftBlockedViewer,recipient:largePeer,id:blockedGiftId,gift:["kind":"fixture"])
wait("outbox failure reached endpoint") {count("gift",giftBlockedViewer)>0}
let giftPublicCount=publicResults.count
sync.observeProfile(accountId:giftBlockedViewer,peerId:largePeer)
wait("public read proceeds despite unsent gift") {publicResults.count>giftPublicCount}
assert(!sent.contains(blockedGiftId))
assert((api.requests.last{$0.path=="public" && $0.id==giftBlockedViewer}!.body["accounts"] as? [Int64])==[largePeer])
sync.unregister(accountId:giftBlockedViewer)
// Failure retries are throttled even when manual sync and observations repeat.
register(160);wait("public retry test ready") {count("push",160)>0}
api.publicFailures[160]=503
sync.observeProfile(accountId:160,peerId:largePeer)
wait("first public read failed") {count("public",160)==1}
for _ in 0..<20 {sync.observeProfile(accountId:160,peerId:largePeer);sync.synchronize(force:true)}
RunLoop.main.run(until:Date().addingTimeInterval(0.2))
assert(count("public",160)==1,"public failure busy-looped despite backoff")
sync.unregister(accountId:160)
// A public 401 invalidates only that account and requests fresh proof on retry.
register(165);wait("public 401 viewer ready") {count("push",165)>0}
api.publicFailures[165]=401
sync.observeProfile(accountId:165,peerId:largePeer)
wait("public 401 occurred") {count("public",165)==1}
sync.synchronize(force:true)
wait("public 401 reauthenticated viewer") {proofs[165]==2 && count("push",165)>1}
sync.unregister(accountId:165)
// Off/on invalidates an old public response even when enabled again at arrival.
register(170);wait("public opt-out viewer ready") {count("push",170)>0}
api.heldPublicIds.insert(170)
sync.observeProfile(accountId:170,peerId:largePeer)
wait("public response held") {api.heldPublic.contains{$0.0==170}}
let oldPublic=api.heldPublic.removeFirst().1
let beforeOptOut=publicResults.count
sync.enabled=false;sync.enabled=true
wait("public read restarted after opt-in") {api.heldPublic.contains{$0.0==170}}
oldPublic()
assert(publicResults.count==beforeOptOut,"pre-opt-out public response was applied after opt-in")
for (_,done) in api.heldPublic {done()};api.heldPublic=[]
assert(publicResults.count==beforeOptOut+1)
sync.unregister(accountId:170)
// Logging out also prevents a late public response from installing any profile.
register(180);wait("public logout viewer ready") {count("push",180)>0}
api.heldPublicIds.insert(180)
sync.observeProfile(accountId:180,peerId:largePeer)
wait("logout public response held") {api.heldPublic.contains{$0.0==180}}
let beforeLogout=publicResults.count
sync.unregister(accountId:180)
for (_,done) in api.heldPublic {done()};api.heldPublic=[]
assert(publicResults.count==beforeLogout)
// Coalescing and the pending set bound every lookup to at most 100 peers.
register(190);wait("public batch viewer ready") {count("push",190)>0}
for peer in Int64(1000)..<Int64(1130) {sync.observeProfile(accountId:190,peerId:peer)}
wait("bounded public batch delivered") {count("public",190)>0}
let batches=api.requests.filter{$0.path=="public" && $0.id==190}
assert(batches.count==1 && (batches[0].body["accounts"] as! [Int64]).count==100)
sync.unregister(accountId:190)
// Re-enable waits for an in-flight opt-out before obtaining fresh proof.
register(200);wait("disable race viewer ready") {count("push",200)>0}
api.heldDisableIds.insert(200)
sync.enabled=false
wait("disable in flight") {api.heldDisable.contains{$0.0==200}}
sync.enabled=true
RunLoop.main.run(until:Date().addingTimeInterval(0.05))
assert(proofs[200]==1,"reauthentication raced an old pending disable")
for (_,done) in api.heldDisable {done()};api.heldDisable=[]
wait("reauthentication follows disable completion") {proofs[200]==2 && count("push",200)>1}
sync.unregister(accountId:200)
// A failed opt-out cannot leave the re-enabled account on a stale token.
register(210);wait("failed disable viewer ready") {count("push",210)>0}
api.failedDisable.insert(210)
sync.enabled=false
assert(count("disable",210)==1)
sync.enabled=true
wait("fresh proof after failed disable") {proofs[210]==2 && count("push",210)>1}
sync.unregister(accountId:210)
// Durable opt-out retries survive account recreation without authenticating while off.
register(220);wait("durable opt-out viewer ready") {count("push",220)>0}
api.failedDisable.insert(220);sync.enabled=false
assert(count("disable",220)==1)
sync.unregister(accountId:220);register(220)
wait("stored device token retried opt-out") {count("disable",220)==2}
assert(proofs[220]==1)
api.failedDisable.remove(220);sync.synchronize(force:true)
assert(count("disable",220)==3)
sync.enabled=true
wait("explicit opt-in authenticates after durable opt-out") {proofs[220]==2 && count("push",220)>1}
sync.unregister(accountId:220)
// A late private401 while off must not discard the durable token needed to hide the profile.
register(225);wait("late401 opt-out viewer ready") {count("push",225)>0}
api.heldIds.insert(225);sync.synchronize(force:true)
wait("private pull held before opt-out") {api.held.contains{$0.0==225}}
sync.enabled=false;api.unauthorizedOnce.insert(225)
for (_,done) in api.held {done()};api.held=[]
wait("durable token retained after late401") {count("disable",225)==1}
assert(proofs[225]==1)
sync.enabled=true
wait("late401 opt-in obtains fresh proof") {proofs[225]==2}
api.heldIds.remove(225)
for (_,done) in api.held {done()};api.held=[]
sync.unregister(accountId:225)
// Recover only the specific server-disabled token condition, preserving other403 errors.
register(230);wait("public403 viewer ready") {count("push",230)>0}
api.publicFailures[230]=403;sync.observeProfile(accountId:230,peerId:largePeer)
wait("public sync_disabled403 received") {count("public",230)==1}
sync.synchronize(force:true)
wait("public403 obtains fresh proof") {proofs[230]==2 && count("push",230)>1}
sync.unregister(accountId:230)
api.syncDisabledOnce.insert(240);register(240)
wait("private sync_disabled403 received") {count("pull",240)==1}
sync.synchronize(force:true)
wait("private403 obtains fresh proof") {proofs[240]==2 && count("push",240)>0}
sync.unregister(accountId:240)
api.forbiddenOnce.insert(250);register(250)
wait("non-session403 received") {count("pull",250)==1}
sync.synchronize(force:true)
wait("non-session403 did not reset identity") {count("push",250)>0}
assert(proofs[250]==1)
sync.unregister(accountId:250)
// A delayed public401 from the previous token cannot erase a newly authenticated key.
register(270);wait("old public token viewer ready") {count("push",270)>0}
api.heldPublicIds.insert(270);api.publicFailures[270]=401
sync.observeProfile(accountId:270,peerId:largePeer)
wait("old public401 held") {api.heldPublic.contains{$0.0==270}}
let oldTokenReply=api.heldPublic.removeFirst().1
api.unauthorizedOnce.insert(270);sync.synchronize(force:true)
wait("old private token rejected") {count("pull",270)>1}
sync.synchronize(force:true)
wait("new authenticated key installed") {proofs[270]==2 && count("push",270)>1}
oldTokenReply();sync.synchronize(force:true)
wait("new key survives old public401") {count("push",270)>2}
assert(proofs[270]==2)
sync.unregister(accountId:270)
syncTestDefaults.removePersistentDomain(forName:suite)
print("PASS real cloud state machine: two accounts, reinstall restore, wrong ID, opt-out, logout, persistence failure, delivery backup-before-ack, CAS retry, 401 reauthentication and independent bounded public reads under push/gift failure, opt-out and logout")
'''

def main():
    with tempfile.TemporaryDirectory(prefix='duckgram-real-sync-state-') as folder:
        swift=Path(folder)/'CloudStateTests.swift';swift.write_text(source(),encoding='utf-8')
        binary=Path(folder)/'CloudStateTests'
        subprocess.run(['xcrun','swiftc',str(swift),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True,timeout=40)
if __name__=='__main__':main()
