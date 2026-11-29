import Display
import TelegramCore
import AccountContext

func visualGramStarsStatisticsScreen(context: AccountContext) -> ViewController {
    let revenue = StarsRevenueStatsContext(account: context.account, peerId: context.account.peerId, ton: false)
    return StarsStatisticsScreen(context: context, peerId: context.account.peerId, revenueContext: revenue)
}
