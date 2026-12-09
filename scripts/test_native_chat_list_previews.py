"""Exercise the installed missing-chat selection and pinning code on Mac."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def verify_unread_guards(legacy, native):
    for token in (
        "request -> Signal<(ChatListNodeViewUpdate, ChatListFilter?, Bool), NoError>",
        "return (update, listLocation.filter, request.unreadOnly)",
        "let ((update, filter, unreadOnly), localPreviews) = updateAndFilter",
        "includeLocalOnlyChats: (filter == nil || filter == .allChats) && location == .chatList(groupId: .root) && !isSideList && !unreadOnly)",
    ):
        if token not in legacy:
            raise AssertionError("legacy unread-only request boundary missing: " + token)
    if "includeLocalOnlyChats: (viewFilter == nil || viewFilter == .allChats) && location == .chatList(groupId: .root) && !isSideList && !request.unreadOnly)" not in native:
        raise AssertionError("native unread-only request boundary missing")


def unread_guard_test(root):
    legacy = (root / "submodules/ChatListUI/Sources/Node/ChatListNode.swift").read_text(encoding="utf-8")
    native = (root / "submodules/TelegramUI/Components/ChatList/ChatListV2Screen/Sources/ChatListV2PageData.swift").read_text(encoding="utf-8")
    verify_unread_guards(legacy, native)
    for token in ("ChatListFilter?, Bool", "listLocation.filter, request.unreadOnly", "filter, unreadOnly", "&& !unreadOnly"):
        try:
            verify_unread_guards(legacy.replace(token, "REMOVED_UNREAD_GUARD", 1), native)
        except AssertionError:
            pass
        else:
            raise AssertionError("legacy unread regression escaped guard: " + token)
    try:
        verify_unread_guards(legacy, native.replace("&& !request.unreadOnly", "", 1))
    except AssertionError:
        pass
    else:
        raise AssertionError("native unread regression escaped guard")
    print("PASS immutable unread-only mode in both feeds; five negative mutations rejected")


def fixture(root):
    entries = (root / "submodules/ChatListUI/Sources/Node/ChatListNodeEntries.swift").read_text(encoding="utf-8")
    start = entries.index("public struct VisualGramChatListPreview {")
    preview = entries[start:entries.index("\npublic func chatListNodeEntriesForView(", start)]
    start = entries.index("    var visibleLocalOnlyChats:")
    selection = entries[start:entries.index("    var hasContacts = false", start)]
    return '''import Foundation
public struct EnginePeer { public typealias Id = Int; public struct Presence {} ; public let id: Id }
public struct EnginePeerReadCounters { public var count: Int }
public struct EngineMessage {
    public struct Index: Comparable {
        public let timestamp: Int
        public static func <(lhs: Self, rhs: Self) -> Bool { lhs.timestamp < rhs.timestamp }
    }
    public let index: Index
}
public struct EngineChatList {
    public enum Group { case root, archive }
    public struct Item {
        public struct Peer { let peerId: EnginePeer.Id }
        public enum Index: Comparable {
            public struct ChatList: Equatable { public var pinningIndex: UInt16?; public let messageIndex: EngineMessage.Index }
            case chatList(ChatList)
            case forum
            public static func <(lhs: Self, rhs: Self) -> Bool {
                guard case let .chatList(l) = lhs, case let .chatList(r) = rhs else { fatalError() }
                if l.pinningIndex != r.pinningIndex {
                    if let lp = l.pinningIndex, let rp = r.pinningIndex { return lp > rp }
                    return l.pinningIndex == nil
                }
                return l.messageIndex < r.messageIndex
            }
        }
        let renderedPeer: Peer
        let index: Index
    }
    struct AdditionalItem { let item: Item }
    let items: [Item]
    let additionalItems: [AdditionalItem] = []
    let hasEarlier: Bool
    let hasLater: Bool
}
struct ChatListNodeState {
    struct ItemId: Hashable { let peerId: Int; let threadId: Int? }
    var pendingRemovalItemIds: Set<ItemId> = []
    var pendingClearHistoryPeerIds: Set<ItemId> = []
}
''' + preview + '''
func selected(_ view: EngineChatList, _ previews: [Int: VisualGramChatListPreview], state: ChatListNodeState = .init()) -> [VisualGramChatListPreview] {
    let includeLocalOnlyChats = true
    let localPreviews = previews
''' + selection + '''
    return visibleLocalOnlyChats
}
func preview(_ id: Int, local: Int, server: Int? = nil, pin: UInt16? = nil, archived: Bool = false) -> VisualGramChatListPreview {
    return .init(peer: .init(id: id), message: .init(index: .init(timestamp: local)),
                 serverIndex: server.map { .chatList(.init(pinningIndex: pin, messageIndex: .init(timestamp: $0))) },
                 group: archived ? .archive : .root, readState: .init(count: 4), isMuted: true, presence: nil)
}
func item(_ id: Int, _ date: Int) -> EngineChatList.Item {
    return .init(renderedPeer: .init(peerId: id), index: .chatList(.init(pinningIndex: nil, messageIndex: .init(timestamp: date))))
}
let top = EngineChatList(items: [item(50, 500), item(51, 1000)], hasEarlier: true, hasLater: false)
let remote = preview(1, local: 1500, server: 10)
let rows = selected(top, [1: remote, 2: preview(2, local: 100, server: 200),
    3: preview(3, local: 1600, server: 10, archived: true), 50: preview(50, local: 1600, server: 500),
    4: preview(4, local: 400), 5: preview(5, local: 750), 6: preview(6, local: 1500, server: 50, pin: 2)])
assert(Set(rows.map { $0.peer.id }) == [1, 5, 6], "remote promotion/new chat/dedupe/archive/window rules")
assert(rows.first { $0.peer.id == 1 }?.readState?.count == 4 && rows.first { $0.peer.id == 1 }?.isMuted == true)
guard case let .chatList(pinned) = rows.first(where: { $0.peer.id == 6 })!.displayIndex else { fatalError() }
assert(pinned.pinningIndex == 2, "promoted remote chat must retain its pin")
let middle = EngineChatList(items: top.items, hasEarlier: true, hasLater: true)
assert(selected(middle, [6: preview(6, local: 1500, server: 50, pin: 2), 1: remote]).isEmpty,
       "promoted/pinned chats must not reappear outside their window")
var state = ChatListNodeState()
state.pendingClearHistoryPeerIds.insert(.init(peerId: 1, threadId: nil))
assert(selected(top, [1: remote], state: state).isEmpty)
state.pendingClearHistoryPeerIds.removeAll()
state.pendingRemovalItemIds.insert(.init(peerId: 1, threadId: nil))
assert(selected(top, [1: remote], state: state).isEmpty)
print("PASS actual installed preview selection: old remote chat promotion, pins, read/mute metadata, bounds, archive, dedupe, pending removal/clear")
'''


def header_status_fixture(root):
    paths = [root / "submodules/TelegramUI/Components/ChatList/ChatListV2Screen/Sources/ChatListV2HeaderModel.swift",
             root / "submodules/ChatListUI/Sources/ChatListController.swift"]
    bodies=[]
    marker="            |> map { peer, _ -> NetworkStatusTitle.Status? in\n"
    for path in paths:
        text=path.read_text(encoding="utf-8")
        start=text.index(marker)+len(marker)
        end=text.index("            }\n            |> distinctUntilChanged",start)
        prefix=text[text.rfind("        let peerStatus:",0,start):start]
        if "combineLatest(context.engine.data.subscribe(" not in prefix or "VisualGramLocalAppearance.shared.changes)" not in prefix:
            raise AssertionError("Chat header must react to both Telegram and local status changes: "+path.name)
        bodies.append(text[start:end])
    if bodies[0]!=bodies[1]:raise AssertionError("Native and legacy chat headers disagree on own visual status")
    return r"""import Foundation
