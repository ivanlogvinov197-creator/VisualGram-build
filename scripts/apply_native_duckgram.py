"""DuckGram wallet, activation, collectible links and upgrade fixes."""
from prepare_native import replace


def apply_duckgram(root):
    sub = root / 'submodules'
    ui = sub / 'TelegramUI'
    components = ui / 'Components'
    peer = components / 'PeerInfo/PeerInfoScreen/Sources'
    rating = components / 'PeerInfo/ProfileLevelInfoScreen/Sources/ProfileLevelInfoScreen.swift'
    replace(rating, '                        let dayCount = (pendingStarRating.timestamp - timestamp) / (24 * 60 * 60)\n',
            '''                        let secondsPerDay: Int64 = 24 * 60 * 60
                        let remaining = Int64(pendingStarRating.timestamp) - Int64(timestamp)
                        let dayCount = remaining < secondsPerDay ? 0 : (remaining + secondsPerDay - 1) / secondsPerDay
''')
    replace(rating, 'Int32(pendingPoints)', 'Int32(clamping: pendingPoints)', expected=4)
    replace(rating, '            var levelFraction: CGFloat\n', '''            func progress(for rating: TelegramStarRating) -> CGFloat {
                if rating.stars < 0 { return 0.5 }
                guard let next = rating.nextLevelStars else { return 1.0 }
                if rating.stars >= next { return 1.0 }
                if rating.stars <= rating.currentLevelStars { return 0.0 }
                let completed = Decimal(rating.stars) - Decimal(rating.currentLevelStars)
                let span = Decimal(next) - Decimal(rating.currentLevelStars)
                return CGFloat(NSDecimalNumber(decimal: completed / span).doubleValue)
            }

            let levelFraction: CGFloat
''')
    replace(rating, '''                if let nextLevelStars = pendingStarRating.rating.nextLevelStars, nextLevelStars > pendingStarRating.rating.stars {
                    levelFraction = Double(pendingStarRating.rating.stars - pendingStarRating.rating.currentLevelStars) / Double(nextLevelStars - pendingStarRating.rating.currentLevelStars)
                } else {
                    levelFraction = 1.0
                }
''', '                levelFraction = progress(for: pendingStarRating.rating)\n')
    replace(rating, '''                if component.starRating.stars < 0 {
                    levelFraction = 0.5
                } else if let nextLevelStars = component.starRating.nextLevelStars {
                    levelFraction = Double(component.starRating.stars - component.starRating.currentLevelStars) / Double(nextLevelStars - component.starRating.currentLevelStars)
                } else {
                    levelFraction = 1.0
                }
''', '                levelFraction = progress(for: component.starRating)\n')
    replace(rating, '            levelFraction = max(0.0, levelFraction)\n', '')

    settings = peer / 'PeerInfoSettingsItems.swift'
    replace(settings, '    if let tonState = data.tonState {\n', '''    let duckGramWallet = VisualGramLocalAppearance.shared.appearance(accountId: context.account.peerId)
    if duckGramWallet.enabled, let grams = duckGramWallet.grams {
        let formatted = formatTonAmountText(grams, dateTimeFormat: presentationData.dateTimeFormat)
        items[.payment]!.append(PeerInfoScreenDisclosureItem(id: 103, label: .text(formatted), text: presentationData.strings.Settings_MyTon, icon: PresentationResourcesSettings.gramEarnings, action: {
            interaction.openSettings(.ton)
        }))
    } else if let tonState = data.tonState {
''')
    actions = peer / 'PeerInfoScreenSettingsActions.swift'
    replace(actions, '''            if let tonContext = self.controller?.tonContext {
                push(self.context.sharedContext.makeStarsTransactionsScreen(context: self.context, starsContext: tonContext))
            }
''', '''            let wallet = VisualGramLocalAppearance.shared.appearance(accountId: self.context.account.peerId)
            if let tonContext = self.controller?.tonContext ?? (wallet.enabled && wallet.grams != nil ? self.context.engine.payments.peerTonContext() : nil) {
                push(self.context.sharedContext.makeStarsTransactionsScreen(context: self.context, starsContext: tonContext))
            }
''')
    stars = components / 'Stars/StarsTransactionsScreen/Sources/StarsTransactionsScreen.swift'
    replace(stars, 'import TelegramPresentationData\n', 'import TelegramPresentationData\nimport PresentationDataUtils\n')
    replace(stars, 'actionAvailable: (!premiumConfiguration.areStarsDisabled && !premiumConfiguration.isPremiumDisabled) && (!component.starsContext.ton || tonWithdrawAvailable),', 'actionAvailable: showLocalGrams || ((!premiumConfiguration.areStarsDisabled && !premiumConfiguration.isPremiumDisabled) && (!component.starsContext.ton || tonWithdrawAvailable)),')
    replace(stars, '                            actionIsEnabled: !showLocalGrams,\n', '                            actionIsEnabled: true,\n')
    replace(stars, '''                                if component.starsContext.ton {
                                    component.withdraw()
''', '''                                if showLocalGrams {
                                    if let controller = environment.controller() {
                                        let alert = textAlertController(context: component.context, title: environment.strings.Wallet_Transfer_ErrorTitle, text: environment.strings.Wallet_Transfer_ErrorText, actions: [TextAlertAction(type: .defaultAction, title: environment.strings.Common_OK, action: {})])
                                        controller.present(alert, in: .window(.root))
                                    }
                                    return
                                }
                                if component.starsContext.ton {
                                    component.withdraw()
''')
    replace(stars, 'presentationData.strings.Stars_Intro_StarsSent(Int32(stars))', 'presentationData.strings.Stars_Intro_StarsSent(Int32(clamping: stars))')
    detail = components / 'Stars/StarsTransactionScreen/Sources/StarsTransactionScreen.swift'
    replace(detail, 'abs(count.amount.value)', 'Int64(clamping: count.amount.value.magnitude)')
    replace(detail, 'abs(count.amount.nanos)', 'Int32(clamping: count.amount.nanos.magnitude)')
    replace(settings, 'abs(starsState.balance.value) > 0', 'starsState.balance.value != 0', expected=2)
    replace(settings, 'abs(tonState.balance.value) > 0', 'tonState.balance.value != 0', expected=2)

    sessions = sub / 'SettingsUI/Sources/Privacy and Security'
    session_item = sessions / 'Recent Sessions/ItemListRecentSessionItem.swift'
    replace(session_item, '    let platform = session.platform.lowercased()\n',
            '    let platform = session.isCurrent ? "ios" : session.platform.lowercased()\n')
    replace(session_item, '            let appString = "\\(item.session.appName) \\(appVersion)"\n',
            '''            let appName = item.session.isCurrent ? "Telegram iOS" : item.session.appName
            let appString = "\\(appName) \\(appVersion)"
''')
    session_screen = sessions / 'RecentSessionScreen.swift'
    replace(session_screen, '                applicationString =  "\\(session.appName) \\(appVersion)"\n',
            '''                let appName = session.isCurrent ? "Telegram iOS" : session.appName
                applicationString = "\\(appName) \\(appVersion)"
''')

    root_controller = ui / 'Sources/TelegramRootController.swift'
    replace(root_controller, 'import TelegramPresentationData\n', 'import TelegramPresentationData\nimport TooltipUI\n')
    replace(root_controller, '    private var visualGramChatsTaps = VisualGramTabTapCounter()\n', '''    private var visualGramChatsTaps = VisualGramTabTapCounter()
    // Preserve the one-time flag for users who already saw the welcome prompt.
    private static let duckGramMenuTipSeenKey = "DuckGram.didShowWelcome.v1"
    private weak var duckGramMenuTip: TooltipScreen?
    private var duckGramWelcomePresented = false
''')
    replace(root_controller, '    override public func containerLayoutUpdated(', r'''    override public func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        VisualGramActivation.shared.start(vendorIdentifier: UIDevice.current.identifierForVendor?.uuidString, isForeground: UIApplication.shared.applicationState != .background, activeNotification: UIApplication.didBecomeActiveNotification, backgroundNotification: UIApplication.didEnterBackgroundNotification)
        Queue.mainQueue().async { [weak self] in
            self?.presentDuckGramMenuTip()
        }
    }

    private func presentDuckGramMenuTip() {
        let defaults = UserDefaults.standard
        // Opening the menu is the only event which completes this tutorial.
        guard !defaults.bool(forKey: Self.duckGramMenuTipSeenKey),
              !self.duckGramWelcomePresented, self.duckGramMenuTip == nil,
              self.presentedViewController == nil,
              UIApplication.shared.applicationState != .background,
              let tabs = self.rootTabController, self.topViewController === tabs,
              tabs.viewIfLoaded?.window != nil, let chats = self.chatListController,
              let frame = tabs.frameForControllerTab(controller: chats), !frame.isEmpty else { return }
        if !defaults.bool(forKey: "DuckGram.welcome.v2") {
            self.duckGramWelcomePresented = true
            let theme = AlertControllerTheme(presentationData: self.presentationData)
            let welcomeText = NSMutableAttributedString(string: "Нажми «Чаты» 3 раза подряд.", font: Font.semibold(18), textColor: theme.accentColor)
            welcomeText.append(NSAttributedString(string: "\n\nТак открывается меню DuckGram: подарки, профиль и балансы.\n\nПробный код на 1 день и подключение синхронизации — в @duckkgrambot.\nВладелец — @litlduck.", font: Font.regular(15), textColor: theme.primaryColor))
            var dismissWelcome: (() -> Void)?
            let welcome = textAlertController(theme: theme,
                title: NSAttributedString(string: "DuckGram · быстрый старт", font: Font.semibold(20), textColor: theme.primaryColor),
                text: welcomeText,
                actions: [TextAlertAction(type: .defaultAction, title: "Показать, где меню", action: {
                    dismissWelcome?()
                })], dismissOnOutsideTap: false)
            let readyAt = CACurrentMediaTime() + 3.0
            dismissWelcome = { [weak self, weak welcomeController = welcome] in
                guard CACurrentMediaTime() >= readyAt else { return }
                defaults.set(true, forKey: "DuckGram.welcome.v2")
                welcomeController?.dismissAnimated()
                Queue.mainQueue().after(0.35) { [weak self] in
                    self?.duckGramWelcomePresented = false
                    self?.presentDuckGramMenuTip()
                }
            }
            welcome.view.isUserInteractionEnabled = false
            VisualGramCloudSync.shared.record("onboarding_shown")
            tabs.present(welcome, in: .window(.root))
            Queue.mainQueue().after(3.0) { [weak welcomeController = welcome] in
                welcomeController?.view.isUserInteractionEnabled = true
            }
            return
        }
        let anchor = CGRect(x: frame.midX, y: frame.minY - 8.0, width: 0.0, height: 0.0)
        let chatsTitle = self.presentationData.strings.DialogList_Title
        let tip = TooltipScreen(
            account: self.context.account,
            sharedContext: self.context.sharedContext,
            text: .plain(text: "Меню DuckGram здесь ↓\nБыстро нажми «\(chatsTitle)» 3 раза подряд."),
            location: .point(anchor, .bottom),
            displayDuration: .custom(60.0),
            shouldDismissOnTouch: { point, bubble in
                if frame.contains(point) { return .ignore }
                return .dismiss(consume: bubble.contains(point))
            }
        )
        self.duckGramMenuTip = tip
        tabs.present(tip, in: .current)
    }

    override public func containerLayoutUpdated(''')
    replace(root_controller, '            self.pushViewController(visualGramAppearanceController(context: self.context))\n', '''            if !UserDefaults.standard.bool(forKey: Self.duckGramMenuTipSeenKey) {
                VisualGramCloudSync.shared.record("onboarding_completed")
            }
            UserDefaults.standard.set(true, forKey: Self.duckGramMenuTipSeenKey)
            self.duckGramMenuTip?.dismiss()
            self.pushViewController(visualGramAppearanceController(context: self.context))
''')

    account = sub / 'AccountContext/Sources/AccountContext.swift'
    replace(account, '        case gift(StarGift.UniqueGift)\n        case invalidSlug', '        case gift(StarGift.UniqueGift)\n        case duckGramGift(EnginePeer.Id, ProfileGiftsContext.State.StarGift)\n        case invalidSlug')
    urls = sub / 'UrlHandling/Sources/UrlHandling.swift'
    replace(urls, '''        case let .collectible(slug):
            return .single(.progress)''', '''        case let .collectible(slug):
            if slug.hasPrefix("DuckGram_") {
                guard let (owner, gift) = VisualGramLocalAppearance.shared.giftForLocalLink(slug: slug) else {
                    return .single(.result(.collectible(.invalidSlug)))
                }
                return .single(.result(.collectible(.duckGramGift(owner, gift.profileGift(accountId: owner, sender: nil)))))
            }
            return .single(.progress)''')
    opened = ui / 'Sources/OpenResolvedUrl.swift'
    replace(opened, 'import GiftSetupScreen\n', 'import GiftSetupScreen\nimport GiftViewScreen\n')
    replace(opened, '''        case let .collectible(result):
        switch result {
''', '''        case let .collectible(result):
        switch result {
        case let .duckGramGift(owner, gift):
            let controller = GiftViewScreen(context: context, subject: .profileGift(owner, gift))
            navigationController?.pushViewController(controller)
            (contentContext as? StoryProgressPauseContext)?.update(controller)
''')

    core = sub / 'TelegramCore/Sources/TelegramEngine/Payments/StarGifts.swift'
    replace(core, 'public func visualGramGiftCollectionSample(account: Account, giftId: Int64)', 'public func visualGramGiftCollectionSample(account: Account, giftId: Int64, forCrafting: Bool = false)')
    replace(core, 'let catalog = ResaleGiftsContext(account: account, giftId: giftId, forCrafting: false)', 'let catalog = ResaleGiftsContext(account: account, giftId: giftId, forCrafting: forCrafting)')
    replace(core, '''            return _internal_getUniqueStarGift(account: account, slug: candidate.slug)
            |> map { Optional($0) } |> `catch` { _ in .single(nil) }''', '''            if forCrafting, (candidate.craftChancePermille ?? 0) > 0 { return .single(candidate) }
            return _internal_getUniqueStarGift(account: account, slug: candidate.slug)
            |> map { Optional($0) } |> `catch` { _ in .single(nil) }''')
    with core.open('a', encoding='utf-8') as output:
        output.write('''
public func duckGramUpgradeAttributes(account: Account, giftId: Int64) -> Signal<[StarGift.UniqueGift.Attribute]?, NoError> {
    return _internal_getStarGiftUpgradeAttributes(account: account, giftId: giftId, refreshTimeout: 12.0)
    |> reduceLeft(value: Optional<[StarGift.UniqueGift.Attribute]>.none, f: { previous, current in
        guard let current, current.contains(where: { $0.attributeType == .model }),
              current.contains(where: { $0.attributeType == .backdrop }),
              current.contains(where: { $0.attributeType == .pattern }) else { return previous }
        return current
    })
}

public func duckGramPublicGiftSlug(title: String, number: Int32) -> String {
    let stem = title.filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
    return stem + "-" + String(number)
}

public func duckGramUpgradePreview(account: Account, giftId: Int64) -> Signal<StarGiftUpgradePreview?, NoError> {
    return combineLatest(_internal_starGiftUpgradePreview(account: account, giftId: giftId)
        |> timeout(12.0, queue: .mainQueue(), alternate: .single(nil)),
        duckGramUpgradeAttributes(account: account, giftId: giftId))
    |> map { preview, attributes in
        guard let attributes else { return preview }
        return preview?.withAttributes(attributes) ?? StarGiftUpgradePreview(attributes: attributes, prices: [], nextPrices: [])
    }
}

public func duckGramConfiguredGiftMetadata(account: Account, gift: StarGift.UniqueGift) -> Signal<StarGift.UniqueGift?, NoError> {
    let slug = duckGramPublicGiftSlug(title: gift.title, number: gift.number)
    let exact: Signal<StarGift.UniqueGift?, NoError> = _internal_getUniqueStarGift(account: account, slug: slug)
    |> map { candidate -> StarGift.UniqueGift? in
        guard candidate.giftId == gift.giftId, candidate.number == gift.number else { return nil }
        return candidate
    }
    |> `catch` { _ in .single(nil) }
    return exact |> mapToSignal { item -> Signal<StarGift.UniqueGift?, NoError> in
        let source: Signal<StarGift.UniqueGift?, NoError>
        if let item { source = .single(item) } else { source = visualGramGiftCollectionSample(account: account, giftId: gift.giftId) }
        return source |> map { publicGift -> StarGift.UniqueGift? in
            guard let publicGift, publicGift.giftId == gift.giftId else { return nil }
            let exactComposition = item != nil && [.model, .pattern, .backdrop].allSatisfy { (kind: StarGift.UniqueGift.Attribute.AttributeType) in
                guard let local = gift.attributes.first(where: { $0.attributeType == kind }),
                      let remote = publicGift.attributes.first(where: { $0.attributeType == kind }) else { return false }
                switch (local, remote) {
                case let (.model(_, a, _, _), .model(_, b, _, _)), let (.pattern(_, a, _), .pattern(_, b, _)): return a.fileId == b.fileId
                case let (.backdrop(_, a, _, _, _, _, _), .backdrop(_, b, _, _, _, _, _)): return a == b
                default: return false
                }
            }
            return StarGift.UniqueGift(id: gift.id, giftId: gift.giftId, title: gift.title, number: gift.number, slug: gift.slug, owner: gift.owner, attributes: gift.attributes, availability: publicGift.availability, giftAddress: nil, resellAmounts: gift.resellAmounts, resellForTonOnly: gift.resellForTonOnly, releasedBy: gift.releasedBy, valueAmount: exactComposition ? publicGift.valueAmount : nil, valueCurrency: exactComposition ? publicGift.valueCurrency : nil, valueUsdAmount: exactComposition ? publicGift.valueUsdAmount : nil, flags: gift.flags, themePeerId: gift.themePeerId, peerColor: gift.peerColor, hostPeerId: gift.hostPeerId, minOfferStars: gift.minOfferStars, craftChancePermille: gift.craftChancePermille)
        }
    }
    |> timeout(10.0, queue: .mainQueue(), alternate: .single(nil))
}

public func duckGramCraftMetadata(account: Account, gift: StarGift.UniqueGift) -> Signal<StarGift.UniqueGift?, NoError> {
    if gift.id < 0 && gift.slug.hasPrefix("custom-") { return duckGramConfiguredGiftMetadata(account: account, gift: gift) }
    let fallback = visualGramGiftCollectionSample(account: account, giftId: gift.giftId, forCrafting: true)
    if gift.id < 0 && (gift.slug.hasPrefix("DuckGramGift-") || gift.slug.hasPrefix("Gift-")) { return fallback }
    return _internal_getUniqueStarGift(account: account, slug: gift.slug)
    |> map { Optional($0) }
    |> `catch` { _ in .single(nil) }
    |> mapToSignal { exact in
        if let exact, exact.craftChancePermille != nil || exact.flags.contains(.isBurned) { return .single(exact) }
        return fallback
    }
}
''')
    replace(core, 'func _internal_getStarGiftUpgradeAttributes(account: Account, giftId: Int64)', 'func _internal_getStarGiftUpgradeAttributes(account: Account, giftId: Int64, refreshTimeout: Double? = nil)')
    replace(core, '''        if let cachedGifts = transaction.retrieveItemCacheEntry(id: giftUpgradesId(giftId: giftId))?.get(CachedStartGiftUpgradeAttributes.self) {
            return .single(cachedGifts.attributes)
            |> then(remote)
        } else {
            return remote
        }''', '''        let refresh = refreshTimeout.map { remote |> timeout($0, queue: .mainQueue(), alternate: .single(nil)) } ?? remote
        if let cachedGifts = transaction.retrieveItemCacheEntry(id: giftUpgradesId(giftId: giftId))?.get(CachedStartGiftUpgradeAttributes.self) {
            return .single(cachedGifts.attributes) |> then(refresh)
        } else {
            return refresh
        }''')
    view = components / 'Gifts/GiftViewScreen/Sources/GiftViewScreen.swift'
    replace(view, '            let _ = (self.context.engine.payments.getUniqueStarGiftValueInfo(slug: uniqueGift.slug)', '''            let valuationSlug = uniqueGift.id < 0 && uniqueGift.slug.hasPrefix("custom-")
                ? duckGramPublicGiftSlug(title: uniqueGift.title, number: uniqueGift.number)
                : uniqueGift.slug
            let _ = (self.context.engine.payments.getUniqueStarGiftValueInfo(slug: valuationSlug)''')
    text = view.read_text(encoding='utf-8')
    start = text.index('            if case let .profileGift(peerId, localProfile) = subject,')
    end = text.index('            if let arguments = subject.arguments', start)
    text = text[:start] + '''            if let reference = self.visualGramReference,
               case let .message(id) = reference,
               let local = VisualGramLocalAppearance.shared.localGift(accountId: context.account.peerId, reference: reference),
               local.direction == .received, local.isHistoryOnly != true {
                switch local.gift {
                case let .generic(gift):
                    self.visualGramMetadata.set((visualGramGiftCollectionSample(account: context.account, giftId: gift.id) |> deliverOnMainQueue).start(next: { [weak self] template in
                        self?.visualGramUpgradeTemplate = template
                    }))
                case let .unique(gift) where local.isCrafted != true && local.craftChance == nil && !local.isBurnedCollectible:
                    self.visualGramMetadata.set((duckGramCraftMetadata(account: context.account, gift: gift) |> deliverOnMainQueue).start(next: { [weak self] fresh in
                        guard let self, let fresh else { return }
                        VisualGramLocalAppearance.shared.updateLocalCraftMetadata(accountId: id.peerId, reference: reference, gift: fresh, collectionFallback: fresh.slug != gift.slug)
                        guard let refreshed = VisualGramLocalAppearance.shared.localGift(accountId: context.account.peerId, reference: reference), refreshed.direction == .received, refreshed.isHistoryOnly != true else { return }
                        let sender: EnginePeer?
                        if case let .profileGift(_, profile) = self.subject { sender = profile.fromPeer } else { sender = nil }
                        self.subject = .profileGift(id.peerId, refreshed.profileGift(accountId: id.peerId, sender: sender))
                        self.updated()
                    }))
                default:
                    break
                }
            }
            
''' + text[end:]
    start = text.index('            if self.isVisualGramGift, let arguments = self.subject.arguments, case let .generic(generic) = arguments.gift {', text.index('        func commitUpgrade()'))
    end = text.index('                guard !self.inProgress, self.visualGramCanManage, let reference', start)
    text = text[:start] + '            if self.isVisualGramGift, let arguments = self.subject.arguments, case .generic = arguments.gift {\n' + text[end:]
    text = text.replace('                guard !self.inProgress, self.visualGramCanManage, let reference = self.visualGramReference,', '''                guard !self.inProgress, self.visualGramCanManage else { return }
                let wallet = VisualGramLocalAppearance.shared.appearance(accountId: self.context.account.peerId)
                guard (wallet.stars ?? 0) >= VisualGramLocalAppearance.localGiftUpgradeStars else {
                    let strings = self.context.sharedContext.currentPresentationData.with { $0 }.strings
                    self.getController()?.present(textAlertController(context: self.context, title: nil, text: "Недостаточно звёзд для улучшения", actions: [TextAlertAction(type: .defaultAction, title: strings.Common_OK, action: {})]), in: .window(.root))
                    return
                }
                guard let reference = self.visualGramReference,''', 1)
    text = text.replace('self.context.engine.payments.starGiftUpgradePreview(giftId: gift.id) |> deliverOnMainQueue', 'duckGramUpgradePreview(account: self.context.account, giftId: gift.id) |> deliverOnMainQueue')
    eager = 'if arguments.canUpgrade || arguments.upgradeStars != nil || arguments.prepaidUpgradeHash != nil || self.visualGramCanManage {\n                        self.upgradePreviewDisposable.add((context.engine.payments.starGiftUpgradePreview(giftId: gift.id)'
    assert text.count(eager) == 1
    text = text.replace(eager, eager.replace('self.upgradePreviewDisposable.add((context.engine.payments.starGiftUpgradePreview(giftId: gift.id)', '''let preview = self.isVisualGramGift
                            ? duckGramUpgradePreview(account: context.account, giftId: gift.id)
                            : context.engine.payments.starGiftUpgradePreview(giftId: gift.id)
                        self.upgradePreviewDisposable.add((preview'''))
    text = text.replace('''                if state.isVisualGramGift { upgradeString = strings.Gift_Upgrade_Upgrade }
                let buttonTitle = subject.arguments?.upgradeStars != nil ? strings.Gift_Upgrade_Confirm : upgradeString''', '''                if state.isVisualGramGift {
                    upgradeString = "Улучшить за \\(VisualGramLocalAppearance.localGiftUpgradeStars) звезд"
                }
                let buttonTitle = !state.isVisualGramGift && subject.arguments?.upgradeStars != nil ? strings.Gift_Upgrade_Confirm : upgradeString''', 1)
    start = text.index('        func openMore() {')
    before, menu = text[:start], text[start:]
    menu = menu.replace('            let link = "https://t.me/nft/\\(gift.slug)"', '''            let link: String? = self.isVisualGramGift
                ? VisualGramLocalAppearance.shared.localGiftLink(accountId: context.account.peerId, reference: self.visualGramReference)
                : "https://t.me/nft/\\(gift.slug)"''', 1)
    a = menu.index('                items.append(.action(ContextMenuActionItem(text: presentationData.strings.Gift_View_Context_CopyLink')
    b = menu.index('                items.append(.action(ContextMenuActionItem(text: presentationData.strings.Gift_View_Context_Share', a)
    menu = menu[:a] + '                if let link {\n' + ''.join('    ' + line if line.strip() else line for line in menu[a:b].splitlines(keepends=True)).rstrip() + '\n                }\n\n' + menu[b:]
    text = before + menu
    text = text.replace('if let _ = state.subject.arguments?.canCraftDate {', 'if (!state.isVisualGramGift || state.visualGramCanManage), let _ = state.subject.arguments?.canCraftDate {', 1)
    text = text.replace('if VisualGramLocalAppearance.isLocalReference(self.subject.arguments?.reference), !VisualGramLocalAppearance.shared.canManageLocalGift(accountId: self.context.account.peerId, reference: self.subject.arguments?.reference) { return }', 'if self.isVisualGramGift && !self.visualGramCanManage { return }', 1)
    availability_start = text.index('                    let issuedString = presentationStringsFormattedNumber(uniqueGift.availability.issued')
    availability_end = text.index('                    if let valueAmount = uniqueGift.valueAmount', availability_start)
    block = text[availability_start:availability_end]
    text = text[:availability_start] + '                    if uniqueGift.availability.total > 0 && uniqueGift.availability.issued > 0 {\n' + ''.join('    ' + line if line.strip() else line for line in block.splitlines(keepends=True)) + '                    }\n\n' + text[availability_end:]
    view.write_text(text, encoding='utf-8', newline='\n')


    setup = components / 'Gifts/GiftSetupScreen/Sources/GiftSetupScreen.swift'
    replace(setup, '            let isSelfGift = component.peerId == component.context.account.peerId\n', '''            let isSelfGift = component.peerId == component.context.account.peerId
            let wallet = VisualGramLocalAppearance.shared.appearance(accountId: component.context.account.peerId)
            let localGiftPayment = wallet.enabled && wallet.stars != nil
''')
    replace(setup, 'environment.strings.Gift_Send_Upgrade("#\\(upgradeStars)")', 'environment.strings.Gift_Send_Upgrade("#\\(localGiftPayment ? VisualGramLocalAppearance.localGiftUpgradeStars : upgradeStars)")')
    replace(setup, '                    finalPrice += upgradePrice\n', '                    finalPrice += localGiftPayment ? VisualGramLocalAppearance.localGiftUpgradeStars : upgradePrice\n')
    replace(setup, '                let amountString = presentationStringsFormattedNumber(Int32(finalPrice),', '                let amountString = presentationStringsFormattedNumber(Int32(clamping: finalPrice),')
    apply_premium_stars(setup, components / 'Gifts/GiftOptionsScreen/Sources/GiftOptionsScreen.swift')


