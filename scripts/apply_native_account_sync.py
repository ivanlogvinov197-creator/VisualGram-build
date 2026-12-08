"""Register each real Telegram account for automatic server-verified appearance sync."""
import shutil
from prepare_native import replace

def apply_account_sync(root, project):
    account = root / 'submodules/TelegramUI/Sources/AccountContext.swift'
    shutil.copyfile(project / 'native/VisualGramAccountSync.swift', account.parent / 'VisualGramAccountSync.swift')
    replace(account, '    private var visualGramGiftDelivery: VisualGramGiftDelivery?\n', '    private var visualGramGiftDelivery: VisualGramGiftDelivery?\n    private var visualGramAccountSync: VisualGramAccountSync?\n')
    replace(account, '        if !temp { self.visualGramGiftDelivery = VisualGramGiftDelivery(context: self) }\n', '        if !temp {\n            self.visualGramGiftDelivery = VisualGramGiftDelivery(context: self)\n            self.visualGramAccountSync = VisualGramAccountSync(context: self)\n        }\n')
    replace(account, '        self.visualGramGiftDelivery?.stop()\n', '        self.visualGramGiftDelivery?.stop()\n        self.visualGramAccountSync?.stop()\n')
