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

Dictation is the one thing downloaded at runtime: `tinyasr-client.mjs` fetches
~35 MiB (WASM + VAD + model) from the tinyasr CDN and vendors none of it. A
runtime fetch is not a package dependency, but it is a real download — name it in
docs rather than letting the next reader discover it.

**The model is not cached between opens.** Measured over three consecutive opens
in one Chromium profile (CDP `Network.loadingFinished` + `fromDiskCache`): the
31.87 MB model is fetched in full every time — run 2 and run 3 both paid 31.87 MB
with `fromDiskCache=False`. The small assets are erratic rather than reliably
cached: the WASM (0.29 MB) and paragraph hints (0.68 MB) came from disk cache on
runs 2 and 3, while the VAD (1.85 MB) was cached on run 2 and re-fetched on
run 3. Total wire: 34.69 MB first open, then 31.87 and 33.72 MB. The CDN serves
`cache-control: max-age=600` on all four assets and revalidates (`304`) on
`If-None-Match` — the browser is simply not keeping every entry. That is the
scale's cost, not a bug in the client; keeping the model across opens would need
the Cache Storage API, which is a different piece of machinery.

## Layout

| File | Role |
| --- | --- |
| `render.mjs` | CLI entry. Markdown → HTML, injects CSS + JS, opens browser. |
| `styles.mjs` | Exports `CSS` — document styling, light + dark via `prefers-color-scheme`. |
| `annotate.mjs` | Exports `ANNOTATE_CSS` + `ANNOTATE_JS` — the client annotation layer. |
| `tinyasr-client.mjs` | On-device dictation. tinyasr WASM + model fetched from the CDN at runtime (the model on every open). Exports `boot`/`loadModel`/`record`/`transcribe`; no build step, nothing vendored. |

`annotate.mjs` writes its client code as a **real function**, then stringifies it
on export (`"(" + client.toString() + ")();"`). This keeps it readable and free
of template-literal escaping. Consequence: the client code must never contain a
literal `</script>`, and it can't close over anything in module scope.

`~/.local/bin/md` points **straight at this checkout** — edits are live, no
install step. Moving or deleting this repo breaks `md` everywhere. `MDOPEN_DIR`
overrides the location. `package.json` also declares `bin` entries (`md`,
`mdopen`) so the package is installable via npm — **as `@dahbiahmed/mdopen`,
never unscoped `mdopen`** (that name 404s; npm's similarity rules blocked it).
Keep `render.mjs` executable (it has a shebang) or the symlink install path
breaks.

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
purpose**: tinyasr's threaded build needs `SharedArrayBuffer`, which needs
COOP/COEP headers and a service worker — exactly the infrastructure this
project refuses. The WASM, VAD, optional paragraph hints and model (~35 MiB in
all, 31.9 MiB of it the model) are fetched from
`https://dkaraush.github.io/tinyasr`, never vendored — and the model is fetched
again on every open, since the browser will not hold a cache entry that large
(see Project intent). The engine
runs in a Worker built from a Blob URL. The transcript is inserted at the caret
of the textarea and saved through the same `save()` path as typed text. If the
fetch fails or the page has no `MediaRecorder`, the button says why and the
annotation layer keeps working.

## Landmines

These are real bugs that were hit and fixed. They bite silently.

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
it is the path a live mic uses anyway. Words arrive in `commit` events; `eou`
carries only utterance punctuation (`at`, `p`), never text.

**`tinyasr-client.mjs` is ESM in the repo and a classic script in the page.**
`render.mjs` strips `export` before inlining, and only two patterns are
stripped: `export function`/`export async function`, and
`export const dictate`. A new `export const x = …` (or `export let`/`class`)
leaves `export` in the inlined script — a SyntaxError that kills the whole
dictation client at runtime, with no build step to catch it. Extend the strip
in `render.mjs` if a new module-level export is ever needed.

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
