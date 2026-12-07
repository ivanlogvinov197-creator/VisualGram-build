"""Check installed onboarding, persistent completion and analytics opt-out wiring."""
from pathlib import Path
import sys

def verify(root):
    root=Path(root)
    source=(root/'submodules/TelegramUI/Sources/TelegramRootController.swift').read_text(encoding='utf-8')
    helper=source[source.index('    private func presentDuckGramMenuTip()'):source.index('    override public func containerLayoutUpdated(',source.index('    private func presentDuckGramMenuTip()'))]
    for token in ['guard !defaults.bool(forKey: Self.duckGramMenuTipSeenKey)', 'CACurrentMediaTime() + 3.0', 'CACurrentMediaTime() >= readyAt', 'dismissOnOutsideTap: false', 'welcome.view.isUserInteractionEnabled = false', '@litlduck', '@duckkgrambot', 'presentDuckGramMenuTip()', 'onboarding_shown']:
        if token not in helper:raise AssertionError('Missing onboarding contract: '+token)
    if 'set(true, forKey: Self.duckGramMenuTipSeenKey)' in helper:raise AssertionError('Closing welcome must not mark tutorial completed')
    completed='UserDefaults.standard.set(true, forKey: Self.duckGramMenuTipSeenKey)'
    if source.count(completed)!=1:raise AssertionError('Tutorial completion must have one menu-open entry point')
    pos=source.index(completed)
    if 'onboarding_completed' not in source[pos-250:pos] or 'pushViewController(visualGramAppearanceController(context: self.context))' not in source[pos:pos+400]:raise AssertionError('Completion must follow actual menu opening')
    native=(Path(__file__).resolve().parents[1]/'native/VisualGramAppearanceController.swift').read_text(encoding='utf-8')
    toggle=native[native.index('if id == 9915 {'):native.index('guard VisualGramActivation.shared.hasAccess',native.index('if id == 9915 {'))]
    if 'self.settingsRevision.set(0)' not in toggle or 'activeSection.set' in toggle:raise AssertionError('Analytics opt-out must refresh without changing screens or requiring activation')
    if 'actions.settingsRevision.get()' not in native:raise AssertionError('Menu must observe settings refresh')
    print('PASS: installed onboarding, three-second close guard, permanent menu completion and analytics opt-out routing')

if __name__=='__main__':verify(sys.argv[1])
