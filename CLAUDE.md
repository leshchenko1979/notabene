# notabene

## What this is

A CLI (`md foo.md`) that renders a Markdown file to a **single styled HTML file**
in a temp dir and opens it in the browser. The page carries an annotation layer:
select text, leave notes, then copy the set back out as markdown to paste into a
coding agent. `.html` files work too: opened **as-is** with only the annotation
layer injected. The HTML is one file, but not self-contained: the markdown is
parsed **in the page**, from four pinned CDN `<script>` tags (see
§Markdown parsing), and dictation downloads its model.

`md <file.md|file.html> [--no-open] [--no-annotate] [--out <path>]`. The README
owns user-facing behaviour and the copy-format sample; this file is constraints.

## Why it exists

**An agent writes a doc → you read it in the browser → you need to tell the
agent what's wrong.** So the copy output *is the product*: the one part an
agent ever sees; if the format is wrong nothing else matters. `build()` in
`annotate.js` serialises it — `Feedback on <path> (N notes)`, numbered
`§ Section` blocks with a 3-space `> "quote"`, `General` last. Format changes
belong there and nowhere else.

The output is **quote-anchored, never line-numbered** — quoted snippets survive
the agent rewriting the doc, line numbers don't — and a table-cell quote also
names its row and column, read from the table's first column and header row,
because a bare `"42%"` locates nothing. Style dark mode to the same standard as
light; most reading happens there.

## Project intent

A **small open-source project**, deliberately: the idea is the copy-paste loop
above, not a markdown annotator. Bias toward **light** — no build step, no
framework, no server, and **zero third-party dependencies**: Python's standard
library only reads the file, hashes it and inlines local images; the markdown →
HTML step runs in the browser. The whole thing is `render.py` plus a handful of
plain CSS/JS assets that are read and inlined. An added dependency or build step
is a scope change: justify it against that loop.
A runtime fetch is not a package dependency but is still a real download — name
it in docs.

**The model is not cached between opens.** Measured over two opens in one
Chromium profile (CDP `Network.loadingFinished`): open 1 paid 34.69 MiB on the
wire, open 2 paid 31.87 MiB — `en-ru-uk.tzf.gz` re-fetched in full (33,419,492
B) while WASM (304,485 B), VAD (1,938,141 B) and paragraph hints (715,480 B)
came from disk cache. **Unresolved**: the CDN serves
`cache-control: max-age=600` and revalidates (`304`) on `If-None-Match`, so
expiry alone could explain it.

## Layout & the live checkout

| File | Role |
| --- | --- |
| `render.py` | CLI entry. Reads + hashes the markdown, resolves the display path, inlines local images into a lookup map, emits the page whose boot script parses the markdown, opens the browser. Python 3 stdlib only. |
| `styles.css` | Document styling, light + dark via `prefers-color-scheme`. |
| `annotate.css` | Client annotation layer styling. |
| `annotate.js` | Client annotation layer — a plain classic-script IIFE inlined verbatim into the page. |
| `pageBoot.js` | Page-side parser boot: defines `window.__notabenePageBoot(md, images)`, parses the markdown with marked + highlight.js from the CDN, falls back to `<pre class="notabene-raw">` on failure. |
| `tinyasr-client.js` | On-device dictation — a classic script (no `export`/`import`) ending with `window.__notabeneDictate = dictate;`, the page contract. |

The browser assets are plain files, not modules: `render.py` reads
`styles.css`, `annotate.css`, `annotate.js`, `pageBoot.js` and
`tinyasr-client.js` and inlines them into the page as text. None may contain a
literal `</script>` (or `<!--`), and none can close over module scope;
`annotate.js` is already an IIFE, and `tinyasr-client.js` is already a classic
script with no ESM keywords.

`ln -s "$PWD/render.py" ~/.local/bin/md` is the README's checkout install, and
makes edits live with no install step — it is the whole install, because the CLI
uses only the Python 3 standard library and there is nothing to fetch from npm
or pip (parser deps live at the CDN URLs above). notabene is not published to
any registry; the `@dahbiahmed/mdopen` package on npm is upstream 0.3.0 without
dictation — do not point anyone at it. Keep `render.py` executable (it has a
shebang); the symlink path breaks without it.