struct PeerEmojiStatus: Equatable {
    enum Content: Equatable { case emoji(Int64), collectible(Int64) }
    let content: Content
    let expirationDate: Int32?
}
struct User { let emojiStatus: PeerEmojiStatus?; let isPremium: Bool }
enum EnginePeer { case user(User), other }
struct NetworkStatusTitle { enum Status: Equatable { case emoji(PeerEmojiStatus), premium } }
struct Appearance { var enabled=false; var overridesEmojiStatus=false; var emojiStatus: PeerEmojiStatus? }
final class VisualGramLocalAppearance {
    static let shared=VisualGramLocalAppearance()
    var value=Appearance()
    func appearance(accountId: Int) -> Appearance { value }
}
struct Account { let peerId=1 }
struct Context { let account=Account() }
func selected(_ peer: EnginePeer?, _ appearance: Appearance) -> NetworkStatusTitle.Status? {
    VisualGramLocalAppearance.shared.value=appearance
    let context=Context()
"""+bodies[0]+r"""
}
let serverStatus=PeerEmojiStatus(content:.emoji(1),expirationDate:nil)
let localStatus=PeerEmojiStatus(content:.emoji(2),expirationDate:nil)
let collectible=PeerEmojiStatus(content:.collectible(3),expirationDate:nil)
let server=EnginePeer.user(User(emojiStatus:serverStatus,isPremium:true))
var local=Appearance()
assert(selected(server,local) == .emoji(serverStatus))
local.enabled=true
assert(selected(server,local) == .emoji(serverStatus))
local.overridesEmojiStatus=true;local.emojiStatus=localStatus
assert(selected(server,local) == .emoji(localStatus))
local.emojiStatus=collectible
assert(selected(server,local) == .emoji(collectible))
local.emojiStatus=nil
assert(selected(server,local)==nil,"Cleared visual status must not fall back to real emoji or Premium")
let premium=EnginePeer.user(User(emojiStatus:nil,isPremium:true))
assert(selected(premium,local)==nil)
local.emojiStatus=PeerEmojiStatus(content:.emoji(9),expirationDate:Int32(Date().timeIntervalSince1970)-1)
assert(selected(server,local)==nil,"Expired visual status must remain cleared")
local.enabled=false
assert(selected(server,local) == .emoji(serverStatus))
assert(selected(premium,local) == .premium)
assert(selected(.other,local)==nil)
assert(selected(nil,local)==nil)
print("PASS native+legacy chat header visual emoji/NFT/clear/expiry, stock fallback and reactive source wiring")
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    unread_guard_test(args.root)
    with tempfile.TemporaryDirectory(prefix="duckgram-chat-list-previews-") as folder:
        source = Path(folder) / "main.swift"
        binary = Path(folder) / "preview-selection"
        source.write_text(fixture(args.root), encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-warnings-as-errors", str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
        status_source = Path(folder) / "header-status.swift"
        status_binary = Path(folder) / "header-status"
        status_source.write_text(header_status_fixture(args.root), encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-warnings-as-errors", str(status_source), "-o", str(status_binary)], check=True)
        subprocess.run([str(status_binary)], check=True)
