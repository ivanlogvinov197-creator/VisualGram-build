import Foundation
import CryptoKit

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
    private var export: (() -> Data?)?
    private var install: ((Data, Data) -> Bool)?
    private var timer: Timer?
    private var inFlight = false
    private var retry = 0
    private var syncAgain = false
    private var observer: NSObjectProtocol?
    private var storeObserver: NSObjectProtocol?
    private var pendingSave: DispatchWorkItem?
    private var lastAttempt: TimeInterval = 0
    private let defaults = UserDefaults.standard
    private var message = "Не подключена. Данные пока сохраняются на этом iPhone."
    private var events: [[String: String]] = []
    public var statusText: String { return self.message }
    public var analyticsEnabled: Bool {
        get { return self.defaults.object(forKey: "DuckGram.analytics.enabled.v1") as? Bool ?? true }
        set { self.defaults.set(newValue, forKey: "DuckGram.analytics.enabled.v1"); if !newValue { self.events = []; self.saveEvents() } }
    }
    private init() {
        self.events = Array((self.defaults.array(forKey: "DuckGram.analytics.queue.v1") as? [[String: String]] ?? []).suffix(100))
    }
    func configure(export: @escaping () -> Data?, install: @escaping (Data, Data) -> Bool) {
        DispatchQueue.main.async { [self] in
            guard self.export == nil else { return }
            self.export = export; self.install = install
            self.observer = NotificationCenter.default.addObserver(forName: VisualGramActivation.changed, object: nil, queue: .main) { [weak self] _ in self?.synchronize() }
            self.timer = Timer.scheduledTimer(withTimeInterval: 45, repeats: true) { [weak self] _ in self?.synchronize() }
            self.storeObserver = NotificationCenter.default.addObserver(forName: Notification.Name("VisualGramAppearanceSaved.v1"), object: nil, queue: .main) { [weak self] _ in
                guard let self else { return }
                self.pendingSave?.cancel()
                let work = DispatchWorkItem { [weak self] in self?.synchronize(force: true) }
                self.pendingSave = work
                DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: work)
            }
            self.record("app_open"); self.synchronize()
        }
    }
    private func saveEvents() { self.defaults.set(self.events, forKey: "DuckGram.analytics.queue.v1") }
    public func record(_ kind: String, feature: String? = nil) {
        DispatchQueue.main.async {
            guard self.analyticsEnabled else { return }
            let allowed = ["app_open", "menu_open", "onboarding_shown", "onboarding_completed", "feature_used", "sync_success", "sync_failed", "activation_success", "activation_failed"]
            guard allowed.contains(kind) else { return }
            var event = ["id": UUID().uuidString, "kind": kind, "version": (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "13.5") + " (" + (Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "0") + ")"]
            if let feature, ["profile", "gifts", "balances", "channels", "other", "ghost", "guide", "sync"].contains(feature) { event["feature"] = feature }
            self.events.append(event); self.events = Array(self.events.suffix(100)); self.saveEvents()
        }
    }
    public func connect(completion: @escaping (String?, String) -> Void) {
        VisualGramActivation.shared.cloudRequest("/v2/cloud/pair/start", body: [:]) { result in
            switch result {
            case let .failure(error): completion(nil, error.localizedDescription)
            case let .success(object):
                if object["linked"] as? Bool == true { self.synchronize(force: true); completion(nil, "Устройство уже подключено."); return }
                guard let token = object["token"] as? String, token.count == 43, token.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "_" || $0 == "-") }), let code = object["verification"] as? String else { completion(nil, "Не удалось получить ссылку подключения."); return }
                completion("https://t.me/duckkgrambot?start=sync_" + token, "Код проверки: " + code + ". Сверь его в боте и подтверди устройство. Затем вернись сюда и нажми «Синхронизировать».")
            }
        }
    }
    public func synchronize(force: Bool = false) {
        if !Thread.isMainThread { DispatchQueue.main.async { self.synchronize(force: force) }; return }
        guard VisualGramActivation.shared.isForegroundForCloud else { return }
        guard !self.inFlight else { self.syncAgain = self.syncAgain || force; return }
        guard force || ProcessInfo.processInfo.systemUptime - self.lastAttempt >= 10 else { return }
        self.lastAttempt = ProcessInfo.processInfo.systemUptime
        self.inFlight = true
        VisualGramActivation.shared.cloudRequest("/v2/cloud/pair/status", body: [:]) { result in
            switch result {
            case let .failure(error): self.finish(error.localizedDescription)
            case let .success(object):
                guard object["linked"] as? Bool == true, let owner = object["buyer"] as? NSNumber, let encoded = object["key"] as? String, let key = Data(base64Encoded: encoded), key.count == 32 else { self.message = "Не подключена. Подключи устройство через @duckkgrambot."; self.finish(nil); return }
                guard VisualGramActivation.shared.hasAccess else {
                    self.message = "Устройство подключено. Проверяем доступ."
                    VisualGramActivation.shared.refresh { error in self.finish(error); if error == nil && VisualGramActivation.shared.hasAccess { self.synchronize(force: true) } else if error == nil { self.message = "Устройство подключено. Введи код доступа в разделе «Активация»." } }
                    return
                }
                self.pull(owner: owner.stringValue, key: key)
            }
        }
    }
    private func aad(_ owner: String) -> Data { Data(("duckgram-cloud-v1:" + owner).utf8) }
    private func open(_ data: Data, key: Data, owner: String) throws -> Data {
        try AES.GCM.open(AES.GCM.SealedBox(combined: data), using: SymmetricKey(data: key), authenticating: self.aad(owner))
    }
    private func seal(_ data: Data, key: Data, owner: String) throws -> Data {
        guard let result = try AES.GCM.seal(data, using: SymmetricKey(data: key), authenticating: self.aad(owner)).combined else { throw CocoaError(.coderInvalidValue) }; return result
    }
    private func pull(owner: String, key: Data) {
        VisualGramActivation.shared.cloudRequest("/v2/cloud/pull", body: [:]) { result in
            do {
                let object = try result.get()
                guard let revision = object["revision"] as? NSNumber, revision.int64Value >= 0, let local = self.export?() else { throw CocoaError(.coderInvalidValue) }
                let remote: Data
                if revision.int64Value == 0 { remote = Data("{}".utf8) }
                else {
                    guard let encoded = object["ciphertext"] as? String, let encrypted = Data(base64Encoded: encoded) else { throw CocoaError(.coderInvalidValue) }
                    remote = try self.open(encrypted, key: key, owner: owner)
                }
                let baselineName = "DuckGram.cloud.base.v1." + owner
                let baseline: Data
                if let saved = self.defaults.data(forKey: baselineName) { baseline = try self.open(saved, key: key, owner: owner) }
                else { baseline = Data("{}".utf8) }
                let b = try JSONSerialization.jsonObject(with: baseline), l = try JSONSerialization.jsonObject(with: local), r = try JSONSerialization.jsonObject(with: remote)
                guard let merged = VisualGramCloudMerge.merge(base: b, local: l, remote: r) as? [String: Any] else { throw CocoaError(.coderInvalidValue) }
                let mergedData = try JSONSerialization.data(withJSONObject: merged, options: [.sortedKeys])
                let ciphertext = try self.seal(mergedData, key: key, owner: owner)
                guard ciphertext.count <= 8 * 1024 * 1024 else { self.finish("Резервная копия больше 8 МБ. Данные на устройстве сохранены."); return }
                // Persist locally only if no action changed the store during the request.
                guard self.install?(mergedData, local) == true else { self.finish("Оформление изменилось. Синхронизация повторится."); return }
                self.defaults.set(try self.seal(remote, key: key, owner: owner), forKey: baselineName)
                if VisualGramCloudMerge.equal(merged, r) {
                    self.retry = 0; self.message = "Синхронизировано. Данные сохранены на сервере."; self.finish(nil); return
                }
                VisualGramActivation.shared.cloudRequest("/v2/cloud/push", body: ["revision": revision, "ciphertext": ciphertext.base64EncodedString()]) { result in
                    do {
                        let response = try result.get()
                        if response["conflict"] as? Bool == true {
                            self.retry += 1
                            if self.retry <= 3 { self.pull(owner: owner, key: key) } else { self.retry = 0; self.finish("Другое устройство обновляет данные. Повторим синхронизацию позже.") }
                            return
                        }
                        guard (response["revision"] as? NSNumber)?.int64Value == revision.int64Value + 1 else { throw CocoaError(.coderInvalidValue) }
                        self.defaults.set(ciphertext, forKey: baselineName)
                        self.retry = 0; self.message = "Синхронизировано. Данные сохранены на сервере."; self.record("sync_success"); self.finish(nil)
                    } catch { self.finish(error.localizedDescription) }
                }
            } catch { self.finish("Не удалось восстановить резервную копию. Данные на устройстве сохранены.") }
        }
    }
    private func finish(_ error: String?) {
        self.inFlight = false
        if let error { self.message = error; self.record("sync_failed") }
        if self.analyticsEnabled && !self.events.isEmpty {
            let batch = Array(self.events.prefix(40)); let ids = Set(batch.compactMap { $0["id"] })
            VisualGramActivation.shared.cloudRequest("/v2/cloud/events", body: ["events": batch]) { result in
                if case .success = result { self.events.removeAll { ids.contains($0["id"] ?? "") }; self.saveEvents() }
            }
        }
        if self.syncAgain { self.syncAgain = false; self.synchronize(force: true) }
    }
}
