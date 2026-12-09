# Compile URL proof extraction and verify per-account lifecycle wiring on macOS.
from pathlib import Path
import subprocess,tempfile,sys
ROOT=Path(__file__).resolve().parents[1]

def identity_source():
    value=(ROOT/'native/VisualGramCloudSync.swift').read_text(encoding='utf-8')
    return value[value.index('public enum VisualGramCloudIdentity {'):value.index('// Three-way merge:')]

def source():
    value=(ROOT/'native/VisualGramAccountSync.swift').read_text(encoding='utf-8')
    helper=value[value.index('enum VisualGramWebAppProof {'):value.index('/// One authenticated Telegram session')]
    return 'import Foundation\n'+helper+r'''
func url(_ proof: String, host: String = "pay.duckgram.shop", path: String = "/sync-auth") -> String {
    var fragment=URLComponents();fragment.queryItems=[URLQueryItem(name:"tgWebAppData",value:proof), URLQueryItem(name:"tgWebAppVersion",value:"9.0")]
    return "https://"+host+path+"#"+fragment.percentEncodedQuery!
}
let proof="auth_date=1796800000&start_param=abc_def-123&user=%7B%22id%22%3A123%7D&hash=abc%2Bdef"
assert(VisualGramWebAppProof.extract(from:url(proof))==proof)
assert(VisualGramWebAppProof.extract(from:url(proof),expectedNonce:"abc_def-123")==proof)
assert(VisualGramWebAppProof.extract(from:url(proof),expectedNonce:"different")==nil)
assert(VisualGramWebAppProof.extract(from:url("auth_date=1796800000&user=%7B%22id%22%3A123%7D&hash=signed"),expectedNonce:"abc_def-123")==nil)
assert(VisualGramWebAppProof.extract(from:url(proof+"&start_param=abc_def-123"),expectedNonce:"abc_def-123")==nil)
assert(VisualGramWebAppProof.extract(from:url(proof+"&start_param=different"),expectedNonce:"abc_def-123")==nil)
assert(VisualGramWebAppProof.extract(from:url("a+b%20c&hash=xyz"))=="a+b%20c&hash=xyz")
assert(VisualGramWebAppProof.extract(from:url(""))==nil)
assert(VisualGramWebAppProof.extract(from:url(proof,host:"other.example"))==nil)
assert(VisualGramWebAppProof.extract(from:url(proof,path:"/other"))==nil)
assert(VisualGramWebAppProof.extract(from:url(proof).replacingOccurrences(of:"https://",with:"http://"))==nil)
assert(VisualGramWebAppProof.extract(from:url(proof).replacingOccurrences(of:"https://",with:"https://user@"))==nil)
assert(VisualGramWebAppProof.extract(from:"https://pay.duckgram.shop:1234/sync-auth#tgWebAppData=abc")==nil)
assert(VisualGramWebAppProof.extract(from:"https://pay.duckgram.shop/sync-auth#tgWebAppData=abc&tgWebAppData=def")==nil)
assert(VisualGramWebAppProof.extract(from:"https://pay.duckgram.shop/sync-auth?tgWebAppData=abc")==nil)
assert(VisualGramWebAppProof.extract(from:url(String(repeating:"x",count:32769)))==nil)
assert(VisualGramWebAppProof.extract(from:"https://pay.duckgram.shop/sync-auth#tgWebAppVersion=9.0")==nil)
print("PASS Telegram-signed Mini App proof URL decoding, duplicate fields, origin and size guards")
'''

def verify(root):
    account=(Path(root)/'submodules/TelegramUI/Sources/AccountContext.swift').read_text(encoding='utf-8')
    for token in ['private var visualGramAccountSync: VisualGramAccountSync?', 'self.visualGramAccountSync = VisualGramAccountSync(context: self)', 'self.visualGramAccountSync?.stop()']:
        assert account.count(token)==1, token
    bridge=(ROOT/'native/VisualGramAccountSync.swift').read_text(encoding='utf-8')
    assert 'VisualGramCloudIdentity.accountId(localPeerId: context.account.peerId.toInt64())' in bridge
    assert 'self.accountId = accountId' in bridge
    assert 'register(accountId: self.accountId, authenticate:' in bridge
    assert 'unregister(accountId: self.accountId)' in bridge
    assert 'context.engine.messages.requestMainWebView(' in bridge
    assert 'source: .inline(startParam: nonce)' in bridge and 'let generation = self.generation' in bridge
    assert 'extract(from: response.url, expectedNonce: nonce)' in bridge
    assert 'context.engine.messages.requestWebView(' not in bridge
    print('PASS every real AccountContext registers proof provider and unregisters on destruction')

if __name__=='__main__':
    if len(sys.argv)>1:verify(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix='duckgram-account-proof-') as folder:
        swift=Path(folder)/'WebAppProofTests.swift';swift.write_text(source(),encoding='utf-8')
        binary=Path(folder)/'WebAppProofTests'
        subprocess.run(['xcrun','swiftc',str(swift),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True)