## Markdown parsing is in the page, from a CDN

The CLI has **no third-party dependencies**. Python reads the file, hashes it,
resolves `displayPath`, and inlines local images into a lookup map; the
markdown → HTML step runs in the browser, so the page itself fetches its parser:

| Script (blocking `<script src>`, pinned) | Global |
| --- | --- |
| `cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js` | `window.marked`, class `marked.Marked` |
| `cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.13.0/highlight.min.js` | `window.hljs` |
| `cdn.jsdelivr.net/npm/marked-highlight@2.2.4/lib/index.umd.js` | `window.markedHighlight.markedHighlight` |
| `cdn.jsdelivr.net/npm/marked-gfm-heading-id@4.1.5/lib/index.umd.js` | `window.markedGfmHeadingId.gfmHeadingId` |

**`@highlightjs/cdn-assets` is the only working browser build of hljs.**
`highlight.js@11/lib/common.min.js` on jsDelivr is a broken Terser output full of
`require("./core")` (2.6 KB) — unusable in a page. `cdn-assets` is the same
library packaged for the browser. Do not switch back to `highlight.js/lib/…`.

**The four tags are blocking and come before the boot script.** No `async`, no
`defer`: `pageBoot.js` is inlined as a plain script right after them and defines
`window.__notabenePageBoot`, then a second inline script calls it with the
markdown and image map; so order is guaranteed by parsing order, not by a
promise. `annotate.js` comes after the boot script in document order and
snapshots the article's text, so the article must already be populated when it
runs — that is what makes the character-offset anchors work.

The exact parser config is: `gfmHeadingId()` +
`markedHighlight({emptyLangClass:"hljs", langPrefix:"hljs language-",
highlight})` + `setOptions({gfm:true, breaks:false})` + the image renderer
producing `<img src alt title>`. If you change it, change it in `pageBoot.js`
and keep the config equivalent.

**Offline is a designed state, not a bug.** If any CDN script failed to load the
boot script must not throw: it catches, clears the article and puts the raw
markdown into `<pre class="notabene-raw">`. The text is still readable and the
annotation layer still mounts on it (its walking skips nothing special — the
`<pre>` is just text). A future agent seeing that fallback in a diff should
leave it: the alternative is a dead page and an uncaught error. Never rethrow
there.

**The boot script is a plain asset plus a generated call.** `pageBoot.js` is
inlined verbatim and defines `window.__notabenePageBoot`; `render.py` then emits
`window.__notabenePageBoot(mdJs, imgJs);`. Like every inlined asset it must
never contain a literal `</script>` and cannot close over module scope. The
markdown source and the image map are serialised as JSON literals with `<`
rewritten to `\u003c` (`json.dumps(x).replace("<", "\\u003c")`) — not inside a
`<script type="text/markdown">` block, which a `</script>` in the source would
break. Same escaping for the file path.

