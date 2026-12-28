# mdopen

## What this is

A CLI (`md foo.md`) that renders a Markdown file to a **single self-contained
HTML file** in a temp dir and opens it in the browser. The page carries an
annotation layer: select text, leave notes, then copy the whole set back out as
markdown to paste into a coding agent. `.html` files work too: opened **as-is**
with only the annotation layer injected.

## Why it exists

The loop it serves: **an agent writes a doc → you read it in the browser → you
need to tell the agent what's wrong.** Before the annotation layer, that meant
manually retyping "in the database section, the bit about tenant_id — that won't
work" back into a terminal. Tedious enough that feedback got dropped.

So the copy output *is the product*. It's the only part an agent ever sees. The
UI can be ugly and the tool still works; if the output format is wrong, nothing
else matters. Weigh changes accordingly.

The output is **quote-anchored, never line-numbered**, because quoted snippets
survive the agent rewriting the doc and line numbers don't:

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single charges table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

Quotes from table cells get coordinates appended (`— in table row
"Enterprise", column "Renewal rate"`), because a bare `"42%"` locates
nothing. Row/column names come from the table's own first column and header
row, so they survive rewrites the same way quotes do.

![Annotated document](docs/annotated-light.png)

Dark mode is a first-class target, not an afterthought — most reading happens
there (`docs/annotated-dark.png`).

## Project intent

A **small open-source project**, deliberately. The interesting idea isn't
"markdown annotator" — a dozen of those exist. It's *the copy-paste loop between
you and your coding agent*. Keep the scope near that.

Bias toward **light**: no build step, no framework, no server, no dependencies
beyond the four markdown/highlighting libs already in `package.json`. The whole
thing is four `.mjs` files that concatenate strings. A change that adds
infrastructure needs to earn it.

Dictation is the one thing downloaded at runtime: `tinyasr-client.mjs` fetches a
31.9 MiB model plus 2.8 MiB of WASM/VAD/hints from the tinyasr CDN and vendors
none of it. A runtime fetch is not a package dependency, but it is a real
download — name it in docs rather than letting the next reader discover it.

**The model is not cached between opens.** Measured over two opens in one
Chromium profile (CDP `Network.loadingFinished`): open 1 paid 34.69 MiB on the
wire, open 2 paid 31.87 MiB — `en-ru-uk.tzf.gz` re-fetched in full (33,419,492
B) while WASM (304,485 B), VAD (1,938,141 B) and paragraph hints (715,480 B)
came from disk cache at 0 wire bytes. **Why is unresolved**: the CDN serves
`cache-control: max-age=600` and revalidates (`304`) on `If-None-Match`, so
ten-minute expiry alone could explain a re-fetch.

## Layout

| File | Role |
| --- | --- |
| `render.mjs` | CLI entry. Markdown → HTML, injects CSS + JS, opens browser. |
| `styles.mjs` | Exports `CSS` — document styling, light + dark via `prefers-color-scheme`. |
| `annotate.mjs` | Exports `ANNOTATE_CSS` + `ANNOTATE_JS` — the client annotation layer. |
| `tinyasr-client.mjs` | On-device dictation. Exports `boot`, `loadModel`, `wordsToText`, `listen` and `dictate`; `render.mjs` strips those keywords and assigns `window.__mdopenDictate = dictate` — that is the page contract. |

`annotate.mjs` has two editing regimes in one file: `ANNOTATE_CSS` is a
**template literal** (escape backticks and `${`), while `ANNOTATE_JS` is a
**real function** stringified on export (`"(" + client.toString() + ")();"`).
The client code must never contain a literal `</script>` and cannot close over
module scope.

From a checkout, `ln -s "$PWD/render.mjs" ~/.local/bin/md` (what the README's
install does) makes edits live with no install step. `package.json` also
declares `bin` entries (`md`, `mdopen`) so the package is installable via npm —
**as `@dahbiahmed/mdopen`, never unscoped `mdopen`** (that name 404s; npm's
similarity rules blocked it). Keep `render.mjs` executable (it has a shebang)
or the symlink install path breaks.

## Design decisions worth knowing

**Notes persist, keyed by a hash of the markdown source — not the file path.**
`render.mjs` stamps `data-md-hash` onto `<body>`; the client stores notes in
`localStorage` under that key. Restore therefore only ever runs against a
byte-identical document, which is what makes it simple: no fuzzy re-anchoring, no
orphaned-note UI. Edit the doc and the notes are stale by definition, so they
correctly don't come back. Re-running `md` on an unchanged file restores them
even though the temp path changed.

This was originally built with **no persistence at all**, on the reasoning that
you annotate in one sitting and paste immediately. That was wrong: leaving a doc
open for a few hours is normal, the browser discards the background tab, and
every note is silently gone. `beforeunload` doesn't catch tab discard. Persistence
is not optional — don't "simplify" it away.

**The copy header carries a usable path, and local images are inlined.**
`data-md-file` is the path relative to the `md` invocation's cwd (absolute if
the file lives outside it) so the agent knows which file the feedback targets.
Local images become `data:` URIs at render time because the HTML lives in a
temp dir where relative paths would dangle; remote URLs pass through.

