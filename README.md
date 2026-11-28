# Stanene Browser

A macOS browser, free to [download](https://stanene.comonad.co.uk), with a Rust + [gpui](https://github.com/zed-industries/zed/tree/main/crates/gpui)
shell over Chromium, embedded through CEF 158. Each page is Chromium's own native
view inside a gpui window, so scrolling, resizing, input and rendering are
Chromium's, and the sidebar and everything around the page are gpui's.

Started from [bokuweb/gpui-cef](https://github.com/bokuweb/gpui-cef) (MIT OR Apache-2.0).
Icons are [Tabler Icons](https://tabler.io/icons) v3.49.0 (MIT, see `app/assets/icons/LICENSE`).

- [docs/release.md](docs/release.md): release builds, signing, notarizing, the
  Keychain switch, updates, bumping CEF, passkeys.
- [docs/codecs.md](docs/codecs.md): building CEF with H.264, AAC and HEVC.

## Run it

```sh
brew install cmake ninja just
just doctor       # checks the prerequisites
just run          # builds, assembles target/bundle/stanene-browser.app, opens it
```

| | Why | How |
|---|---|---|
| cmake, ninja | building `libcef_dll_wrapper` | `brew install cmake ninja` |
| gpui | a patched copy of Zed in `vendor/`, not in git | `scripts/vendor-gpui.sh` |
| CEF binaries (~500MB) | downloaded into `$CEF_PATH` by `cef-dll-sys` on the first build | automatic |

**Xcode.app is not required to build.** gpui's `runtime_shaders` feature hands
shader source to Metal at runtime, so `xcrun metal` is not needed. Signing is
another matter, see [docs/release.md](docs/release.md).

On macOS you **must go through the bundle**. CEF locates
`Contents/Frameworks/Chromium Embedded Framework.framework` and
`Contents/Frameworks/<name> Helper.app` through the bundle layout, so a bare
executable from `cargo run` cannot start.

If building `libcef_dll_wrapper` fails with `fatal error: 'atomic' file not found`,
a stale libc++ in `/Library/Developer/CommandLineTools/usr/include/c++/v1` is
shadowing the complete one in the SDK. The `justfile` works around it through
`CXXFLAGS`, but the real fix is reinstalling the Command Line Tools.

## What it does

A sidebar with Spaces, pinned and open tabs that can be renamed, a command bar,
Chrome extensions (Manifest V3), calls that pop out of the page, and videos
that float when their tab is left, on sites where the Picture in Picture
command has floated one before. Links from other apps can be sent to a space
by site, in Settings. A shift-clicked link opens in a little window over the
page, as Arc's Peek. Pinned tabs show the unread count a web app puts in its
title, the command bar answers sums, and copied links leave their tracking
parameters behind. Other work is landing quickly,
so `git log` and the checks in `scripts/smoke_test.py` are the current record.

## How the page fits in

`crates/gpui-cef` is the engine layer. `Webview` is a gpui entity, so it goes in a
layout like anything else, while CEF keeps a native `NSView` on the laid-out rect
and `platform/cef/native.rs` rounds its corners.

The cost of a native view is that **gpui cannot draw over the page**. Anything
shown above it has to be a strip that pushes the page down, a panel window like
the command bar's, or the sidebar.

`STANENE_OSR=1` still renders off-screen and draws the page as a gpui element, through
shared IOSurfaces with `STANENE_CPU_FRAMES=1` as the slower fallback. It is the old
default, kept as an option, and `platform/cef/ime.rs` and `copy.rs` serve only it.

### Settings for development

| Variable | Effect |
|---|---|
| `STANENE_DEBUG_PORT=9229` | Opens Chrome DevTools on that port. Off by default, as any local process could then drive the browser. |
| `STANENE_DEV_BACKGROUND=1` | Opens the window behind whatever is in front. |
| `STANENE_DOWNLOAD_DIR` | Where downloads go, instead of `~/Downloads`. |
| `GPUI_CEF_LOG` | A file for CEF's log. Chromium's CHECK failures land here. |
| `HOME` | Pointing it at a scratch folder gives a throwaway profile. |
| `RUST_LOG` | The app's own logging, on stderr. |

These, `STANENE_DEV_*`, `STANENE_OSR`, `STANENE_CPU_FRAMES` and the `GPUI_CEF_*`
switches (`GPUI_CEF_NO_SANDBOX`, `GPUI_CEF_FAKE_MEDIA`, `GPUI_CEF_INPUT_TRACE`)
work in dev and ad-hoc builds only. A signed release (`xtask release --signed`)
ignores all of them except `RUST_LOG` and `HOME`, `GPUI_CEF_LOG` included (it
would let whoever launches the app choose where CEF writes), and ignores
Chromium switches on its own command line too, such as `--remote-debugging-port`
or `--load-extension`: anyone able to start the app could otherwise read every
session in the profile. `app/src/dev.rs` decides.

The profile lives in `~/Library/Application Support/Stanene Browser/`.

## Extensions

Chrome extensions (Manifest V3) run in Stanene's ordinary tabs. CEF's docs suggest
this cannot work: windowed pages on macOS are forced to Alloy style, and the old
CEF extension API is gone. But CEF always boots Chrome's layer now, so
Chromium's extension system is there, and most of its APIs work on Alloy pages.
What it cannot do is anything that goes through a tab strip or toolbar, which
Alloy pages have none of: `chrome.tabs.query` returns nothing, there is no
current window, and `action.onClicked` never fires.

- `app/src/extensions.rs` installs. Chromium loads extensions only from folders
  and forgets them at exit, so each lives in `Extensions/` in the profile,
  and all are passed as `--load-extension` at launch. The folder is a copy of
  the original with the bridge added.
- `app/src/extensions/shim.js` is the bridge: it runs first in the extension's
  pages and service worker and fills in `tabs`, `windows`, `action` and so on
  from the browser's state. `host.js` is a hidden page per extension, the
  browser's way in. Events travel as runtime messages because those wake a
  sleeping worker.
- `app/src/browser/extensions.rs` is the running side: the puzzle button and its
  list, popups, install prompts, and tab events (found by comparing tabs after
  each change).
- `app/src/extensions/manage.*` is the Manage Extensions page. `chrome://extensions`
  is blocked in Alloy, so this is a page of Stanene's own `stanene-core` extension in
  an ordinary tab, shown as `stanene://extensions`. It talks to the hub through
  `core.js`.
- Each space on a profile of its own has its own extensions, with their own
  data, as in Arc. `Extensions/spaces.json` says which profiles have
  which extension and whether it is on in each. Chromium loads every
  extension into every profile, so there is a hub per profile, with Stanene's
  own extension's page in that profile turning off what it does not have,
  and the bridge, popups and tab ids in that profile too.
- Turning an extension off goes through `chrome.management.setEnabled`, which
  keeps its data. Chromium forgets that at exit, so one off everywhere is left
  out of `--load-extension`, and loaded over the pipe if turned back on.
- The pipe only reaches the main profile. An extension added to a space on
  another profile starts there with the next launch, and Stanene offers to
  restart. The Web Store's own install button is greyed out in every profile
  (`page_scripts/web_store.js`), so installs come through Stanene: the same
  script puts a button of Stanene's over it, in the colors of the tab's space,
  which fetches the extension the page's address names and asks, as Chrome
  does, in a prompt of Stanene's over the page that the page cannot reach
  (`browser/extensions/store_page.rs`, `install_prompt.rs`). It is
  the only way in from the store: if the store's markup changes so the button
  cannot be found, the store's own stays greyed until the script is fixed.
- Chromium tells an extension loaded at launch that it was just installed, every
  launch. The shim keeps the version it last saw in the extension's cache
  storage and passes that on as an update, or not at all.
- `platform/cef/devtools_pipe.rs` installs and removes without a relaunch, over
  `--remote-debugging-pipe` held inside the process: no port is open. The pipe
  alone sets `navigator.webdriver`, which breaks Google sign-in, so
  `--disable-blink-features=AutomationControlled` must stay with it.
- `CefBrowser::GetIdentifier` is **not** the `tabId` for Alloy pages, despite its
  docs. The real one comes from `chrome.debugger.getTargets()`, called by a
  built-in extension (`stanene-core`, the only one with that and `management`),
  matched through each page's DevTools target id.

`app/src/extensions/SECURITY.md` says what the bridge trusts and what it does not. Calls
are checked in the browser against what each extension's manifest declared, and
Web Store packages are checked against their RSA signature.

`activeTab` is the browser's own doing where it can be: pressing an extension
shows it that tab's address and lets it capture it. Chromium only grants the
rest from a toolbar Alloy pages lack (`Extensions.triggerAction` needs a Chrome
window as well), so an extension with `activeTab` and `scripting` gets every
site, and the install prompt says so.

Not there yet: Manifest V2 (Chromium refuses it, and adding one from a folder
offers uBlock Origin Lite and Cookie-Editor in place of uBlock Origin and
EditThisCookie), `permissions.request` for anything not granted at install, a
new icon from `action.setIcon`, and moving a window with `windows.update`.

To try one without a mouse: `STANENE_DEV_EXTENSION=<folder>`,
`STANENE_DEV_STORE_EXTENSION=<id>`, `STANENE_DEV_EXTENSION_OFFER=<folder>`,
`STANENE_DEV_EXTENSION_PRESS=<name>`, `STANENE_DEV_EXTENSION_REMOVE=<name>`,
`STANENE_DEV_EXTENSIONS_MENU=1`, `STANENE_DEV_EXTENSIONS_CLUSTER=1` (or `replay`), `STANENE_DEV_MANAGE_EXTENSIONS=1`.

## Calls (camera, microphone, screen)

Alloy-style CEF browsers have no permission UI and deny `getUserMedia` by
default, so Stanene Browser answers device requests itself
(`platform/cef/media.rs`, `app/src/browser/meeting.rs`):

- A request shows as a strip above the page. "Allow" is remembered per site in
  `site-permissions.json` next to the profile (camera and microphone only;
  screen sharing asks every time, with Stanene's own source picker, since CEF has
  none). "Block" applies once.
- A tab capturing the camera or microphone shows a red mark in its row.
- Leaving a call's tab, for another tab or space, pops the call out into a
  small floating window above every app (`CallWindow`): the page itself, with
  mic, camera, back-to-tab and hang-up buttons. The windowed page moves
  between gpui windows (`Webview::move_to_window`). The mic and camera buttons
  press the call page's own buttons, found by their labels (Meet's
  `data-is-muted`, Zoom's and Teams' aria-labels).

To try it without real devices or the OS permission dialog:

```sh
GPUI_CEF_FAKE_MEDIA=1 STANENE_DEV_CALL=https://webrtc.github.io/samples/src/content/getusermedia/gum/ \
  target/bundle/stanene-browser.app/Contents/MacOS/stanene-browser
```

`STANENE_DEV_CALL` opens the page, allows what it asks for, then opens a second tab
so the call pops out. `STANENE_DEV_BACKGROUND=1` keeps the window from
taking focus. Pointing `HOME` at a scratch folder gives a throwaway profile.

## Testing and typechecking

```sh
just test          # cargo test --workspace, and the Python tests
just smoke         # runs the bundled app and checks it, see below
```

The unit tests cover the pure logic: input translation, URL handling, profile
and settings parsing, and what xtask decides about a bundle. Away from a Mac
they run against the stub backend in `platform/unsupported.rs`:

```sh
cargo test -p stanene-browser -p gpui-cef --lib --bins
cargo test -p xtask
```

To typecheck the macOS build on Linux, `cef/dox` skips CEF's native build. The
`ring` crate needs a copy with its native build stubbed out too, which is not in
this repository:

```sh
cargo --config 'patch.crates-io.ring.path="/path/to/ring"' check \
  --target aarch64-apple-darwin -p stanene-browser --features cef/dox --bins
```

That proves types only. `cargo run -p xtask` does nothing away from a Mac, and
its macOS code is checked the same way with `-p xtask`.

### The smoke test

`scripts/smoke_test.py` needs only Python's standard library. It launches a bundle
with a throwaway `HOME` and Downloads folder, serves a local test site, and drives
pages over CDP through what the audit tried: links, downloads, dialogs, fullscreen,
HTTP auth, permissions, codecs, error pages and a renderer crash.

It also checks what Stanene itself does around the pages, by two means. It runs
commands from the command bar's table, the way the welcome page's buttons do,
through the hidden page of Stanene's own extension. And it reads what Stanene saves in
the throwaway profile: `session.json` for windows and tabs, `ui-preferences.json`
for spaces and pins, `settings.json`. That covers pinning, closing and reopening
tabs, new and private windows, Stanene's own pages, reader mode, zoom, Picture in
Picture, a second launch, links from other apps and the space they are routed to.
The last checks kill the app, quit it and start it again, to see tabs come back.

```sh
python3 scripts/smoke_test.py                       # the dev bundle
python3 scripts/smoke_test.py --bundle "target/release-bundle/Stanene Browser.app"
python3 scripts/smoke_test.py --list
python3 scripts/smoke_test.py --skip mailto         # mailto opens your Mail
```

It prints a table and exits non-zero on a regression. Checks listed in
`EXPECTED_FAILURES` show as `xfail`, never as a pass, and one that starts passing
shows as `FIXED` until it is taken off the list. Results and logs go to
`target/smoke`, and in CI they are uploaded as the `smoke-test` artifact.

It cannot see Stanene's own chrome. gpui is not a CDP target, so a prompt is only
noticed by the page getting shorter, and a toast or a panel window is invisible.
Each command run is in the app's log as `command: <name>`, and with
`RUST_LOG=debug` each toast as `toast: <text>`.
Chromium can treat a covered window as hidden, so on a Mac in use keep it in view.

## Releasing

```sh
just release            # target/release-bundle/Stanene Browser.app, ad-hoc signed
just install            # copies it to /Applications
```

`just release-signed` and `just notarize` need an Apple Developer account. What to
set up, and what to do about your cookies first, is in [docs/release.md](docs/release.md).

## Current limits

- **No H.264, AAC or HEVC** with stock CEF, see [docs/codecs.md](docs/codecs.md).
  Widevine is not there: it takes a licence from Google. Streaming sites (Netflix,
  Disney+ and so on, `app/src/browser/engines.rs`) open in WebKit instead, the
  engine macOS has, where their video plays with FairPlay. Such a tab has its
  own sign-ins and no extensions.
- **Unsigned so far.** Until a Developer ID exists, builds stay on the mock Keychain,
  with cookies under a fixed key, and have no updater.
- **Passkeys** need an entitlement from Apple, see [docs/release.md](docs/release.md#passkeys).
- **Alloy-style pages.** Windowed pages on macOS are forced to CEF's Alloy style, so
  there is no Chrome UI to fall back on, and `chrome://history`, `settings` and
  friends are refused.
- **macOS only.** The app is macOS-specific and the Windows job has been removed
  from CI. `crates/gpui-cef/src/platform/wry` is unmaintained and no longer built.
  Treat it as history.
- **Partly unproven.** The smoke test, the release bundle, signing, notarizing and
  the updater were written away from a Mac: they are typechecked and their logic
  is tested. CI's macOS job runs the smoke test on dev and ad-hoc release bundles
  only, so Developer ID signing, notarizing and the updater first meet reality in
  the first signed release run by hand.

## Implementation notes (the mines that were stepped on)

gpui and CEF both assume they own the foundations of the application, so making
them coexist takes some care. Every item below was found by crashing into it.

### Fighting over NSApplication

There is one `NSApp` per process, and it is instantiated as **whichever class
calls `sharedApplication` first**. Initializing CEF first produces a plain
`NSApplication`, and gpui then crashes because the instance it fetches through
`[GPUIApplication sharedApplication]` has none of its own ivars.

Fix: split initialization in two and let gpui create `NSApp` before CEF is
initialized (`init` then `Runtime::start`).

### CefAppProtocol

CEF and Chromium both CHECK
`[NSApp conformsToProtocol:@protocol(CefAppProtocol)]` and abort with a SIGTRAP if
it fails. gpui's class naturally knows nothing about it — and the protocol only
exists in headers, so it is not even registered with the Objective-C runtime.

Fix: register a protocol of the same name with `objc_allocateProtocol`, add
`isHandlingSendEvent` / `setHandlingSendEvent:` implementations, and swizzle
`sendEvent:` to raise the flag (`platform/cef/nsapp.rs`).

### The message loop

Calling `do_message_loop_work()` while gpui's `App` is borrowed lets gpui's paint
callbacks re-enter from the run loop Chromium spins, which panics with
`RefCell already borrowed`.

On top of that, gpui's foreground executor barely runs tasks while the app is idle
— measured at one tick every one to five seconds. Putting the pump there deadlocks
the whole thing: the pump does not run, so CEF produces no frames, so gpui does not
repaint, so the executor does not run.

Fix: bypass gpui and install a `CFRunLoopTimer` on the main run loop at 60Hz
(`platform/cef/pump.rs`). The callback comes straight from the run loop, so nobody
is borrowing gpui's `App`.

### The child process sandbox

`cef-dll-sys` is built with `USE_SANDBOX=ON` by default. Without a
`cef_sandbox_initialize` call in the helper, the GPU and network child processes
die instantly with `exit_code=5`, and then nothing loads and nothing paints. The
only symptom is a "GPU process exited unexpectedly" line, which makes it easy to
miss.

### Runtime lifetime

Moving `Runtime` into the `Application::run` closure runs `cef_shutdown()` **the
moment the closure returns** — that is, right after startup — killing Chromium
mid-launch with a SIGTRAP.

Fix: make `Runtime` an `Rc`-backed shared handle and pass the closure a clone.

## Layout

```
app/                    the browser
  src/main.rs           startup: CEF around gpui, the Engine global
  src/browser.rs        the window
  src/browser/          the window's features, as further impl blocks
  src/extensions/       the stanene-core extension and the extension bridge
  src/updates.rs        Sparkle
  src/bin/helper.rs     CEF's child process
crates/gpui-cef/        the engine layer
  src/page.rs           public types
  src/platform/cef/     macOS: the CEF backend
    handlers.rs         CEF-side callbacks
    page.rs             dialogs, auth, context menu, downloads, find
    media.rs            permission prompts
    native.rs           the page's NSView
    nsapp.rs            retrofit CefAppProtocol onto NSApp
    pump.rs             drive CEF from a CFRunLoopTimer
  src/platform/unsupported.rs   the stub backend other platforms build against
  src/platform/wry/     Windows, unmaintained
xtask/                  bundling, release, signing, notarizing, installing
  entitlements/         one file per kind of process
  updates.json          the update feed and public key
scripts/                smoke test, codec build, gpui vendoring
docs/                   release and codec routines
```

## License

Stanene Browser is licensed under the [GNU General Public License, version 3](LICENSE).
You may use it, change it and pass it on, and whatever you pass on that is
built from it has to come with its source, under the same license.

Its engine layer, `crates/gpui-cef`, started from
[bokuweb/gpui-cef](https://github.com/bokuweb/gpui-cef), which is MIT OR
Apache-2.0: those licenses and its copyright line are in `licenses/gpui-cef/`.
The vendored copy of Zed's gpui is Apache-2.0, CEF and Chromium are BSD-style,
and the icons are MIT (`app/assets/icons/LICENSE`). gpui depends on Zed's
`ztracing` profiling crates; `scripts/vendor-gpui.sh` swaps them for
`crates/ztracing-stub`, a no-op with the same API, as Zed's crate is too
unless built for profiling.

<!-- upstream-credit -->
## Origin and changes

Stanene Browser is a modified version of [Orbit Browser](https://github.com/emilnator/orbit),
started from upstream commit `77cabd65fe6d3577389350f7aff5e4d75633a937` (v0.1.3) on 2026-11-30.
Comonad Limited changed the name, identifiers, brand assets, update channel and release automation.
A tool renamed upstream commits merged into this repository, each carrying an `Upstream-Commit:` trailer.

Copyright (C) 2026 the upstream authors.
Copyright (C) 2026 Comonad Limited.
Licensed under GPL-3.0-only. Provided with no warranty.
<!-- /upstream-credit -->
