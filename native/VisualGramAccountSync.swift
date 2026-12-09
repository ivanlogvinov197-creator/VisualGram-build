import Foundation
import AccountContext
import SwiftSignalKit
import TelegramCore

// Pure URL extraction is isolated so the exact percent-decoding contract is tested.
enum VisualGramWebAppProof {
    static func extract(from url: String, expectedNonce: String? = nil) -> String? {
        guard url.utf8.count <= 131072,
              let components = URLComponents(string: url),
              components.scheme?.lowercased() == "https",
              components.host?.lowercased() == "pay.duckgram.shop",
              components.path == "/sync-auth", components.user == nil, components.password == nil,
              components.port == nil || components.port == 443,
              let fragment = components.percentEncodedFragment,
              let fragmentQuery = URLComponents(string: "https://proof.invalid/?" + fragment),
              let items = fragmentQuery.queryItems else { return nil }
        let values = items.filter { $0.name == "tgWebAppData" }
        guard values.count == 1, let proof = values[0].value,
              !proof.isEmpty, proof.utf8.count <= 32768 else { return nil }
        if let expectedNonce {
            guard let signedQuery = URLComponents(string: "https://proof.invalid/?" + proof),
                  let signedItems = signedQuery.queryItems else { return nil }
            let nonces = signedItems.filter { $0.name == "start_param" }
            guard nonces.count == 1, nonces[0].value == expectedNonce else { return nil }
        }
        return proof
    }
}

/// One authenticated Telegram session per AccountContext. Session keys and codes never leave Telegram.
final class VisualGramAccountSync {
    private weak var context: AccountContext?
    private let accountId: Int64
    private let resolveDisposable = MetaDisposable()
    private let webDisposable = MetaDisposable()
    private var completion: ((String?) -> Void)?
    private var timeout: DispatchWorkItem?
    private var generation: UInt64 = 0
    private var stopped = false

    init?(context: AccountContext) {
        guard let accountId = VisualGramCloudIdentity.accountId(localPeerId: context.account.peerId.toInt64()) else { return nil }
        self.context = context
        self.accountId = accountId
        VisualGramCloudSync.shared.register(accountId: self.accountId, authenticate: { [weak self] nonce, completion in
            guard let self else { completion(nil); return }
            self.authenticate(nonce: nonce, completion: completion)
        })
    }

    deinit { self.stop() }

    func stop() {
        guard !self.stopped else { return }
        self.stopped = true
        self.finish(nil)
        self.resolveDisposable.dispose()
        self.webDisposable.dispose()
        VisualGramCloudSync.shared.unregister(accountId: self.accountId)
    }

    private func finish(_ proof: String?) {
        self.generation &+= 1
        self.timeout?.cancel(); self.timeout = nil
        self.resolveDisposable.set(nil)
        self.webDisposable.set(nil)
        let completion = self.completion
        self.completion = nil
        completion?(proof)
    }

    private func authenticate(nonce: String, completion: @escaping (String?) -> Void) {
        if !Thread.isMainThread {
            DispatchQueue.main.async { [weak self] in
                guard let self else { completion(nil); return }
                self.authenticate(nonce: nonce, completion: completion)
            }
            return
        }
        guard !self.stopped, let context = self.context,
              (16...128).contains(nonce.utf8.count),
              nonce.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95 }) else { completion(nil); return }
        self.finish(nil)
        self.completion = completion
        let generation = self.generation
        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.generation == generation else { return }
            self.finish(nil)
        }
        self.timeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 25, execute: timeout)
        self.resolveDisposable.set((context.engine.peers.resolvePeerByName(name: "duckkgrambot", referrer: nil)
        |> filter { result in if case .result = result { return true }; return false }
        |> take(1)
        |> deliverOnMainQueue).start(next: { [weak self] result in
            guard let self, !self.stopped, self.generation == generation, let context = self.context else { return }
            guard case let .result(peer) = result, let peer, case let .user(user) = peer, user.botInfo != nil else { self.finish(nil); return }
            self.webDisposable.set((context.engine.messages.requestMainWebView(
                peerId: peer.id,
                botId: peer.id,
                source: .inline(startParam: nonce),
                themeParams: nil,
                compact: false,
                fullscreen: false
            ) |> take(1) |> deliverOnMainQueue).start(next: { [weak self] response in
                guard let self, !self.stopped, self.generation == generation else { return }
                self.finish(VisualGramWebAppProof.extract(from: response.url, expectedNonce: nonce))
            }, error: { [weak self] _ in
                guard let self, self.generation == generation else { return }
                self.finish(nil)
            }))
        }))
    }
}