**html mode is string surgery, not parsing.** A `<base>` tag (so the temp
copy's relative assets resolve against the original directory — the client
compensates for the side effect on `#links`), a dataset bootstrap, and the
style/script block spliced in before `</body>`. No HTML parser, so nothing
else about the page can change.

**The annotation UI owns its palette.** `ANNOTATE_CSS` uses only `--anno-*`
variables, defined in its own `:root` block with values mirroring styles.mjs
(update both when theming). This is what lets the layer drop into arbitrary
host HTML without inheriting the host's colors/fonts or clobbering its CSS
variables. The article is `.markdown-body` or, in html mode, `<body>` itself.

**Anchors are character offsets into the article's text content.** Wrapping text
in `<mark>` splits text nodes but never changes the characters, so an offset
stays valid no matter how many highlights already exist. That's why offsets are
storable and node paths are not.

**Agents must stay read-only against the doc.** If anything ever edits the `.md`
while the page is open, it changes the hash (killing persistence) and shifts every
anchor (breaking every highlight) while the user is mid-comment. Any future
agent integration replies in threads and proposes diffs; applying them is an
explicit, terminal act that ends the review pass and re-renders.

**Dictation is on-device, and off the dependency list.** The composer's
**Dictate** button runs tinyasr as WebAssembly in the page — audio never leaves
the machine, and there is no server to run. Recognition is **single-threaded on
purpose**: the threaded build needs `SharedArrayBuffer`, i.e. cross-origin
isolation (COOP/COEP headers), and the only way to set those from a static file
is a service worker — the infrastructure this project refuses. Engine assets
(WASM, VAD, optional paragraph hints; 2.8 MiB) and the model (31.9 MiB) come
from `https://dkaraush.github.io/tinyasr`, never vendored, the model again on
every open (see Project intent). The engine runs in a Worker built from a Blob URL.

Shipped defaults: model `en-ru-uk.tzf`, overridable with
`window.MDOPEN_DICTATE = {model, langs}`; the UI calls `D.listen(null, …)`, so
the language is the client's `"en"` default. There is no CLI flag for either.

**It transcribes live.** The microphone is read at the device's own rate by an
AudioWorklet that resamples to 16 kHz (3-tap average then linear interpolation)
and posts 640-sample (40 ms) pieces; the main thread pushes each piece into an
open tinyasr **session**, and the page renders what comes back: `partial`
events are the in-flight guess — they arrive continuously, while `commit` trails
far behind (seconds later), so the live line is driven by `partial` exactly as
upstream renders it — and the words settle at Stop. The composer shows the running text as you speak and the Stop press
flushes and leaves the final text in the textarea at the caret, replacing the
preview; it saves through the same `save()` path as typed text. Audio spoken
before the model has finished downloading is queued (40 ms chunks) and pushed
into the session as soon as the model is ready — the fetch starts on the press,
in parallel with the permission prompt — so the first seconds of an utterance
are not lost while ~33 MB arrives, and the download's MB/% progress bar still
shows in the composer's `[data-dl]` box.

