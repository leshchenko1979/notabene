# notabene

## What this is

A CLI (`nb foo.md`) renders a Markdown file to a **single styled HTML file** in a temp dir, opens it
in the browser, and adds an annotation layer: select text, leave notes, copy the set back out as
markdown to paste into a coding agent. `.html` files work too — opened **as-is** with only the layer
injected. One file, not self-contained: the markdown is parsed **in the page** from four pinned CDN
`<script>` tags, and dictation downloads its model.

`nb <file.md|file.html> [--no-open] [--no-annotate] [--out <path>]`. README owns user-facing
behaviour and the copy-format sample; this file is constraints.

## Why it exists

**An agent writes a doc → you read it in the browser → you tell the agent what's wrong.** The copy
output *is the product* — the one part an agent ever sees; if the format is wrong nothing else
matters. `build()` in `annotate.js` serialises it: `Feedback on <path> (N notes)`, numbered `§
Section` blocks with a 3-space `> "quote"`, `General` last. Format changes belong there and nowhere
else.

A note must survive the agent rewriting the doc, so it is anchored by quoted text, and a table-cell
quote also names its row and column — the table's first column and header row. Style dark mode as
well as light; most reading happens there.

## Project intent

A **small open-source project**, deliberately: the idea is the copy-paste loop above, not a markdown
annotator. Bias toward **light** — no framework, no server, **zero third-party dependencies**:
Python's standard library reads the file, hashes it and inlines local images; the markdown → HTML
step runs in the browser. An added dependency or build step is a scope change: justify it against
that loop. A runtime fetch is not a package dependency but is still a real download — name it in
docs.

**The model is not cached between opens**: 34.69 MiB then 31.87 MiB on the wire across two opens in
one Chromium CDP profile — the 33 MB `en-ru-uk.tzf.gz` re-fetched in full while WASM/VAD/hints came
from disk cache. **Unresolved**: the CDN serves `max-age=600` and revalidates (`304`).

## Layout & the live checkout

| File | Role |
| --- | --- |
| `render.py` | CLI entry: reads + hashes the markdown, resolves `displayPath`, inlines local images into a lookup map, emits the page whose boot script parses the markdown, opens the browser. |
| `styles.css` | Document styling, light + dark via `prefers-color-scheme`. |
| `annotate.css` | Client annotation layer styling. |
| `annotate.js` | Client annotation layer — a plain classic-script IIFE inlined verbatim into the page. |
| `pageBoot.js` | Parser boot: defines `window.__notabenePageBoot(md, images)`, parses with marked + highlight.js from the CDN, falls back to `<pre class="notabene-raw">` on failure. |
| `tinyasr-client.js` | On-device dictation — a classic script ending `window.__notabeneDictate = dictate;`, the page contract. |
| `skills/notabene/SKILL.md` | The render → annotate → apply loop as an installable agent skill. |

**The five assets must stay siblings of `render.py`.** `SCRIPT_DIR = os.path.realpath(__file__)`
(`render.py:23`) and the assets are read at import time (`_read_asset`, `render.py:44-47`), so
copying `render.py` alone exits 1 before argument parsing. With `--inline-js-css` they are inlined
as **text**: none may contain a literal `</script>` (or `<!--`), none can close over module scope,
none may be an ES module (see Landmines). The other four are required and `render.py` exits 1
without them.

`ln -s "$PWD/render.py" ~/.local/bin/nb` is the checkout install and makes edits live with no
install step; nothing is fetched from a package registry, notabene is not published to one, so do
not point anyone at npm. Keep `render.py` executable (it has a shebang); the symlink path breaks
without it.

## Markdown parsing is in the page, from a CDN

The page fetches its own parser; the four tags are pinned and blocking:

| Script (blocking `<script src>`) | Global |
| --- | --- |
| `cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js` | `window.marked`, class `marked.Marked` |
| `cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.13.0/highlight.min.js` | `window.hljs` |
| `cdn.jsdelivr.net/npm/marked-highlight@2.2.4/lib/index.umd.js` | `window.markedHighlight.markedHighlight` |
| `cdn.jsdelivr.net/npm/marked-gfm-heading-id@4.1.5/lib/index.umd.js` | `window.markedGfmHeadingId.gfmHeadingId` |

**`@highlightjs/cdn-assets` is the only working browser build of hljs.**
`highlight.js@11/lib/common.min.js` is a broken Terser output full of `require("./core")` (2.6 KB) —
unusable in a page. Do not switch back.

**Boot and its call share one inline script.** `render.py` emits a single
`<script>{PAGE_BOOT}\nwindow.__notabenePageBoot(mdJs, imgJs);</script>` right after the four tags —
`pageBoot.js` defines the entry point *and* calls it in the same tag; no `async`, no `defer`, so
order is parsing order. `annotate.js` follows in document order and the article must already be
populated when it runs: marks wrap into real text nodes. The parser config (`gfmHeadingId()`,
`markedHighlight({emptyLangClass:"hljs", langPrefix:"hljs language-", highlight})`,
`setOptions({gfm:true, breaks:false})`, the `<img src alt title>` renderer) lives in `pageBoot.js`;
keep a change equivalent.

**The page's own four assets are linked, not inlined, by default.** `styles.css`, `annotate.css`,
`annotate.js` and `tinyasr-client.js` are emitted as `<link>`/`<script src>` pointing at
`ASSET_BASE` — `https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@main/` by default, overridable
with the `NOTABENE_ASSET_BASE` environment variable (point it at a tag or sha for a pinned build;
jsDelivr caches `@main` for 12 h). `--inline-js-css` puts them back in as text — that is the
offline/`file://` mode, and the one that re-enables the `</script>`-in-source rule. Never link from
`raw.githubusercontent.com`: it serves `text/plain` with `X-Content-Type-Options: nosniff`, so the
browser refuses the script.

**The anchors stay valid because the characters never move.** There is no text snapshot: offsets are
computed live from the article (`textIndex()`, `charOffset()`, `annotate.js:142-160`), marking wraps
characters without changing them (`:167-176`), and `rangeFromOffsets()` rebuilds the index per note.
Anything that rewrites the article's text — or walks it without skipping UI nodes (`inUI`) — breaks
every stored anchor.

**Offline is a designed state, not a bug.** If any CDN script failed to load the boot script must
not throw: it catches and puts the raw markdown into `<pre class="notabene-raw">` (with
`--inline-js-css` the layer still mounts on it). Leave that fallback — the alternative is a dead
page and an uncaught error. On the default (linked) path the annotate layer is itself a jsDelivr
request, so a fully offline page is unannotatable — that is what `--inline-js-css` is for.

**The markdown source and image map are JSON literals** with `<` rewritten to `\u003c`
(`json.dumps(x).replace("<", "\\u003c")`), same for the file path — never a `<script
type="text/markdown">` block, which a `</script>` in the source would break.

**The image map is keyed by the href as marked reports it, not as the markdown spells it.** Python
scans the source (inline `![alt](href)` plus `[id]: href` definitions, fenced and code spans
skipped), inlines each local file to a `data:` URI — missing and >20 MB get a stderr note — and
passes a `{href: dataUri}` map. marked normalises hrefs, so the scan runs `normHref` the same way; a
key mismatch fails silently as a pass-through.

**`--no-annotate` keeps the CDN + boot** — it drops only the annotation layer; **html mode is
untouched**: no CDN, no boot, the page opens as-is with the layer injected.

## Design decisions

**Notes persist, keyed by a hash of the markdown source, not the file path.** `render.py` stamps
`data-md-hash` on `<body>` and the client stores notes in `localStorage` under it, so restore only
runs against a byte-identical document. The first version had **no persistence** and that was wrong:
a doc left open for hours is normal, the browser discards the background tab, and every note is
silently gone. A simplification may drop the UI, not the restore path. The store prunes entries
older than 30 days and keeps the newest **40 documents** (`MAX_AGE`/`MAX_DOCS`, `annotate.js:26-27`,
enforced `:340-350`).

