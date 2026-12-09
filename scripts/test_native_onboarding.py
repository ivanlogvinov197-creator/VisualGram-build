"""Check installed onboarding, persistent completion and analytics opt-out wiring."""
from pathlib import Path
import sys

def verify(root):
    root=Path(root)
    source=(root/'submodules/TelegramUI/Sources/TelegramRootController.swift').read_text(encoding='utf-8')
    helper=source[source.index('    private func presentDuckGramMenuTip()'):source.index('    override public func containerLayoutUpdated(',source.index('    private func presentDuckGramMenuTip()'))]
    for token in ['guard !defaults.bool(forKey: Self.duckGramMenuTipSeenKey)', 'CACurrentMediaTime() + 3.0', 'CACurrentMediaTime() >= readyAt', 'dismissOnOutsideTap: false', 'welcome.view.isUserInteractionEnabled = false', '@litlduck', 'presentDuckGramMenuTip()']:
        if token not in helper:raise AssertionError('Missing onboarding contract: '+token)
    if 'set(true, forKey: Self.duckGramMenuTipSeenKey)' in helper:raise AssertionError('Closing welcome must not mark tutorial completed')
    completed='UserDefaults.standard.set(true, forKey: Self.duckGramMenuTipSeenKey)'
    if source.count(completed)!=1:raise AssertionError('Tutorial completion must have one menu-open entry point')
    pos=source.index(completed)
    if 'pushViewController(visualGramAppearanceController(context: self.context))' not in source[pos:pos+400]:raise AssertionError('Completion must follow actual menu opening')
    native=(Path(__file__).resolve().parents[1]/'native/VisualGramAppearanceController.swift').read_text(encoding='utf-8')
    if 'Аналитика использования' in native or 'VisualGramCloudSync.shared.record' in native:
        raise AssertionError('Usage analytics must be removed')
    if 'add(9917, 97, "Синхронизация"' not in native or 'if !paidAccess {' not in native:
        raise AssertionError('Missing sync toggle or paid access menu gate')
    if 'Синхронизация и восстановление' in native:
        raise AssertionError('Use the short synchronization title consistently')
    activation_entry='if activeSection == -1 || !hasAccess { add(1000,'
    if activation_entry not in native:
        raise AssertionError('Activation must remain accessible to paid users')
    activation=native[native.index('    func openActivation() {'):native.index('    func form(')]
    if activation.count('if !activation.isPaidAccess {')!=2:
        raise AssertionError('Paid activation dialog must hide code-entry and trial acquisition prompts')
    if 'VisualGramCloudIdentity.localPeerId(accountId: raw)' not in native:
        raise AssertionError('Numeric profile selection must convert real Telegram IDs to local PeerId')
    for bot in ['@duckkgrambot','@duckgrampaybot']:
        if bot not in native:raise AssertionError('Missing official bot '+bot)
    print('PASS: installed onboarding, three-second close guard, permanent menu completion and sync/paid access routing')

if __name__=='__main__':verify(sys.argv[1])