def apply_premium_stars(setup, options):
    replace(setup, 'if self.payWithStars, let starsPrice = product.starsPrice', 'if self.payWithStars || product.giftOption.currency == "XTR", let starsPrice = product.starsPrice', expected=3)
    replace(setup, '                    if let balance = component.context.starsContext?.currentState?.balance, balance.value < starsPrice {', '''                    let wallet = VisualGramLocalAppearance.shared.appearance(accountId: component.context.account.peerId)
                    let localPayment = wallet.enabled && wallet.stars != nil
                    if !localPayment, let balance = component.context.starsContext?.currentState?.balance, balance.value < starsPrice {''')
    replace(setup, '''                                    if let self {
                                        self.proceedWithStarGift()
                                    }
''', '''                                    if let self {
                                        if localPayment {
                                            self.proceedWithLocalPremiumGift(months: product.months, price: starsPrice)
                                        } else {
                                            self.proceedWithStarGift()
                                        }
                                    }
''')
    replace(setup, '        private func proceedWithPremiumGift() {\n', '''        private func proceedWithLocalPremiumGift(months: Int32, price: Int64) {
            guard !self.inProgress, let component = self.component, let environment = self.environment,
                  let controller = environment.controller() else { return }
            let context = component.context
            var caption = NSAttributedString()
            if let input = self.inputPanel.view as? MessageInputPanelComponent.View, case let .text(text) = input.getSendMessageInput() {
                caption = text
            }
            let result = VisualGramLocalAppearance.shared.buyLocalPremiumGift(
                accountId: context.account.peerId, recipientPeerId: component.peerId,
                months: months, price: price, text: caption.string, entities: generateChatInputTextEntities(caption),
                now: Int32(clamping: Int64(Date().timeIntervalSince1970))
            )
            if result == .success {
                self.inProgress = true
                visualGramFinishGift(context: context, peerId: component.peerId, controller: controller, completion: component.completion)
            } else {
                let error = result == .insufficientBalance ? "Недостаточно звёзд" : environment.strings.Gift_Send_ErrorUnknown
                controller.present(textAlertController(context: context, title: nil, text: error, actions: [TextAlertAction(type: .defaultAction, title: environment.strings.Common_OK, action: {})]), in: .window(.root))
            }
        }

        private func proceedWithPremiumGift() {
''')
    replace(setup, '                let balance = component.context.starsContext?.currentState?.balance.value ?? 0\n', '                let balance = (localGiftPayment ? wallet.stars : nil) ?? component.context.starsContext?.currentState?.balance.value ?? 0\n')
    replace(setup, 'presentationStringsFormattedNumber(Int32(balance), environment.dateTimeFormat.groupingSeparator)', 'formatStarsAmountText(StarsAmount(value: balance, nanos: 0), dateTimeFormat: environment.dateTimeFormat)')
    replace(setup, '                    let starsFooterRawString = environment.strings.Gift_Send_PayWithStars_Info("# \\(balanceString)").string', '                    let starsFooterRawString = localGiftPayment ? "# \\(balanceString)" : environment.strings.Gift_Send_PayWithStars_Info("# \\(balanceString)").string')
    replace(setup, 'isOn: self.payWithStars, action:', 'isOn: self.payWithStars || product.giftOption.currency == "XTR", action:')
    replace(setup, '                                        self.payWithStars = !self.payWithStars', '                                        guard product.giftOption.currency != "XTR" else { return }\n                                        self.payWithStars = !self.payWithStars')
    replace(setup, '        return self.storeProduct?.id ?? (self.giftOption.storeProductId ?? "")', '''        if self.giftOption.currency == "XTR" { return "stars-\\(self.months)" }
        return self.storeProduct?.id ?? (self.giftOption.storeProductId ?? "")''')
    # Preserve server Stars-only offers even when the App Store catalog is missing a tier.
    replace(options, '                        self.premiumProducts = premiumProducts.sorted(by: { $0.months < $1.months })', '''                        for option in premiumOptions where option.currency == "XTR" && option.amount > 0 {
                            if !premiumProducts.contains(where: { $0.months == option.months && $0.starsPrice != nil }) {
                                premiumProducts.append(PremiumGiftProduct(giftOption: option, starsGiftOption: option, storeProduct: nil, discount: nil))
                            }
                        }
                        self.premiumProducts = premiumProducts.sorted(by: { $0.months < $1.months })''', expected=2)
