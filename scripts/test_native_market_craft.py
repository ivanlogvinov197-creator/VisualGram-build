"""Guard actual native market-craft selection references and the RPC boundary."""
from pathlib import Path
import sys

def verify(root):
    root=Path(root)
    screen=root/'submodules/TelegramUI/Components/Gifts/GiftCraftScreen/Sources'
    initial='reference: VisualGramLocalAppearance.shared.localCraftReference(accountId: component.context.account.peerId, gift: component.gift) ?? .slug(slug: component.gift.slug)'
    for name in ['GiftCraftScreen.swift','SelectCraftGiftScreen.swift']:
        text=(screen/name).read_text(encoding='utf-8')
        assert text.count(initial)==1,(name,'initial gift lost local instance reference')
    selection=(screen/'SelectCraftGiftScreen.swift').read_text(encoding='utf-8')
    block=selection[selection.index('completion: { [weak self] uniqueGift in'):]
    assert 'let reference = VisualGramLocalAppearance.shared.localCraftReference(accountId: component.context.account.peerId, gift: uniqueGift) ?? .slug(slug: uniqueGift.slug)' in block
    assert 'let giftItem = GiftItem(gift: uniqueGift, reference: reference)' in block
    core=(root/'submodules/TelegramCore/Sources/TelegramEngine/Payments/StarGifts.swift').read_text(encoding='utf-8')
    assert 'guard self.visualGramLocal, references.allSatisfy({ VisualGramLocalAppearance.isLocalReference($0) })' in core
    assert 'guard !references.contains(where: { VisualGramLocalAppearance.isLocalReference($0) }) else { return .fail(.generic) }' in core
    print('PASS: native market/initial craft selection keeps owned local references; server RPC rejects synthetic inputs')

if __name__=='__main__':verify(sys.argv[1])