**The image map is keyed by the href as marked reports it, not as the markdown
spells it.** Python scans the source (inline `![alt](href)` and `[id]: href`
definitions, skipping fenced/code spans so a code sample never triggers a
spurious stderr warning), inlines each local file to a `data:` URI, and passes
a `{href: dataUri}` map. The page's renderer looks the href up; a miss is
dropped through unchanged — which is exactly the mirror of "remote/data:/missing
paths pass through" (missing and >20 MB get a stderr note from Python). marked
normalises hrefs (strips `<…>`, unescapes `\`-escapes) before handing them to
the renderer, so the Python scan does `normHref` the same way; a key mismatch
fails silently as a pass-through, not an error.

**`--no-annotate` keeps the CDN + boot** — it only drops the annotation layer.
**html mode is untouched**: no CDN, no boot, the page is opened as-is with the
layer injected.

## Design decisions

**Notes persist, keyed by a hash of the markdown source, not the file path.**
`render.py` stamps `data-md-hash` on `<body>` and the client stores notes in
`localStorage` under it, so restore only runs against a byte-identical
document — edit the doc and the notes are stale by definition. The first
version had **no persistence** and that was wrong: leaving a doc open for hours
is normal, the browser discards the background tab, and every note is silently
gone (`beforeunload` doesn't catch tab discard). Keep it; a simplification may
drop the UI, not the restore path.

**The copy header's path is one the agent can act on.** `data-md-file` is
relative to the `md` invocation's cwd, absolute when the file is outside it.
Local images become `data:` URIs at render time because the page lands in a temp
dir where relative paths would dangle; remote URLs pass through. The markdown
source is not touched: Python scans it for image hrefs (inline `![…](href)` plus
`[id]: href` definitions) and hands the page a lookup map, and the page's
renderer swaps a mapped href for its data: URI, passing everything else through.
A map miss is not an error — it is the pass-through case (remote, already-data:,
missing file, too-large file).

**html mode is string surgery, not parsing.** `<meta charset="utf-8">` when the
page declares none, a `<base>` for relative assets (the client compensates on
`#links`), a dataset bootstrap, and the style/script block spliced before
`</body>` — nothing else about the page can change.

**The annotation UI owns its palette.** `ANNOTATE_CSS` uses only `--anno-*`
variables in its own `:root`, mirroring styles.css (update both when theming),
so the layer drops into arbitrary host HTML without inheriting its colours or
clobbering its CSS variables.

**Anchors are character offsets into the article's text.** Wrapping in `<mark>`
splits text nodes but never changes the characters, so an offset survives any
number of highlights. Offsets are storable; node paths are not.

**Agents must stay read-only against the doc.** Editing the `.md` under an open
page changes the hash (killing persistence) and shifts every anchor
mid-comment. A future agent integration replies in threads and proposes diffs;
applying them is an explicit, terminal act that ends the review pass and
re-renders.

**Dictation is on-device, and off the dependency list.** The composer's
**Dictate** button runs tinyasr as WebAssembly in the page — audio never leaves
the machine. Recognition is **single-threaded on purpose**: the threaded build
needs `SharedArrayBuffer`, i.e. cross-origin isolation (COOP/COEP headers), and
the only way to set those from a static file is a service worker —
infrastructure this project refuses. Engine assets (WASM, VAD, optional
paragraph hints; 2.8 MiB), the model (31.9 MiB) and the language-ID blob
(`tinylid.bin.gz`, 3.9 MiB, fetched lazily after the engine boots) come from
`https://dkaraush.github.io/tinyasr`, never vendored, the model again on every
open (see Project intent). The engine and tinylid each run in their own Worker
built from a Blob URL.

**The language is detected, not fixed.** `en-ru-uk.tzf` is the model and its
three languages are the candidates; the UI calls `D.listen(null, …)` and the
client starts in `"en"`. While an utterance runs the client keeps every 16 kHz
chunk and asks **tinylid** (spoken-language ID, the same wasm as the
recognizer, its own instance, its own model blob) at 1/2/5/10/20 s of
**speech** (the demo's `LID_AT`; `speechOnly()` strips frames under the mic's
noise floor so pauses never reach it). A verdict at or above that row's
confidence that differs from the running language drops the session, opens a
new one in the detected language and **replays the recording so far** with
`reset: true`, so the live text is replaced, not appended. A language outside
`LANGS` is not switched to (the model cannot decode it). At Stop, if no check
already confirmed the language, tinylid sees the whole speech (0.5–30 s) — a
sure answer switches, an unsure one only from `LID_MOVE` 0.4.
Override: `window.NOTABENE_DICTATE = {lang: "ru"}` pins one (no detection),
`{auto: false}` turns detection off; nothing else is needed and there is no CLI
flag.

**A switch costs a replay, and the wasm is slower than realtime.** Measured in
Chromium on 40 ms chunks: 9.9 s of audio pushed into a new session took
**12.3 s** of wasm (the whole-utterance replay on a 15 s Russian note), so
after a mid-utterance switch the live line sits well behind the mic for the
rest of the sentence and the corrected text arrives before the final answer.
It happens **once per switch** — a language already confirmed only moves on a
surer answer (`LID_SURE` 0.8), and the replay pushes only what was recorded, so
there is no second full pass. The recognised words are identical either way;
only the timing changes.

**It starts with the box and stops when you take over.** Opening the composer
presses Dictate itself (`micBtn.click()` on creation), so the note is spoken
straight away and the permission prompt — once per page — is the only gate.
Clicking into the textarea, typing, or the Stop button ends the utterance.
A takeover keeps the box as the user left it: the late final transcript is
discarded rather than written over a pre-snapshot that no longer matches, so
typed correction text cannot be clobbered.

**It transcribes live.** An AudioWorklet resamples the device-rate mic to 16
kHz (3-tap average then linear interpolation) and posts 640-sample (40 ms)
pieces; the main thread pushes each into an open tinyasr **session**. `partial`
events are the in-flight guess and drive the live line; the words settle at
Stop, which flushes into the textarea at the caret through the same `save()`
path as typed text. Speech before the model has downloaded is queued (40 ms
chunks) and pushed once it is ready — the fetch starts on the press, in
parallel with the permission prompt — with a MB/% progress bar in `[data-dl]`. The
tinylid blob is **not** part of that progress bar: it is fetched in the
background after the engine boots and a first dictation never waits for it
(until it lands the language stays the default and the checks keep retrying).

**One MediaStream per page, not per press.** The stream (and AudioContext /
worklet) is cached in the module and reused; `getUserMedia` is called once —
measured: one call across two Dictate presses, track still `live` after Stop.
Only a track that has ended (device unplugged, stopped from the browser
toolbar) makes the client ask again. Across page opens the grant is Chrome's
**per-origin** policy: `http://localhost` remembers it, `file://` does not, so
every open asks once — `file://` is a secure context in Chromium
(`isSecureContext` is true, `mediaDevices` exists), it is only the remembered
grant that is missing, and `md` opens the rendered temp file as `file://`.

If getUserMedia is denied, the page has no AudioWorklet, or the fetch fails, the
Dictate button says so ("Mic blocked" / "Dictation failed" plus a toast) and the
annotation layer keeps working.

## Landmines

These are real bugs that were hit and fixed.

**Never read a quote from a Range after wrapping or `normalize()`.** Unwrapping
calls `parent.normalize()`, merging the text nodes a Range's boundaries point
at and silently truncating the quote — the UI looks perfect while the copy
output is wrong. Capture quote, geometry and anchor *before* any DOM surgery;
`save()` promotes the pending marks in place.

**Anything clickable that opens the composer must `stopPropagation()`.** The
document click handler treats a click outside the composer as "close it", so
the click that opens it would immediately close it.

**When the article is `<body>` (html mode), the panel's text is inside it.**
The sidebar shows each note's quote, so a restore that walks all text nodes
finds the quote twice and re-anchors marks onto the panel itself. `textIndex()`
must skip UI nodes (`inUI`), and anything else reading document text needs the
same care.

**Inline `<code>` needs `:has()` for continuous highlights.** A `<mark>` around
the text can't reach the code element's own padding:
`:not(pre) > code:has(mark.anno)`.

**`tinyasr_file_*` is a trap; use the session API.** The file API consumes the
whole recording and commits **zero words** — an empty transcript, no error.
`tinyasr_session_new`/`push`/`finish` on identical audio yields the words and
streams: `partial` (with `open`/`tail` word lists) is the only early event —
measured: the sentence was complete from `partial`s at 11.8 s while `commit`
with its 7 words landed at 19.1 s. `partial` **replaces** the whole in-flight
line, `commit` appends and clears it, `eou` carries only utterance punctuation
(`at`, `p`), never text.

**The AudioWorklet module must load from a `data:` URL, not a `blob:` URL.**
Both work over `http://localhost`; over `file://` Chromium rejects the blob with
"Unable to load a worklet's module." and dictation dies at the press. Measured:
`file://` blob → error, `data:` → OK; `http://` both → OK.

**The AudioContext must be created at the device rate, not 16 kHz.** A 16 kHz
context over a 48 kHz input delivers silence on some setups; the worklet
downsamples instead.

**The "raw mic is silent, ask again with processing" probe must be per page,
and the stream is never stopped on Stop.** A `getUserMedia` retry per utterance
re-triggers the permission path mid-note (measured: 2 calls for 2 utterances
instead of 1), and stopping the tracks forces a fresh prompt on the next press;
only a track that has *ended* is re-acquired.

**The browser assets are plain classic scripts, never ES modules.**
`annotate.js`, `pageBoot.js` and `tinyasr-client.js` are inlined verbatim into
`<script>` tags, so an `export` or `import` is a SyntaxError that kills that
asset at runtime with no build step to catch it. Keep `tinyasr-client.js` ending
with `window.__notabeneDictate = dictate;` — that is the page contract the
composer looks for. Never write a literal `</script>` in any asset.

**A missing `tinyasr-client.js` makes dictation vanish, not fail.** `render.py`
reads it with a `try`/`except OSError` returning `""` (and warns on stderr), so
the page renders with no dictation at all; nothing else notices. The core assets
(`styles.css`, `annotate.css`, `annotate.js`, `pageBoot.js`) are required —
`render.py` exits 1 if one is missing. The tinyasr CDN is likewise a soft
dependency: CORS `*`, no SLA, and a moved host or renamed model surfaces only as
"Dictation failed" at the press.

## Testing

There are no unit tests. Verify by driving a real browser — the selection/Range
handling is where bugs live, and it cannot be checked by reading the code.
Playwright **blocks `file://`**, so serve the render over http (also what
`getUserMedia` needs):

```sh
python3 render.py README.md --no-open --out demo.html
python3 -m http.server 8731     # then drive http://localhost:8731/demo.html
```

A markdown render also needs the four CDN scripts to load, so a sandbox with no
network shows the `<pre>` fallback instead of a parsed article. Block the CDN
routes (`cdn.jsdelivr.net`) to exercise that fallback on purpose and assert zero
page errors; otherwise let it through and assert the parsed article (headings
with `id`s, `<table>`, `hljs` spans in a fenced code block, `data:` images).

Always exercise a selection **spanning element boundaries** (starting inside
`<code>`, ending inside `<strong>`) — single-text-node selections pass while the
real cases fail. Then check the clipboard output, not just that the UI looks
right.

Touch needs its own pass: a **phone selection never fires `mouseup`**. Android
turns the range with native handles whose motion arrives as `selectionchange`
(and `touchend` when the gesture *starts*, or not at all), so the pill is
revealed by a debounced `selectionchange` listener and touch hides the
keyboard hint, sizes the pill for a finger and forces the textarea to 16px
(under that, mobile browsers zoom the page on focus and unscale the layout
mid-typing). Drive it with `has_touch=True, is_mobile=True` at 390x844 and
select by setting a range programmatically — Playwright's mouse drag cannot
reproduce handle dragging, so it only proves the desktop path.

To screenshot dark mode, rewrite the media query rather than hand-copying
tokens (the query is `prefers-color-scheme: dark`):

```sh
sed 's/(prefers-color-scheme: dark)/(min-width: 0px)/g' \
    demo.html > demo-dark.html
```

To drive dictation headless, Chromium needs the fake media device and a WAV to
play down it (16 kHz mono is plenty; `.ogg` has to be converted first):

```sh
chrome --use-fake-device-for-media-stream --use-fake-ui-for-media-stream \
       --use-file-for-fake-audio-capture=/tmp/note.wav
```

Chrome's default fake device emits a sine tone, and the recognizer correctly
answers **“Heard nothing”** — that is the right verdict on a tone, not a bug.

## Deliberately not built

- **A server / live-reload.** Rejected: a live-reload rewrites the `.md` under
  the open page, changing the hash and shifting every anchor.
- **Inline agent replies in each thread.** Wanted, not built.
  `claude -p --resume <id> --fork-session` gives a separate process a copy of
  that session's context (verified), but ~$0.25 per reply against a 148K
  transcript is the blocker, and real sessions run far larger.
- **Re-anchoring notes onto a rewritten doc.** The hard problem the content-hash
  design avoids. Only attempt it if a note can be matched after the source hash
  changes; today it cannot.
