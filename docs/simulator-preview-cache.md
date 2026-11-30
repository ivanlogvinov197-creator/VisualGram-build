# Simulator preview cache

Run `Build native Telegram client` with `simulator_preview=true`.

* Unchanged source and toolchain: decrypt and verify the saved Simulator app,
  skip the Telegram checkout, private build configuration, signing and compilation.
* Changed source: restore the compatible Bazel disk cache, build, save both caches
  **before** starting the interactive preview. The first run is cold.
* Set `rebuild_simulator=true` to test a compilation with the Bazel cache even when
  a saved application exists. Leave it false for normal preview launches.

The app key includes native files and preparation/patch scripts, Xcode build version, macOS,
architecture, pinned upstream, configuration and a fingerprint of private build
inputs. Bazel can restore across source changes, but not across incompatible
toolchains or private configurations. Changing the build number still invalidates
version-related build actions as intended.

Preview streaming helpers, tests and documentation can change without rebuilding
the unchanged app. The original v1 app cache is reused only after comparing all
of its app input Git blobs against the current revision.

Only encrypted archives are uploaded to the GitHub cache service, using the
existing `IPA_EXPORT_PASSWORD`. No Simulator user data, accounts, keychains,
signing assets or configuration files are cached. Raw archives are deleted after
encryption/decryption. Bazel cache contents are bounded to 6 GiB before saving;
GitHub may evict old entries and a missing cache falls back to compilation.

The saved app is CRC checked, its manifest and SHA-256 verified, and its platform
must be iPhoneSimulator. A device IPA cannot be reused here. A cache hit alone
does not prove runtime health: verify a real Simulator frame in the browser.

Local helper checks: `python3 scripts/test_simulator_cache.py` with OpenSSL 3.
Use `PREVIEW_OPENSSL` to select its executable when necessary. Workflow syntax:
`actionlint .github/workflows/telegram-native.yml`.
