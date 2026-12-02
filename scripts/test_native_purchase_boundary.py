"""Static integration guard for patched 13.5 purchase routing (no Swift compiler)."""
import argparse
from pathlib import Path
import re


def assert_purchase_boundary(source):
    implementation = source[:source.index('// Native message/privacy and currency-confirmation screens; local payment boundary.')]
    assert 'if visualGramLocal && buyGift == nil { return }' in implementation
    assert 'if !visualGramLocal && visualGramBuyLocalGift(' in implementation
    assert 'if !visualGramLocal && uniqueGift.flags.contains(.isOnchainSale)' in implementation
    assert 'if !visualGramLocal, finalPrice.currency == .stars' in implementation
    assert 'else if !visualGramLocal, finalPrice.currency == .ton' in implementation
    assert 'let paysGramsFromWallet = !visualGramLocal && canPayStarsResaleWithWalletGrams(' in implementation
    assert 'tonBalance: visualGramLocal ? (VisualGramLocalAppearance.shared.changes' in implementation
    assert 'VisualGramLocalAppearance.shared.localGramBalance(accountId: context.account.peerId) ?? 0' in implementation
    assert ': (paysGramsFromWallet ? giftGramsBalance(context: context) : nil)' in implementation
    # Both recursive retries retain the local payment boundary. The on-chain
    # helper accepts no such argument, so it must remain outside this rewrite.
    retries = re.findall(r'^\s+buyStarGiftImpl\(\s*context:.*?\n\s*\)', implementation, re.S | re.M)
    assert len(retries) == 2, 'Native recursive retry paths changed'
    assert all('visualGramLocal: visualGramLocal' in retry for retry in retries)
    onchain = implementation[implementation.index('buyStarGiftOnchainImpl('):implementation.index('    let presentationData =')]
    assert 'visualGramLocal:' not in onchain
    quote = implementation[implementation.index('                if paysGramsFromWallet {'):implementation.index('                let commitAction:')]
    assert 'starsResaleWalletGramsQuote(' in quote
    commit = implementation[implementation.index('                let commitAction:'):implementation.index('                let alertController = giftPurchaseAlertController(')]
    assert 'if currency == .ton && paysGramsFromWallet {' in commit
    assert '} else {\n                        action(currency, message, {})' in commit


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    path = args.source / 'submodules/TelegramUI/Components/Gifts/GiftViewScreen/Sources/GiftViewBuyGift.swift'
    source = path.read_text(encoding='utf-8')
    assert_purchase_boundary(source)
    # Prove this guard detects each server-routing regression independently.
    for guard in ['!visualGramLocal && uniqueGift.flags', '!visualGramLocal && canPayStarsResaleWithWalletGrams',
                  'visualGramLocal: visualGramLocal', 'tonBalance: visualGramLocal ?']:
        mutated = source.replace(guard, guard.replace('!visualGramLocal && ', '').replace('visualGramLocal: visualGramLocal', '').replace('tonBalance: visualGramLocal ?', 'tonBalance: true ?'), 1)
        try:
            assert_purchase_boundary(mutated)
        except AssertionError:
            continue
        raise AssertionError('Purchase routing guard failed to detect mutation: ' + guard)
    print('PASS local purchase/server wallet boundary on patched Telegram 13.5')


if __name__ == '__main__':
    main()
