"""Compile and execute the real Foundation merge on macOS, without an iOS build."""
from pathlib import Path
import subprocess,tempfile
ROOT=Path(__file__).resolve().parents[1]

def source():
    value=(ROOT/'native/VisualGramCloudSync.swift').read_text(encoding='utf-8')
    merge=value[value.index('enum VisualGramCloudMerge'):value.index('public final class VisualGramCloudSync')]
    return 'import Foundation\n'+merge+r''' 
func check(_ base: String, _ local: String, _ remote: String, _ expected: String) {
    func json(_ text: String) -> Any { try! JSONSerialization.jsonObject(with: Data(text.utf8)) }
    let actual=VisualGramCloudMerge.merge(base: json(base), local: json(local), remote: json(remote))
    assert(VisualGramCloudMerge.equal(actual,json(expected)), "three-way merge lost an edit")
}
check("{}", "{}", #"{"10":{"stars":5}}"#, #"{"10":{"stars":5}}"#)
check(#"{"10":{"stars":5,"premium":false}}"#, #"{"10":{"stars":8,"premium":false}}"#, #"{"10":{"stars":5,"premium":true}}"#, #"{"10":{"stars":8,"premium":true}}"#)
check(#"{"10":{"stars":5}}"#, #"{"10":{}}"#, #"{"10":{"stars":9}}"#, #"{"10":{}}"#)
check(#"{"10":{"stars":5}}"#, #"{"10":{"stars":5}}"#, "{}", "{}")
check(#"{"10":{"stars":5}}"#, #"{"10":{"stars":8}}"#, #"{"10":{"stars":9}}"#, #"{"10":{"stars":8}}"#)
check(#"{"gifts":[{"id":"a","x":1}]}"#, #"{"gifts":[{"id":"a","x":2}]}"#, #"{"gifts":[{"id":"a","x":1},{"id":"b","x":3}]}"#, #"{"gifts":[{"id":"a","x":2},{"id":"b","x":3}]}"#)
check(#"{"gifts":[{"id":"a"}]}"#, #"{"gifts":[]}"#, #"{"gifts":[{"id":"a"},{"id":"b"}]}"#, #"{"gifts":[{"id":"b"}]}"#)
check(#"{"10":{"stars":5}}"#, #"{"10":{"stars":7}}"#, #"{"10":{"stars":5},"20":{"stars":9}}"#, #"{"10":{"stars":7},"20":{"stars":9}}"#)
// Integer collection IDs are stable identities, not an array-wide conflict.
check(#"{"collections":[{"id":1,"title":"a"}]}"#, #"{"collections":[{"id":1,"title":"edited"}]}"#, #"{"collections":[{"id":1,"title":"a"},{"id":2,"title":"b"}]}"#, #"{"collections":[{"id":1,"title":"edited"},{"id":2,"title":"b"}]}"#)
check(#"{"collections":[{"id":1,"title":"a"}]}"#, #"{"collections":[]}"#, #"{"collections":[{"id":1,"title":"changed"},{"id":2,"title":"b"}]}"#, #"{"collections":[{"id":2,"title":"b"}]}"#)
// Hidden-message marker sets must retain deletions and concurrent additions.
check(#"{"hidden":["a"]}"#, #"{"hidden":["a","b"]}"#, #"{"hidden":["a","c"]}"#, #"{"hidden":["a","b","c"]}"#)
check(#"{"hidden":["a","b"]}"#, #"{"hidden":["b"]}"#, #"{"hidden":["a","b","c"]}"#, #"{"hidden":["b","c"]}"#)
// Preserve local ordering while retaining a new item from the other device.
check(#"{"order":["a","b"]}"#, #"{"order":["b","a"]}"#, #"{"order":["a","b","c"]}"#, #"{"order":["b","a","c"]}"#)
print("Cloud merge tests passed")
'''

def main():
    with tempfile.TemporaryDirectory() as folder:
        swift=Path(folder)/'CloudMergeTests.swift';swift.write_text(source(),encoding='utf-8')
        binary=Path(folder)/'CloudMergeTests'
        subprocess.run(['xcrun','swiftc',str(swift),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True)
if __name__=='__main__':main()
