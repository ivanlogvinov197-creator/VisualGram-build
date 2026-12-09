import Foundation
import CryptoKit

/// Cloud APIs use Telegram user IDs; local storage uses Postbox's packed PeerId.
public enum VisualGramCloudIdentity {
    public static func accountId(localPeerId: Int64) -> Int64? {
        guard localPeerId > 0 else { return nil }
        let packed = UInt64(localPeerId)
        guard ((packed >> 32) & 7) == 0 else { return nil }
        let raw = (packed & 0xffff_ffff) | ((packed >> 35) << 32)
        guard raw > 0, raw < (1 << 52) else { return nil }
        return Int64(raw)
    }
    public static func localPeerId(accountId: Int64) -> Int64? {
        guard accountId > 0, accountId < (1 << 52) else { return nil }
        let raw = UInt64(accountId)
        return Int64((raw & 0xffff_ffff) | ((raw >> 32) << 35))
    }
}

// Three-way merge: unchanged local fields accept the server; local edits/deletions
// win concurrent edits. Stable-id arrays merge item by item, keeping remote additions.
enum VisualGramCloudMerge {
    static func equal(_ a: Any?, _ b: Any?) -> Bool {
        switch (a, b) { case (nil, nil): return true; case (nil, _), (_, nil): return false; default: return NSDictionary(dictionary: ["value": a!]).isEqual(to: ["value": b!]) }
    }
    static func merge(base: Any?, local: Any?, remote: Any?) -> Any? {
        if equal(local, base) { return remote }
        if equal(remote, base) || equal(local, remote) { return local }
        guard let local else { return nil }
        if let l = local as? [String: Any], let r = remote as? [String: Any] {
            let b = base as? [String: Any] ?? [:]
            var result: [String: Any] = [:]
            for key in Set(l.keys).union(r.keys).union(b.keys) {
                result[key] = merge(base: b[key], local: l[key], remote: r[key])
            }
            return result
        }
        func indexed(_ value: Any?) -> (keys: [String], values: [String: Any])? {
            guard let array = value as? [[String: Any]] else { return nil }
            var keys: [String] = []; var values: [String: Any] = [:]
            for item in array {
                let id: String?
                if let value = item["localIdentifier"] as? String { id = "local:" + value }
                else if let value = item["id"] as? String { id = "id:" + value }
                else if let value = item["id"] as? NSNumber { id = "number:" + value.stringValue }
                else if let value = item["name"] as? String { id = "name:" + value }
                else { id = nil }
                guard let id, values[id] == nil else { return nil }
                keys.append(id); values[id] = item
            }
            return (keys, values)
        }
        if let l = indexed(local), let r = indexed(remote), let b = indexed(base ?? [[String: Any]]()) {
            var keys = l.keys
            for key in r.keys where !keys.contains(key) { keys.append(key) }
            return keys.compactMap { merge(base: b.values[$0], local: l.values[$0], remote: r.values[$0]) }
        }
        // Scalar arrays include persisted Set<String> hide markers and ordered IDs.
        // Keep local order, merge remote additions, and retain either side's deletions.
        func scalarIndex(_ value: Any?) -> (keys: [String], values: [String: Any])? {
            guard let array = value as? [Any] else { return nil }
            var keys: [String] = []; var values: [String: Any] = [:]
            for item in array {
                guard item is String || item is NSNumber,
                      let encoded = try? JSONSerialization.data(withJSONObject: [item], options: [.sortedKeys]),
                      let key = String(data: encoded, encoding: .utf8), values[key] == nil else { return nil }
                keys.append(key); values[key] = item
            }
            return (keys, values)
        }
        if let l = scalarIndex(local), let r = scalarIndex(remote), let b = scalarIndex(base ?? [Any]()) {
            var keys = l.keys
            for key in r.keys where !keys.contains(key) { keys.append(key) }
            return keys.compactMap { merge(base: b.values[$0], local: l.values[$0], remote: r.values[$0]) }
        }
        return local
    }
}

