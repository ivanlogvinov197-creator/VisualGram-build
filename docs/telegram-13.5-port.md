# DuckGram on Telegram 13.5

Upstream: official release-13.5, commit `4334a025cfdfcbf10ed5d98d5f07914797e7c19f`.

The port keeps the existing local appearance store, activation protocol, account
identity and app bundle configuration. No migration resets user gifts or balances.

Changes include the extracted public PeerInfoData module, current wallet/GRAM
signals, new gift transfer arguments, cancellable Stars reaction loading, new
marketplace fields and guards for onchain wallet flows. The Profile V2 switch now selects the native 13.5 ProfileScreen (enabled by default),
with Telegram's server killswitch preserved. Both native and legacy profiles and
Settings share account/target-scoped local display data. Local gifts flow through
the same native gifts context, grid, pinned gift orbits, worn-status filtering and
full gift sheet actions; the upstream orbit physics and rendering are retained.
Contacts follows the official News/Contacts navigation condition. Visual mode no
longer forces the legacy Settings screen.

The primary app icon is a multicolour duck SVG matching the supplied reference.
Its Icon Composer layer no longer uses the monochrome Telegram plane/glass tint.
Alternate Telegram icons remain available.

Ghost mode is adapted to the persisted thread-read and Lean SyncCore paths in
13.5, in addition to presence/typing/media/read paths. Local reads must not be
replayed as network receipts when the mode is disabled later.

Validation is split deliberately: strict clean-source patch application and
static checks run on Windows; Swift model execution, Apple compiler parsing,
full release compilation and codesigning run on the GitHub Mac. A successful
build does not establish device UI or animation correctness; that requires
actual recorded device/Simulator frames.

Audit follow-up: retrying and in-flight media/mention/reaction/read-all receipts
now observe Ghost toggles and settle locally after cancellation. CI runs an
actual SwiftSignalKit retry/cancellation regression and the required upstream
legacy/Lean state-sync suite on an installed general iOS runtime.

Both native chat-list implementations subscribe to local previews. A local
message can promote an existing chat from outside the loaded server window;
its server pin, real unread counters, effective mute and presence are retained.
Missing rows respect pagination bounds, archive membership and pending removal
or history clearing. Until the server row loads, secondary draft/unseen badges
are not reconstructed for these promoted rows. CI executes the installed
selection code against remote promotion, pinning and pagination regressions.

The sync wrapper prints focused XCTest failure details from Bazel test logs on
failure, even when Bazel suppresses the complete output for exceeding its limit.

If GitHub fails to allocate the IPA runner while the sync job is already running,
`resume_sync_run` can compile the IPA in a separate run. The workflow resolves
the original run's source SHA, checks out that exact commit, runs the complete
native preflight and release build, and blocks IPA upload until the referenced
sync job and its actual suite step succeed. The source SHA is checked again
before publication; this input never treats pending or skipped sync as passing.

CI uncovered a race in the upstream screen-counter test harness: its fixed sleep
could finish before the serial queue started the show timer. The sync wrapper
temporarily makes the `shown` helper await the actual matching route callback
with a bounded deadline, retaining every original assertion. Production
`MessageCounterScreens` is unchanged. The test source and Simulator runner
definition are restored in `finally`. A host Swift regression exercises the
actual production class under delayed queue scheduling and rejects a missing
callback. Legacy unread-only mode also carries the immutable request flag so
promoted read chats are excluded, matching the V2 boundary.

Simulator previews now record the fresh isolated device's SpringBoard and an
ordinary unsigned-in application launch before streaming begins. The recording,
two screenshots and capture expectations are uploaded immediately as UI proof;
no account is created, signed in or activated. This verifies only the installed
icon and launch screens. Profile layouts and NFT physics still require recorded
interaction after authentication and are not established by this capture.

Follow-up validation includes actual shared display mapping, account/target isolation,
server immutability, hidden/history gifts, native pinned-orbit selection and worn
exclusion. The first-launch sync test records the actual retry timestamp against
the release timestamp while retaining the 200 ms backoff requirement. No production
sync delays were changed. This release builds a signed device IPA only; Simulator
preview and visual/animation verification were explicitly excluded by the user.