**One MediaStream per page, not per press.** The stream (and the AudioContext /
worklet) is cached in the module and reused; `getUserMedia` is called once —
measured: one call across two Dictate presses, and the track stays `live` after
Stop. The exception is a track that has ended (device unplugged, or the user
stopped it from the browser's toolbar), where the client asks again. That
reuse is what stops Chrome re-prompting on every Dictate press *within* a page.
Across page opens the grant is Chrome's **per-origin** policy: over
`http://localhost` Chrome remembers it and does not re-ask; over `file://` it
does not remember, so every open asks once. (`file://` is still a secure context
in Chromium — `isSecureContext` is true and `mediaDevices` exists — so dictation
works there; it is the remembered grant that is missing. There is no server to
fix that — project law forbids adding one, and `md` opens the rendered temp file
as `file://`.)

If getUserMedia is denied, or the page has no AudioWorklet, or the fetch fails,
the Dictate button says so ("Mic blocked" / "Dictation failed" plus a toast) and
the annotation layer keeps working.

## Landmines

These are real bugs that were hit and fixed.

**Never read a quote from a Range after wrapping or `normalize()`.** Unwrapping
calls `parent.normalize()`, which merges the exact text nodes a Range's
boundaries point at, corrupting it. Reading the quote afterward silently
truncates it — the UI looks perfect while the copy output is wrong. Capture
quote, geometry, and anchor *before* any DOM surgery; `save()` promotes the
existing pending marks in place rather than re-wrapping.

**Anything clickable that opens the composer must `stopPropagation()`.** The
document click handler treats a click outside the composer as "close it". Without
stopping propagation, the click that opens the composer immediately closes it.

**When the article is `<body>` (html mode), the panel's text is inside it.**
The sidebar shows each note's quote, so a restore that walks all text nodes
finds the quote text twice and can re-anchor marks onto the panel itself.
`textIndex()` must skip UI nodes (`inUI`) — and anything else that reads
document text needs the same care.

**Inline `<code>` needs `:has()` for continuous highlights.** A `<mark>` around
the text can't reach the code element's own padding, so highlights spanning
inline code look broken into segments. Fixed with
`:not(pre) > code:has(mark.anno)`.

**`tinyasr_file_*` is a trap; use the session API.** The file API consumes the
whole recording, reports progress, and commits **zero words** — the transcript
comes back empty with no error. The session API
(`tinyasr_session_new`/`push`/`finish`) on identical audio yields the words, and
it is the path a live mic uses anyway. Events seen from the streaming session:
`partial` (with `open` and `tail` word lists) carries the running text and is the
**only** thing that arrives early — `commit` lands late (measured: the sentence
was complete in the textarea from `partial`s at 11.8 s, and `commit` with its 7
words only arrived at 19.1 s), so the live line must be driven by `partial`.
`commit` (which appends words and clears the in-flight line), `replace`, and
`eou` are all handled; `eou` carries only utterance punctuation (`at`, `p`),
never text. Each `partial` **replaces** the whole in-flight line (open + tail),
it does not append.

**The AudioWorklet module must be loaded from a `data:` URL, not a `blob:` URL.**
Over `http://localhost` both work; over `file://` Chromium rejects the blob with
"Unable to load a worklet's module." and dictation dies at the press. `md` opens
the rendered page as `file://`, so the blob form was broken where it matters
most. Measured in one browser: `file://` blob → error, `data:` → OK; `http://`
both → OK.

**The AudioContext must be created at the device rate, not 16 kHz.** A 16 kHz
context over a 48 kHz input delivers silence on some setups; the worklet does
the downsample. Resampling lives in the worklet (3-tap average, then linear
interpolation), and pieces are exactly 640 samples = 40 ms at 16 kHz.

**The "raw mic is silent, ask again with processing" probe must be per page.**
A `getUserMedia` retry on each utterance looks harmless and re-triggers the
permission path mid-note (measured: 2 `getUserMedia` calls for 2 utterances
instead of 1). It now fires at most once per page.

**Don't stop the MediaStream tracks on Stop.** Stopping them is what forces a
fresh `getUserMedia` (and prompt) on the next press. The track stays live for
the page; only a track that has *ended* is re-acquired.

**`tinyasr-client.mjs` is ESM in the repo and a classic script in the page.**
`render.mjs` strips `export` before inlining, and only two patterns are
stripped: `export function`/`export async function`, and
`export const dictate`. A new `export const x = …` (or `export let`/`class`)
leaves `export` in the inlined script — a SyntaxError that kills the whole
dictation client at runtime, with no build step to catch it. Extend the strip
if a new module-level export is ever needed.

**A missing `tinyasr-client.mjs` makes dictation vanish, not fail.** `render.mjs`
reads it in a `try`/`catch` returning `""`, so the page renders with no dictation
at all; it warns on stderr now, but nothing else notices, so `package.json#files`
must keep listing the module. The same fetch makes the tinyasr CDN a soft
dependency: CORS `*`, no SLA, and a moved host or renamed model surfaces only as
"Dictation failed" at the press.

## Testing

There are no unit tests. Verify by driving a real browser — the selection/Range
handling is where bugs live, and it cannot be checked by reading the code.

Playwright **blocks `file://`**, so serve the render over http:

```sh
node render.mjs demo.md --no-open --out demo.html
python3 -m http.server 8731     # then drive http://localhost:8731/demo.html
```

Always exercise a selection **spanning element boundaries** (a range that starts
inside `<code>` and ends inside `<strong>`) — single-text-node selections pass
while the real cases fail. Then check the actual clipboard output, not just that
the UI looks right.

To screenshot dark mode, rewrite the media query rather than hand-copying tokens,
so the shot uses the real shipped CSS:

```sh
sed 's/(prefers-color-scheme: dark)/(min-width: 0px)/g' demo.html > demo-dark.html
```

To drive dictation headless, Chromium needs the fake media device and a WAV to
play down it (16 kHz mono is plenty; an `.ogg` has to be converted first):

```sh
chrome --use-fake-device-for-media-stream --use-fake-ui-for-media-stream \
       --use-file-for-fake-audio-capture=/tmp/note.wav
```

Chrome's default fake device emits a sine tone, and the recognizer correctly
answers **“Heard nothing”** — that is the right verdict on a tone, not a bug.
Serve the page over http (`python3 -m http.server`) so `getUserMedia` is
allowed at all.

## Deliberately not built

- **A server / live-reload.** Considered and rejected: it fights the annotation
  model (see "Agents must stay read-only").
- **Inline agent replies in each thread.** Wanted, not built. There is no
  supported way to attach to a running `claude` CLI session, but
  `claude -p --resume <id> --fork-session` does give a separate process a copy of
  that session's context (verified). Cost is the blocker: ~$0.25 per reply against
  a 148K transcript, and real sessions run far larger. Most useful context is on
  disk (the doc, the repo, CLAUDE.md) rather than in the session anyway.
- **Re-anchoring notes onto a rewritten doc.** The hard problem the content-hash
  design exists to avoid. Don't wander into it without a strong reason.