public final class VisualGramCloudSync {
    public static let shared = VisualGramCloudSync()
    public static let changed = Notification.Name("DuckGram.accountSync.changed.v1")
    public typealias Authenticator = (String, @escaping (String?) -> Void) -> Void
    private final class Account {
        let authenticate: Authenticator
        var token: String?
        var key: Data?
        var busy = false
        var nextAttempt: TimeInterval = 0
        var generation = 0
        var pendingProfiles = Set<Int64>()
        var publicBusy = false
        var publicNextAttempt: TimeInterval = 0
        var publicGeneration = 0
        var publicWorkTicket = 0
        var publicWork: DispatchWorkItem?
        var disabling = false
        init(authenticate: @escaping Authenticator) { self.authenticate = authenticate }
    }
    private var accounts: [Int64: Account] = [:]
    private var export: ((Int64) -> Data?)?
    private var install: ((Int64, Data, Data) -> Bool)?
    private var publish: ((Int64) -> [String: Any]?)?
    private var receive: ((Int64, [[String: Any]]) -> Bool)?
    private var sent: ((Int64, String) -> Void)?
    private var installPublic: ((Int64, [String: Any]) -> Void)?
    private var observers: [NSObjectProtocol] = []
    private var timer: Timer?
    private var pendingSave: DispatchWorkItem?
    private let defaults = UserDefaults.standard
    private var message = "Оформление сохраняется автоматически для каждого Telegram-аккаунта."
    private var outgoing: [Int64: [[String: Any]]] = [:]
    public var statusText: String { self.message }
    public var enabled: Bool {
        get { self.defaults.object(forKey: "DuckGram.accountSync.enabled.v1") as? Bool ?? true }
        set {
            guard Thread.isMainThread else { DispatchQueue.main.async { self.enabled = newValue }; return }
            let wasEnabled = self.enabled
            self.defaults.set(newValue, forKey: "DuckGram.accountSync.enabled.v1")
            self.pendingSave?.cancel()
            self.message = newValue ? "Синхронизация включена." : "Синхронизация выключена. Данные на устройстве сохранены."
            for (id, account) in self.accounts {
                account.disabling = !newValue
                account.publicGeneration &+= 1
                account.publicBusy = false
                account.publicWork?.cancel(); account.publicWork = nil
                if newValue {
                    account.publicNextAttempt = 0
                    if !wasEnabled { account.token = nil; account.key = nil }
                } else if account.token == nil {
                    // Retain an old device-bound token solely for retrying server opt-out.
                    account.token = self.defaults.string(forKey: "DuckGram.accountSync.deviceToken.v1.\(id)")
                }
            }
            self.notify(); self.synchronize(force: true)
        }
    }
    private init() {
        // Retire the old analytics queue without sending any of it.
        self.defaults.removeObject(forKey: "DuckGram.analytics.queue.v1")
        self.defaults.removeObject(forKey: "DuckGram.analytics.enabled.v1")
    }
    private func notify() { NotificationCenter.default.post(name: Self.changed, object: nil) }
    func configure(export: @escaping (Int64) -> Data?, install: @escaping (Int64, Data, Data) -> Bool,
                   publish: @escaping (Int64) -> [String: Any]?, receive: @escaping (Int64, [[String: Any]]) -> Bool,
                   installPublic: @escaping (Int64, [String: Any]) -> Void, sent: @escaping (Int64, String) -> Void) {
        DispatchQueue.main.async { [self] in
            guard self.export == nil else { return }
            self.export = export; self.install = install; self.publish = publish; self.receive = receive; self.installPublic = installPublic; self.sent = sent
            for name in [VisualGramActivation.changed, Notification.Name("VisualGramAppearanceSaved.v1")] {
                self.observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                    guard let self else { return }
                    self.pendingSave?.cancel()
                    let work = DispatchWorkItem { [weak self] in self?.synchronize(force: true) }
                    self.pendingSave = work; DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: work)
                })
            }
            self.timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.synchronize() }
            self.synchronize(force: true)
        }
    }
    public func register(accountId: Int64, authenticate: @escaping Authenticator) {
        if !Thread.isMainThread { DispatchQueue.main.async { self.register(accountId: accountId, authenticate: authenticate) }; return }
        guard accountId > 0 else { return }
        self.accounts[accountId]?.publicWork?.cancel()
        self.accounts[accountId]?.generation &+= 1
        let account = Account(authenticate: authenticate)
        if !self.enabled {
            account.token = self.defaults.string(forKey: "DuckGram.accountSync.deviceToken.v1.\(accountId)")
            account.disabling = account.token != nil
        }
        self.accounts[accountId] = account
        self.synchronize(force: true)
    }
    public func unregister(accountId: Int64) {
        if !Thread.isMainThread { DispatchQueue.main.async { self.unregister(accountId: accountId) }; return }
        self.accounts[accountId]?.publicWork?.cancel()
        self.accounts[accountId]?.generation &+= 1; self.accounts.removeValue(forKey: accountId)
        self.outgoing.removeValue(forKey: accountId)
    }
    public func observeProfile(accountId: Int64, peerId: Int64) {
        DispatchQueue.main.async {
            guard self.enabled, peerId > 0, peerId != accountId, let account = self.accounts[accountId],
                  account.pendingProfiles.count < 100 || account.pendingProfiles.contains(peerId) else { return }
            account.pendingProfiles.insert(peerId)
            if account.token == nil { self.synchronize() }
            else { self.schedulePublicRead(accountId, account, after: 0.1) }
        }
    }
    func queueGift(accountId: Int64, recipient: Int64, id: String, gift: [String: Any]) {
        DispatchQueue.main.async {
            guard self.enabled, self.accounts[accountId] != nil, recipient > 0, recipient != accountId,
                  UUID(uuidString: id) != nil else { return }
            if self.outgoing[accountId]?.contains(where: { $0["id"] as? String == id }) == true { return }
            self.outgoing[accountId, default: []].append(["id": id, "recipient": recipient, "gift": gift])
            self.synchronize(force: true)
        }
    }
    public func synchronize(force: Bool = false) {
        if !Thread.isMainThread { DispatchQueue.main.async { self.synchronize(force: force) }; return }
        guard VisualGramActivation.shared.isForegroundForCloud else { return }
        for (id, account) in self.accounts {
            if self.enabled { self.readPublicProfiles(id, account) }
            guard !account.busy else { continue }
            if !self.enabled {
                if account.disabling && account.token == nil {
                    account.token = self.defaults.string(forKey: "DuckGram.accountSync.deviceToken.v1.\(id)")
                }
                guard account.disabling, let token = account.token else { continue }
                account.busy = true
                self.request(id, account, "disable", ["account_token": token]) { result in
                    account.busy = false
                    if case .success = result {
                        account.disabling = false; account.token = nil; account.key = nil
                        self.defaults.removeObject(forKey: "DuckGram.accountSync.deviceToken.v1.\(id)")
                    }
                    if self.enabled {
                        // Finish the old disable request before fresh auth can re-enable it.
                        account.token = nil; account.key = nil
                        self.synchronize(force: true)
                    }
                }
                continue
            }
            guard force || ProcessInfo.processInfo.systemUptime >= account.nextAttempt else { continue }
            account.busy = true; account.nextAttempt = ProcessInfo.processInfo.systemUptime + 20
            if account.token == nil { self.authenticate(id, account) } else { self.pull(id, account, retry: 0) }
        }
    }
    private func requiresReauthentication(_ error: Error) -> Bool {
        let error = error as NSError
        return error.code == 401 || (error.code == 403 && error.userInfo["VisualGramServerError"] as? String == "sync_disabled")
    }
    private func request(_ id: Int64, _ account: Account, _ path: String, _ body: [String: Any], completion: @escaping (Result<[String: Any], Error>) -> Void) {
        let generation = account.generation
        VisualGramActivation.shared.cloudRequest("/v2/cloud/account/" + path, body: body) { result in
            guard self.accounts[id] === account, account.generation == generation else { return }
            completion(result)
        }
    }
    private func authenticate(_ id: Int64, _ account: Account) {
        // A late public reply from an old token must not clear a newly authenticated key.
        account.publicGeneration &+= 1
        account.publicBusy = false
        account.publicWork?.cancel(); account.publicWork = nil
        self.request(id, account, "challenge", [:]) { result in
            guard self.enabled else { account.busy = false; self.synchronize(force: true); return }
            guard case let .success(object) = result, let nonce = object["nonce"] as? String else { self.finish(id, account, result: result); return }
            let generation = account.generation
            account.authenticate(nonce) { initData in
                DispatchQueue.main.async {
                    guard self.accounts[id] === account, generation == account.generation else { return }
                    guard self.enabled else { account.busy = false; self.synchronize(force: true); return }
                    guard let initData else { self.finish(id, account, error: "Telegram не подтвердил аккаунт. Синхронизация повторится автоматически."); return }
                    self.request(id, account, "auth", ["init_data": initData]) { result in
                        guard case let .success(object) = result else { self.finish(id, account, result: result); return }
                        guard (object["account_id"] as? NSNumber)?.int64Value == id,
                              let token = object["account_token"] as? String, token.count >= 32,
                              let encoded = object["key"] as? String, let key = Data(base64Encoded: encoded), key.count == 32 else {
                            self.finish(id, account, error: "Не удалось подтвердить принадлежность аккаунта."); return
                        }
                        account.token = token; account.key = key
                        // This token is also bound to the hardware-proved device on the server.
                        self.defaults.set(token, forKey: "DuckGram.accountSync.deviceToken.v1.\(id)")
                        if !self.enabled { account.busy = false; account.disabling = true; self.synchronize(force: true); return }
                        self.schedulePublicRead(id, account, after: 0)
                        VisualGramActivation.shared.refresh { error in
                            guard self.accounts[id] === account, generation == account.generation else { return }
                            if let error { self.finish(id, account, error: error) } else { self.pull(id, account, retry: 0) }
                        }
                    }
                }
            }
        }
    }
    private func seal(_ data: Data, key: Data, id: Int64) throws -> Data {
        guard let combined = try AES.GCM.seal(data, using: SymmetricKey(data: key), authenticating: Data("duckgram-account-v1:\(id)".utf8)).combined else { throw CocoaError(.coderInvalidValue) }; return combined
    }
    private func open(_ data: Data, key: Data, id: Int64) throws -> Data {
        try AES.GCM.open(AES.GCM.SealedBox(combined: data), using: SymmetricKey(data: key), authenticating: Data("duckgram-account-v1:\(id)".utf8))
    }
    private func pull(_ id: Int64, _ account: Account, retry: Int) {
        guard self.enabled, VisualGramActivation.shared.hasAccess, let token = account.token, let key = account.key else { account.busy = false; return }
        self.request(id, account, "pull", ["account_token": token]) { result in
            do {
                let object = try result.get()
                guard let revision = object["revision"] as? NSNumber, revision.int64Value >= 0 else { throw CocoaError(.coderInvalidValue) }
                guard let local = self.export?(id) else { self.finish(id, account, error: "Ожидаем доступ к защищённому хранилищу."); return }
                let remote: Data
                if revision.int64Value == 0 { remote = Data("{}".utf8) }
                else {
                    guard let encoded = object["ciphertext"] as? String, let encrypted = Data(base64Encoded: encoded) else { throw CocoaError(.coderInvalidValue) }
                    remote = try self.open(encrypted, key: key, id: id)
                }
                let baselineName = "DuckGram.accountSync.base.v1.\(id)"
                let base = try self.defaults.data(forKey: baselineName).map { try self.open($0, key: key, id: id) } ?? Data("{}".utf8)
                let b = try JSONSerialization.jsonObject(with: base), l = try JSONSerialization.jsonObject(with: local), r = try JSONSerialization.jsonObject(with: remote)
                guard let merged = VisualGramCloudMerge.merge(base: b, local: l, remote: r) as? [String: Any] else { throw CocoaError(.coderInvalidValue) }
                let mergedData = try JSONSerialization.data(withJSONObject: merged, options: [.sortedKeys])
                guard mergedData.count <= 8 * 1024 * 1024 - 28, self.enabled, self.install?(id, mergedData, local) == true else { self.finish(id, account, error: "Данные изменились во время синхронизации. Повторим позже."); return }
                if let deliveries = object["deliveries"] as? [[String: Any]], !deliveries.isEmpty {
                    guard self.receive?(id, deliveries) == true else { self.finish(id, account, error: "Не удалось сохранить полученный подарок. Повторим позже."); return }
                }
                guard let finalData = self.export?(id), finalData.count <= 8 * 1024 * 1024 - 28,
                      let appearance = self.publish?(id) else { self.finish(id, account, error: "Данные изменились во время синхронизации. Повторим позже."); return }
                let cipher = try self.seal(finalData, key: key, id: id)
                self.request(id, account, "push", ["account_token": token, "revision": revision, "ciphertext": cipher.base64EncodedString(), "appearance": appearance]) { result in
                    do {
                        let response = try result.get()
                        if response["conflict"] as? Bool == true {
                            if retry < 3 { self.pull(id, account, retry: retry + 1) } else { self.finish(id, account, error: "Другое устройство обновляет данные. Повторим позже.") }; return
                        }
                        guard (response["revision"] as? NSNumber)?.int64Value == revision.int64Value + 1 else { throw CocoaError(.coderInvalidValue) }
                        self.defaults.set(cipher, forKey: baselineName)
                        let ids = (object["deliveries"] as? [[String: Any]] ?? []).compactMap { $0["id"] as? String }
                        self.afterPush(id, account, token: token, ack: ids)
                    } catch {
                        if self.requiresReauthentication(error) { account.token = nil; account.key = nil }
                        self.finish(id, account, error: error.localizedDescription)
                    }
                }
            } catch {
                        if self.requiresReauthentication(error) { account.token = nil; account.key = nil }
                        self.finish(id, account, error: error.localizedDescription)
                    }
        }
    }
    private func afterPush(_ id: Int64, _ account: Account, token: String, ack: [String]) {
        if !ack.isEmpty {
            self.request(id, account, "ack", ["account_token": token, "ids": ack]) { result in
                guard case .success = result else { self.finish(id, account, result: result); return }
                self.sendNextGift(id, account, token: token)
            }
        } else { self.sendNextGift(id, account, token: token) }
    }
    private func sendNextGift(_ id: Int64, _ account: Account, token: String) {
        guard self.enabled else { account.busy = false; self.synchronize(force: true); return }
        if var gift = self.outgoing[id]?.first {
            gift["account_token"] = token
            self.request(id, account, "gift", gift) { result in
                guard case .success = result else { self.finish(id, account, result: result); return }
                if let sentId = self.outgoing[id]?.first?["id"] as? String { self.sent?(id, sentId) }
                self.outgoing[id]?.removeFirst(); self.sendNextGift(id, account, token: token)
            }; return
        }
        self.finish(id, account)
    }
    private func schedulePublicRead(_ id: Int64, _ account: Account, after delay: TimeInterval) {
        guard self.enabled, !account.pendingProfiles.isEmpty, account.publicWork == nil else { return }
        let generation = account.generation, publicGeneration = account.publicGeneration
        account.publicWorkTicket &+= 1
        let ticket = account.publicWorkTicket
        let work = DispatchWorkItem { [weak self, weak account] in
            guard let self, let account, self.accounts[id] === account,
                  account.generation == generation, account.publicGeneration == publicGeneration,
                  account.publicWorkTicket == ticket else { return }
            account.publicWork = nil
            guard self.enabled else { return }
            if account.token == nil { self.synchronize() }
            else { self.readPublicProfiles(id, account) }
        }
        account.publicWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + max(0, delay), execute: work)
    }
    private func readPublicProfiles(_ id: Int64, _ account: Account) {
        guard self.enabled, VisualGramActivation.shared.isForegroundForCloud,
              !account.publicBusy, !account.pendingProfiles.isEmpty, let token = account.token else { return }
        let now = ProcessInfo.processInfo.systemUptime
        guard now >= account.publicNextAttempt else {
            self.schedulePublicRead(id, account, after: account.publicNextAttempt - now)
            return
        }
        account.publicWork?.cancel(); account.publicWork = nil
        account.publicWorkTicket &+= 1
        let peers = Array(account.pendingProfiles.prefix(100))
        // Keep in-flight peers in the bounded set until success, including across opt-out.
        account.publicBusy = true
        account.publicNextAttempt = now + 1
        let publicGeneration = account.publicGeneration
        self.request(id, account, "public", ["account_token": token, "accounts": peers]) { result in
            guard account.publicGeneration == publicGeneration else { return }
            account.publicBusy = false
            guard self.enabled else { return }
            if case let .success(object) = result, var profiles = object["profiles"] as? [String: Any] {
                account.pendingProfiles.subtract(peers)
                for peer in peers where profiles[String(peer)] == nil { profiles[String(peer)] = NSNull() }
                self.installPublic?(id, profiles)
                if !account.pendingProfiles.isEmpty { self.schedulePublicRead(id, account, after: 1) }
            } else {
                account.publicNextAttempt = ProcessInfo.processInfo.systemUptime + 20
                if case let .failure(error) = result {
                    if self.requiresReauthentication(error) {
                        account.token = nil; account.key = nil
                        account.nextAttempt = max(account.nextAttempt, account.publicNextAttempt)
                    }
                    self.message = error.localizedDescription
                    self.notify()
                }
                self.schedulePublicRead(id, account, after: 20)
            }
        }
    }
    private func finish(_ id: Int64, _ account: Account, result: Result<[String: Any], Error>) {
        if case let .failure(error) = result {
            if self.requiresReauthentication(error) { account.token = nil; account.key = nil }
            self.finish(id, account, error: error.localizedDescription)
        } else { self.finish(id, account) }
    }
    private func finish(_ id: Int64, _ account: Account, error: String? = nil) {
        account.busy = false
        self.message = error ?? "Синхронизировано. Оформление сохранено для Telegram-аккаунта."
        self.notify()
        if !self.enabled && account.disabling { self.synchronize(force: true) }
    }
}
