"""Feed the native Stars statistics screen from the account's selected ledger."""
from prepare_native import replace


def apply_statistics(root):
    core = root / "submodules/TelegramCore/Sources/Statistics/StarsRevenueStatistics.swift"
    replace(core, "    init(topHoursGraph: StatsGraph?, revenueGraph: StatsGraph, balances:", "    public init(topHoursGraph: StatsGraph?, revenueGraph: StatsGraph, balances:")
    screen = root / "submodules/TelegramUI/Components/Stars/StarsTransactionsScreen/Sources/StarsStatisticsScreen.swift"
    replace(screen, "self.stateDisposable = (component.revenueContext.state",
        """self.stateDisposable = (combineLatest(component.revenueContext.state, VisualGramLocalAppearance.shared.changes)""")
    replace(screen, "start(next: { [weak self] state in", "start(next: { [weak self] state, _ in")
    replace(screen, "                    self.starsState = state.stats", """                    if component.peerId == component.context.account.peerId,
                       let local = VisualGramStarsStatistics(appearance: VisualGramLocalAppearance.shared.appearance(accountId: component.context.account.peerId), now: Int32(clamping: Int64(Date().timeIntervalSince1970))) {
                        self.starsState = StarsRevenueStats(topHoursGraph: nil, revenueGraph: local.incomingGraph ?? .Empty,
                            balances: .init(currentBalance: CurrencyAmount(amount: StarsAmount(value: local.balance, nanos: 0), currency: .stars),
                                availableBalance: CurrencyAmount(amount: StarsAmount(value: local.balance, nanos: 0), currency: .stars),
                                overallRevenue: CurrencyAmount(amount: StarsAmount(value: local.received, nanos: 0), currency: .stars),
                                withdrawEnabled: false, nextWithdrawalTimestamp: nil), usdRate: state.stats?.usdRate ?? 0)
                    } else {
                        self.starsState = state.stats
                    }""")
    replace(screen, "        withdrawImpl = { [weak self] in", """        withdrawImpl = { [weak self] in
            guard VisualGramLocalAppearance.shared.visualStarsBalance(accountId: context.account.peerId) == nil else { return }""")
    replace(screen, "        buyAdsImpl = {", """        buyAdsImpl = {
            guard VisualGramLocalAppearance.shared.visualStarsBalance(accountId: context.account.peerId) == nil else { return }""")