**The copy header's path is one the agent can act on.** `data-md-file` is relative to the `nb`
invocation's cwd, absolute when the file is outside it — so images must be `data:` URIs: the page
lands in a temp dir where relative paths would dangle.

**html mode is string surgery, not parsing.** `<meta charset="utf-8">` when the page declares none,
a `<base>` for relative assets (the client compensates on `#links`), a dataset bootstrap, and the
style/script block spliced before `</body>`.

**The annotation UI owns its palette.** `ANNOTATE_CSS` uses only `--anno-*` variables in its own
`:root`, mirroring styles.css (update both when theming), so the layer drops into arbitrary host
HTML without inheriting its colours.

**Agents must stay read-only against the doc** — editing the `.md` under an open page changes the
hash (killing persistence) and shifts every anchor mid-comment. Applying proposed diffs is an
explicit, terminal act.

**Dictation is on-device, and off the dependency list.** The composer's **Dictate** button runs
tinyasr as WebAssembly in the page — audio never leaves the machine. Recognition is
**single-threaded on purpose**: the threaded build needs `SharedArrayBuffer`, i.e. cross-origin
isolation, which from a static file needs a service worker — infrastructure this project refuses.
Engine assets (WASM, VAD, optional hints; 2.8 MiB), the model (31.9 MiB) and the language-ID blob
(`tinylid.bin.gz`, 3.9 MiB, lazily after boot) come from `https://dkaraush.github.io/tinyasr`, never
vendored, the model again on every open; engine and tinylid each run in their own Worker built from
a Blob URL.

