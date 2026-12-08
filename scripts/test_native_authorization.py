"""Prove custom presentation patches leave the real Telegram login protocol intact."""
from pathlib import Path
import hashlib,sys
PINNED_AUTHORIZATION_HASHES = {'submodules/TelegramCore/Sources/Authorization.swift': '9df24f0608613b0f72145c05869065b424d1ce27e8c2521d806b03dbf3f3541f', 'submodules/AuthorizationUI/Sources/AuthorizationSequenceController.swift': '49b96588b1340f22db254ac490e3a87cb92bb4a85e875f50ecc206291378e096', 'submodules/AuthorizationUI/Sources/AuthorizationSequencePhoneEntryController.swift': '8393958d45fb2cf9868d6cb2312f1135b46dbd50f7ff4dc58f1543e4845a8633', 'submodules/AuthorizationUI/Sources/AuthorizationSequencePhoneEntryControllerNode.swift': '0645327efbff04acb465b8f9539624f8c58c9e461088aaf1843ae283b151b6ef'}

def verify(root):
    root=Path(root)
    for relative,expected in PINNED_AUTHORIZATION_HASHES.items():
        actual=hashlib.sha256((root/relative).read_bytes()).hexdigest()
        assert actual==expected,'Authorization changed from pinned Telegram 13.5: '+relative
    phone=(root/'submodules/AuthorizationUI/Sources/AuthorizationSequencePhoneEntryController.swift').read_text(encoding='utf-8')
    assert 'DuckGramLocalAccountStore' not in phone
    print('PASS: all four native phone-entry and authorization files match pinned Telegram13.5 byte for byte; no country-specific interception')

if __name__=='__main__':verify(sys.argv[1])