**The language is detected, not fixed.** `en-ru-uk.tzf` is the model and its three languages are the
candidates; the client starts in `"en"`. While an utterance runs it keeps every 16 kHz chunk and
asks **tinylid** (spoken-language ID; same wasm, own instance and model blob) at 1/2/5/10/20 s of
**speech** (`LID_AT`; `speechOnly()` strips frames under the mic's noise floor). A differing verdict
drops the session, opens one in the detected language and **replays the recording so far** with
`reset: true` — live text is replaced, not appended; a language outside `LANGS` is never switched
to. Override: `window.NOTABENE_DICTATE = {lang: "ru"}` pins one, `{auto: false}` turns detection
off. **A switch costs a replay, and the wasm is slower than realtime** — 9.9 s of audio took **12.3
s** of wasm (~1.2× realtime), so the live line lags the mic for the rest of that sentence. Once per
switch; the words are the same either way.

**It starts with the box, transcribes live, and stops when you take over.** Opening the composer
presses Dictate itself (`micBtn.click()`); the permission prompt — once per page — is the only gate.
An AudioWorklet resamples the device-rate mic to 16 kHz and posts 640-sample (40 ms) pieces into an
open tinyasr **session**; `partial` events drive the live line, and at Stop the words settle into
the textarea at the caret through `dictSlot` — `dictSlot.show()` writes `ta.value` and toggles
`saveBtn.disabled` directly (`annotate.js:745`, `:770`, slot built `:707-728`); `save()` (`:662`) is
the **Add note** handler, not this path. Clicking into the textarea, typing, or Stop ends the
utterance, and a takeover keeps the box as the user left it — the late final transcript is discarded
rather than written over a stale pre-snapshot. Speech before the model lands is queued with a MB/%
bar in `[data-dl]`; a first dictation never waits for tinylid.

**One MediaStream per page, not per press.** Stream, AudioContext and worklet are cached in the
module; `getUserMedia` runs once (measured: one call across two presses, track still `live` after
Stop), and only a track that has *ended* makes the client ask again. Across opens the grant is
Chrome's **per-origin** policy: `http://localhost` remembers it, `file://` does not. If the mic is
denied, the button says so and the layer keeps working.

## Symbol map (`annotate.js`, unless noted)

| Name | What it is |
| --- | --- |
| `inUI` `:70` | true inside the layer's own DOM — hard-coded selector `.anno-panel, .anno-composer, .anno-pill, .anno-fab, .anno-toast`; a new text-bearing element must be added or it re-anchors notes onto itself |
| `charOffset` `:142`, `textIndex` `:149` | Range offset from the article's start; live walk of its text nodes → `{node, start}` list, skipping `inUI` |
| `rangeFromOffsets` `:173` | rebuilds the index and returns a Range for a stored anchor; per note |
| `ordered` `:372`, `setActive` `:382`, `render` `:398` | document-order notes; the active note; redraw of the panel (empty-state copy carries the `⌘K` hint, `:411-416`) |
| `build` `:475`, `copy` `:502` | serialises the copy-format block — the product; puts it on the clipboard |
| `openComposer` `:607`, `closeComposer` `:596` | the composer's life: creates the DOM, presses Dictate, drops pending marks |
| `save` `:662`, `addNote` `:244` | the **Add note** handler (trims, promotes `pending` marks) and the note record `{id, text, marks, fresh, quote, anchor, section, cell}` (`:247-255`) |
| `dictSlot` `:684`, `dictStart` `:707` | the caret-positioned span dictation writes into; `dictSlot.show(text)` replaces `ta.value` |
| keydown `:826-836` | the shortcut registry: `mod+K` opens the composer, `Esc` unwinds composer → pill → panel. `:294` and `:811` are textarea-scoped listeners that swallow keys while typing, so a global shortcut cannot live there |

## Landmines

These are real bugs that were hit and fixed.

**Never read a quote from a Range after wrapping or `normalize()`.** Unwrapping calls
`parent.normalize()`, merging the text nodes a Range's boundaries point at and silently truncating
the quote — the UI looks perfect while the copy output is wrong. Capture quote, geometry and anchor
*before* any DOM surgery; `save()` promotes the pending marks in place.

**Anything clickable that opens the composer must `stopPropagation()`.** The document click handler
treats a click outside the composer as "close it".

**When the article is `<body>` (html mode), the panel's text is inside it.** The sidebar shows each
note's quote, so a restore that walks all text nodes finds the quote twice and re-anchors marks onto
the panel itself. `textIndex()` must skip UI nodes (`inUI`), and so must anything else reading
document text.

**Inline `<code>` needs `:has()` for continuous highlights:** a `<mark>` around the text cannot
reach the code element's own padding — `:not(pre) > code:has(mark.anno)`.

**`tinyasr_file_*` is a trap; use the session API** — the file API consumes the whole recording and
commits **zero words**, no error. `tinyasr_session_new`/`push`/`finish` streams `partial`
(`open`/`tail` word lists), `commit` and `eou` (measured: complete from `partial`s at 11.8 s,
`commit`'s 7 words at 19.1 s); `partial` replaces the in-flight line, `commit` clears it.

**The AudioWorklet module must load from a `data:` URL, not a `blob:` URL** — over `file://`
Chromium rejects the blob ("Unable to load a worklet's module.") and dictation dies at the press.
The **AudioContext must be created at the device rate**, not 16 kHz: a 16 kHz context over a 48 kHz
input delivers silence on some setups; the worklet downsamples.

**The "raw mic is silent, ask again with processing" probe must be per page, and the stream is never
stopped on Stop** — a `getUserMedia` retry per utterance re-triggers the permission path mid-note
(measured: 2 calls for 2 utterances) and stopping the tracks forces a fresh prompt on the next
press.

**The browser assets are plain classic scripts, never ES modules.** An ES module cannot be inlined
into a `<script>` tag — its `export`/`import` is a SyntaxError nothing catches, and no build step
exists to catch it earlier; that one line is the whole cause of the plain-files architecture. Keep
`tinyasr-client.js` ending with `window.__notabeneDictate = dictate;`.

**A missing `tinyasr-client.js` makes dictation vanish, not fail** — `render.py` reads it with
`try`/`except OSError` returning `""` (stderr warning), so nothing else notices. The tinyasr CDN is
likewise soft: CORS `*`, no SLA.

**The dictation error labels are a message regex.** "Mic blocked" vs "Dictation failed" is decided
by matching the error text (`annotate.js:782-785`: `/AudioWorklet|fetch|network|HTTP/` is the
engine's fault, `NotAllowed|Permission|denied|NotFound|…` the mic's), and a third label `"Failed"`
is written on the final-callback error path (`:751`). Rename or restyle them in all three places.

**A dangling `--out` silently falls back to a temp dir.** `--out` with nothing after it is ignored
(`render.py:329-333`) and the render lands in `tempfile.mkdtemp(prefix="nb-")` (`:441-444`) — the
path you asked for is not the one you were handed. Check the printed path.

## When you change notabene itself

**A user-facing behaviour change lands in three places.** `README.md`, the skill, and the
JS-generated hint strings — the shortcut list is published in `annotate.js:411-416` (empty panel),
`:533` (selection pill) and `:642` (the composer's `⌘↵ to save · Esc to cancel`). Change one and the
others lie.

**A new UI affordance is a checklist, not an edit.** Class names come from JS, styles live in
`annotate.css`; a new element must be considered for the `@media (print)` hide list
(`annotate.css:249-253`), both `(pointer: coarse)` blocks (`:63-66`, `:265-269` — pill, panel, the
composer textarea's 16px and `.anno-hint`, since a phone has no `⌘`), and — if it carries text —
`inUI()`'s hard-coded selector (`annotate.js:70`).

**Commits:** scoped lowercase subject, prose body that names *why* and names what was deleted, not
only what was added. No generated trailers.

## Testing

`python3 -m unittest discover -s tests` covers the Python side — asset modes, the href scanner,
the JSON escaping — in 0.04 s. The browser behaviour has no unit tests: verify it by driving a
real browser, because the selection/Range handling is where bugs live. Playwright **blocks
`file://`**, so serve over http:

```sh
python3 render.py README.md --no-open --out demo.html
python3 -m http.server 8731     # then drive http://localhost:8731/demo.html
```

A markdown render needs the four CDN scripts, so a no-network sandbox shows the `<pre>` fallback:
block `cdn.jsdelivr.net` to exercise it and assert zero page errors, otherwise assert the parsed
article (headings with `id`s, `<table>`, `hljs` spans, `data:` images). Always exercise a selection
**spanning element boundaries** (starting inside `<code>`, ending inside `<strong>`), and check the
clipboard output, not just that the UI looks right.

Touch needs its own pass: a **phone selection never fires `mouseup`**. Android turns the range with
native handles whose motion arrives as `selectionchange`, so the pill is revealed by a debounced
`selectionchange` listener; touch also hides the keyboard hints (the pill's `anno-kbd` in JS, the
composer's `anno-hint` in CSS), sizes the pill for a finger and forces the textarea to 16px (under
that, mobile browsers zoom on focus). Drive it with `has_touch=True, is_mobile=True` at 390x844 and
set the range programmatically — mouse drag cannot reproduce handles. Dictation headless needs
`--use-fake-device-for-media-stream --use-fake-ui-for-media-stream --use-file-for-fake-audio-capture=/tmp/note.wav`
(16 kHz mono); the default fake device emits a sine tone and the recognizer correctly answers
**“Heard nothing”**. For dark-mode screenshots:
`sed 's/(prefers-color-scheme: dark)/(min-width: 0px)/g' demo.html > demo-dark.html` — and the
shots in `docs/` predate dictation.

## Deliberately not built

- **A server / live-reload** — it rewrites the `.md` under the open page, changing the
  hash and shifting every anchor.
- **Inline agent replies in each thread** — `claude -p --resume <id> --fork-session`
  works (verified), but ~$0.25 per reply against a 148K transcript is the blocker.
- **Re-anchoring notes onto a rewritten doc** — the hard problem the content-hash design
  avoids; only attempt it once a note can be matched after the hash changes.
