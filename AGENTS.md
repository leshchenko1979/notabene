# notabene

A CLI (`nb foo.md`) renders a Markdown file to a styled HTML page in a temp dir, opens it and adds an
annotation layer: select text, leave notes, copy the set back out as markdown for a coding agent.
`.html` files open **as-is** with only the layer injected. The markdown is parsed **in the page** from
four pinned CDN `<script>` tags (all four carry SRI); the tool's own four assets are pinned to a tag
and carry SRI too; dictation downloads its model from a third-party origin and verifies its sha256.

README owns user-facing behaviour, the flags and the copy-format sample; this file is constraints.
Lines marked *measured* are observations from a run, not rules.

## The loop, and what must not break

**An agent writes a doc → you read it in the browser → you tell the agent what's wrong.** The copy
output *is the product*; `build()` (`annotate.js:569`) is the only place it changes —
`Feedback on <path> (N notes)`, numbered `§ Section` blocks with a 3-space `> "quote"`, `General`
last, `(no section)` under no heading (`:581`), quotes over 240 chars elided to head 150 + ` … ` +
tail 70 (`trim`, `:565-566`).

**Persistence is keyed by a hash of the source bytes, not by quoted text.** `data-md-hash` on `<body>`
keys `localStorage` (`:36`), anchors are character offsets, and `restore()` **drops** any note
whose recomputed range text no longer equals its stored quote (`:458`). "Quote-anchored" is the **copy
format** only — re-anchoring onto a rewritten doc is deliberately not built (last section). A
table-cell quote names its row and column (`cellOf`, `:267`). Style dark mode as well as light.

## Scope: light by design

**Zero third-party dependencies, no framework, no build step**: the standard library reads, hashes and
inlines; markdown → HTML runs in the browser. An added dependency or build step is a scope change —
justify it against the loop. A runtime fetch is not a package dependency but is still a real
download: name it in docs.

*measured*: the dictation model is **not cached between opens** (numbers in README). **Unresolved**:
the CDN serves `max-age=600` and revalidates (`304`).

## Layout

| File | Role |
| --- | --- |
| `skills/notabene/scripts/render.py` | CLI entry: reads + hashes the markdown, resolves `_display_path`, inlines local images into a lookup map, emits the page whose boot script parses the markdown, opens the browser. Holds `CDN`/`INTEGRITY` (npm SRI), `ASSET_INTEGRITY` (own-asset SRI, pinned tag), `PINNED_ASSET_BASE`, the lazy `MERMAID`/`MERMAID_INTEGRITY` pair, and `split_front_matter()`. |
| `skills/notabene/scripts/pin.py` | Prints the pinned tables (`INTEGRITY` sha384, `EXPECTED` sha256+size, `ASSET_INTEGRITY` sha384), the `MERMAID` pair, `--write-sri`s the own four from the CDN and `--check`s them all against the origins — the release gate. |
| `skills/notabene/assets/styles.css` | Document styling, light + dark via `prefers-color-scheme`. |
| `skills/notabene/assets/annotate.css` | Client annotation layer styling, and the `--anno-*` token set. |
| `skills/notabene/assets/annotate.js` | Client annotation layer — plain classic-script IIFE, linked from the CDN like every other asset; it is never inlined. |
| `skills/notabene/assets/pageBoot.js` | Parser boot: defines `window.__notabenePageBoot(md, images)`, parses with marked + highlight.js from the CDN, falls back to `<pre class="notabene-raw">`. |
| `skills/notabene/assets/tinyasr-client.js` | On-device dictation — a classic script whose last line is `window.__notabeneDictate = dictate;`. |
| `skills/notabene/SKILL.md` | The render → annotate → apply loop as an installable agent skill. |

**The five assets live in `../assets` relative to the script and must stay there.** `SCRIPT_DIR =
os.path.dirname(os.path.realpath(__file__))` (`render.py:35`) and `ASSET_DIR =
os.path.join(os.path.dirname(SCRIPT_DIR), "assets")` (`:36`) are the two anchors; every asset read
goes through `_asset_path` (`:39`). One asset is read at import time (`_read_asset`, `:43-50`, called
`:53` for `pageBoot.js`), so copying `render.py` out on its own exits 1 before argument parsing. Keep `render.py`
executable — a symlink to it breaks without the bit. `tinyasr-client.js` is
the one asset allowed to be missing, and that is `pin.py`'s problem rather than `render.py`'s: no code
path reads it at render time. The five assets are only ever referenced by URL — `render.py` reads just
`pageBoot.js` into memory — so no asset's bytes are embedded in the page and none can close over
module scope (see Landmines).

## The page: built in `render.py`, parsed in the browser

**Four pinned, blocking CDN tags — do not bump one casually.** `CDN` (`render.py:898-903`), each paired
with its `INTEGRITY` sha384 table (`:912-917`) and emitted as `<script src="…" integrity="sha384-…"
crossorigin="anonymous">` by `_cdn_script()` (`:972-977`): `marked@15.0.12` → `window.marked` / class `marked.Marked`;
`@highlightjs/cdn-assets@11.13.0` → `window.hljs`; `marked-highlight@2.2.4` →
`window.markedHighlight.markedHighlight`; `marked-gfm-heading-id@4.1.5` →
`window.markedGfmHeadingId.gfmHeadingId`. `@highlightjs/cdn-assets` is the only working browser build
of hljs — `highlight.js@11/lib/common.min.js` is broken Terser output full of `require("./core")`.

**Mermaid is a LAZY fifth CDN script and is deliberately NOT one of the four.** `MERMAID` /
`MERMAID_INTEGRITY` sit BELOW the `INTEGRITY` table (`render.py`) as plain constants, never in
`CDN` alongside it: every entry in `CDN` is a blocking `<script>` tag on EVERY page, and 2.5 MB
is not something a doc with no diagram should pay for. `_has_mermaid(md)` (`render.py`) decides
— a fence whose info string is `mermaid` (backtick or tilde, 3+ chars, optional indent,
case-insensitive, inside another fence never counts) — and only then does the page emit a
`.notabene-mermaid` style block plus an inline loader AFTER the boot script, so the divs exist
when it looks. The loader fetches mermaid dynamically with its SRI, `onerror` leaves the raw
text visible, and the whole body is wrapped so it cannot throw synchronously.
`assets/pageBoot.js` turns such a fence into an escaped `<div class="notabene-mermaid">`, and
its `highlight` callback must return the source untouched for it: `markedHighlight` walks EVERY
code token BEFORE the renderer runs, so a mermaid fence would otherwise arrive at the renderer
already escaped-and-highlighted. The `code` renderer returns `false` for everything else, which
marked's `use()` wrapper turns into the `markedHighlight` result (verified against the pinned
marked@15 + marked-highlight@2.2.4, not assumed). `pin.py --check` verifies the pair
(`ok mermaid mermaid`) and exits non-zero on a drifted digest. With a diagram fence the page
carries **nine** `integrity` attributes instead of eight; `SriTests` counts exactly eight on a
page WITHOUT one, and that must stay true.

**The diagram's theme is derived from the page's own CSS variables, never hardcoded.** The loader
reads `--bg`, `--block-bg`, `--fg`, `--muted` and `--border-strong` back out of the live page with
`getComputedStyle(document.documentElement).getPropertyValue(...)` and maps them into mermaid's
`themeVariables`, with `theme: dark ? 'dark' : 'default'` taken from
`matchMedia('(prefers-color-scheme: dark)')` so mermaid's own defaults line up with the overrides
in both schemes. That indirection is the point: the page links `styles.css` from a PINNED RELEASE
TAG, so a palette tweak reaches the browser long before this script is re-tagged, and a copy baked
into the emitted JS would drift into a lookalike the moment the two disagreed. The literals after
each `||` are only the fallback for an EMPTY variable (a page whose stylesheet never loaded), so
the diagram still renders legibly rather than with no colours at all. The
`.notabene-mermaid:not([data-processed])` fallback style stays scheme-neutral on purpose — a
translucent grey border and no `color:` declaration, so the raw fence text inherits whatever the
page is set to.

**Node labels are escaped against mermaid's own markdown whitelist, because a label that merely
LOOKS like markdown breaks the diagram.** Every label text mermaid draws passes through a second,
tiny markdown renderer inside the bundle whose switch accepts only `text`, `strong`, `em`,
`paragraph`, `space`, `html` and `escape`; anything else — `list`, `codespan`, `link`, `image`,
`del`, `heading` — hits the default arm and prints the rejection INTO the label, so a node whose
text is `1. Markdown file` draws as `Unsupported markdown: list` and the diagram is ruined with no
error in any log. `_mermaid_escape_label(text)` (`render.py`) backslash-escapes exactly the markers
marked would lex into a rejected token (a leading `1.` / `2)` / `-` / `*` / `+`, backtick, `~`,
`[`, `]`, `://`, `www.`, `user@host`), so marked emits an `escape` token — which IS on the
whitelist — and the label draws as the literal text the author wrote.
`_mermaid_escape_labels(src)` is the scanner that rewrites label text ONLY (quoted `"…"`,
`[…]`/`(…)`/`{…}` shapes, `|…|` edge labels, a delimiter stack, author backslashes copied as
pairs), and `_mermaid_fences(md)` rewrites every fence body BEFORE the boot payload is built
(inserted at `render.py:1147`, immediately above `md_js = _js_json(body)`). Structure — the header,
node ids, arrows, `%%` comments, `class`/`click` lines — passes through byte-identical.
**Sequence diagrams are untouched ON PURPOSE:** their message text is drawn as plain SVG `.text()`
and never reaches that renderer (verified in the pinned bundle: two `uj(` occurrences, the
definition and its one call inside `createText`), so escaping there would print literal
backslashes. The whitelist is what decides where an escape belongs — do not "fix" the asymmetry.

**A leading YAML front-matter block is parsed, never rendered as text — and then shown as a
metadata block.** `split_front_matter(src)` (`render.py`) returns `(meta, body)`: `main()` uses
`meta["title"]` for `<title>` and the temp-file name when it is non-empty, else the unchanged
filename derivation, and hands the BODY to the boot payload and `image_map` — the front matter
must NEVER reach `marked`, or it comes back as setext text, which is the bug the split replaced.
The block is recognised ONLY when the opening delimiter is the document's first line and a closing
`---`/`...` line exists — otherwise `({}, src)` byte-identical, because a document that merely
STARTS with `---` is how markdown spells a horizontal rule plus a setext heading and eating it
would delete text. `hash_hex` still hashes `raw` (the whole file, front matter included): notes
are keyed to a byte-identical document, so editing the front matter must invalidate them.

The metadata the split removed is document content, so the page SHOWS it:
`_front_matter_block(meta)` (`render.py`) emits `<div class="notabene-frontmatter">` around a
two-column key/value table, every key and value `_esc`-escaped exactly once, rows in the order the
keys appeared in the file, a nested mapping (which the parser stores as `""`) as an empty value
rather than `{}`, and `""` when there is no front matter (no empty div, no orphan `<style>`).
Two constraints shape where and how it lands:

- **It is a SIBLING immediately BEFORE `<article class="markdown-body">`, never inside it.**
  `annotate.js` anchors notes to nodes INSIDE `.markdown-body`; a node the metadata added ahead of
  the body text would renumber that tree and silently detach every existing annotation from the
  paragraph it was written on. Outside the article the metadata is visible without ever becoming
  part of the annotated document.
- **Its CSS is an inline `<style>` emitted with the block, not a rule in `assets/styles.css`.**
  That stylesheet is linked from the pinned release tag, so a rule added there would sit in this
  checkout and never reach a browser until a new tag is cut — the same reason the mermaid loader
  builds its tag in JS instead of joining `CDN`. Everything in it goes through the page's own
  `var(--block-bg)`, `var(--border)`, `var(--muted)`, `var(--fg)` and `var(--code-bg)`, so it
  follows the light and dark sets in `styles.css` without naming a colour.

**Boot and its call share one inline script** — `render.py` emits `PAGE_BOOT` with
`window.__notabenePageBoot(mdJs, imgJs);` appended in the same tag (`:1150`); no `async`/`defer`, so
order is parsing order and the article must be populated before `annotate.js` runs.

**The tag is `v1.0.2`.** `v1.0.1` predates the label-escape pass and the note locators, so its
`annotate.js` has neither; `pin.py --check` fails a table that names the older bytes, because the
page links the tag and the browser hashes what the tag serves.

**The page's own four assets are linked, not inlined, by default** — `styles.css`, `annotate.css`,
`annotate.js`, `tinyasr-client.js` as `<link>`/`<script src>` at `ASSET_BASE` (`render.py:1151-1167`;
html mode `render.py:1126-1132`), default `PINNED_ASSET_BASE` =
`https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.2/skills/notabene/assets/` (`:72-74`),
overridable wholesale with `NOTABENE_ASSET_BASE` (must include the asset path).

**SRI asymmetry, deliberate.** The four npm tags ALWAYS carry `integrity`+`crossorigin` (immutable
npm paths, no override changes them). The tool's own four get `integrity`/`crossorigin` via
`_asset_attrs` (`:956-969`) **only when the base is the pinned default** (`ASSET_BASE_PINNED`, `:90`).
The digest is a LOOKUP in `ASSET_INTEGRITY` (`:928-933`) — the four sha384s of the PINNED TAG as
jsDelivr serves them, regenerated by `pin.py --write-sri` — never a hash of the checkout: the page
links the tag, so the browser hashes the tag's bytes, and a digest of a dirty local file would
block all four assets and render nothing. A dirty or ahead checkout therefore renders a WORKING
page that shows the TAGGED assets (correct — the page always links the tag); to see local edits
point `NOTABENE_ASSET_BASE` at them. Under an override the bytes may be a fork's or a local
server's, so the tag's hash would not match, and an override emits no SRI for those four. There
is no inline mode: the four assets are always external tags, so a CDN outage means no layer (and
no styling). Never link from `raw.githubusercontent.com`: `text/plain` + `nosniff`, refused.

**The anchors stay valid because the characters never move.** No text snapshot: offsets are computed
live (`charOffset()` `:153`, `textIndex()` `:160`), marking wraps characters without changing them
(`wrapRange`, `:125-135`), and `rangeFromOffsets()` (`:184`) rebuilds the index per note. Anything that
rewrites the article's text — or walks it without skipping `inUI` — breaks every stored anchor.

**Offline is a designed state, not a bug.** A CDN failure must not throw: the boot script catches and
dumps the raw markdown into `<pre class="notabene-raw">` (`pageBoot.js:73-77`). The layer and the styles
are jsDelivr requests too, so an offline page is neither rendered nor annotatable — assets are always
linked, there is no self-contained page.

**The markdown source and image map are JSON literals** with `<` rewritten to `\u003c` (`_js_json`,
`render.py:93`) — never a `<script type="text/markdown">` block, which a `</script>` would break.

**The image map is keyed by the href as marked reports it, not as the markdown spells it.**
`scan_image_hrefs` / `image_map` (`:609`, `:708`) skip fences and code spans, inline each local file to
a `data:` URI (a missing file gets a stderr note at `:143-147`, one over 20 MB at `:149-154`) and pass `{href: dataUri}`.
**`norm_href`** (`:163`) masks only `<…>` and backslash escapes — not marked's full normalisation — so
a key mismatch fails silently as a pass-through.

**`--no-annotate` keeps the CDN + boot** and drops only the annotation layer; in html mode with no
`--out` nothing is written at all and the original file is opened in place (`:1197`). Otherwise
html mode is string surgery — `<meta charset="utf-8">` when none is declared, a `<base>`, a dataset
bootstrap, the layer spliced before `</body>` (`:1095-1138`).

**There is no HTML sanitisation anywhere.** `pageBoot.js:68` does `article.innerHTML = m.parse(md)`,
and marked passes raw HTML straight through — a doc from someone else can run script in a page that
auto-presses Dictate (`annotate.js:1003`), holds a per-origin mic grant and shares one `localStorage`
origin. Treat "run `nb` on a doc you did not write" as executing that doc.

## Design decisions

**Notes persist keyed by the hash of the markdown source**, so restore only ever runs against a
byte-identical document; a simplification may drop the UI, not the restore path. Pruning: 30 days and
the newest **40 documents** (`MAX_AGE`/`MAX_DOCS`, `annotate.js:37-38`; enforced `:438-441`).

**The copy header's path is one the agent can act on.** `_display_path` (`render.py:986`) returns a
tuple, relative to the `nb` cwd and absolute when the file is outside it — so images must be `data:`
URIs: the page lands in a temp dir where relative paths would dangle.

**The annotation UI owns its palette.** `annotate.css` is almost all `--anno-*` variables in its own
`:root` (`:1-25`), mirroring styles.css (update both when theming), so the layer drops into
arbitrary host HTML without inheriting its colours. A few literals escaped the token set — mic red
`#c23b2b` (`:118`), `#fff` on the filled buttons (`:146`, `:223`) and count badge (`:244`).

**The panel width lives in one CSS variable and one hard-coded JS literal.** `--anno-w: 340px`
(`annotate.css:2`) is consumed at `:29` (`body.anno-open` padding, inside `@media (min-width: 1060px)`
at `:28`), `:65` (the `(pointer: coarse)` panel cap) and `:135` (`.anno-panel` width); the same `340`
is repeated in `clampLeft` (`annotate.js:655`, the `340` at `:656`). Change one without the
other and the pill clamps against the wrong edge.

**Agents must stay read-only against the doc** — editing the `.md` under an open page changes the hash
(killing persistence) and shifts every anchor mid-comment. Applying proposed diffs is an explicit,
terminal act.

**Dictation is on-device, and off the dependency list.** **Dictate** runs tinyasr as WebAssembly in the
page — audio never leaves the machine — and recognition is **single-threaded on purpose**: the threaded
build needs `SharedArrayBuffer`, i.e. cross-origin isolation, which from a static file needs a service
worker. Assets, model and language-ID blob come from `https://dkaraush.github.io/tinyasr`, never
vendored; engine and tinylid each run in a Worker built from a Blob URL. Sizes/caching: README.

**Every dictation asset is sha256-verified before load, by the client, not the browser.** `EXPECTED`
in `tinyasr-client.js` (`:41-47`) holds `{size, sha256}` for the five files, keyed by path below
`CDN`; the hash is over the **consumed** bytes — the `.gz` files are inflated by `ungz()` first, so
their digest is of the DECOMPRESSED bytes, while `tinyasr.wasm` is hashed as served (`:34-40` says
so). `fetchMaybeGz` calls `verifyAsset` on both the cache-hit and the network path, BEFORE `toCache`
(unverified bytes must never enter CacheStorage; a cached bad copy is evicted); `verifyDigest` throws
with the file, both digests and the escape hatch, and tags the error `integrity` so the optional
`PARA_URL` `.catch(() => null)` rethrows it instead of swallowing. Default ON; `CFG.integrity === false`
(`window.NOTABENE_DICTATE = {integrity: false}`, same object as `lang`/`auto`/`model`) disables it. A
`CFG.model` with no `EXPECTED` entry passes through unchecked. `crypto.subtle` needs a secure context:
with the check on and no `crypto.subtle`, `verifyDigest` fails closed.

**The language is detected, not fixed.** `en-ru-uk.tzf`'s three languages are the candidates; the client
starts in `"en"`. While an utterance runs it keeps every 16 kHz chunk and asks **tinylid** (spoken-ID,
own instance and model blob) at 1/2/5/10/20 s of **speech** (`LID_AT`; `speechOnly()` strips frames
under the noise floor, and falls back to the clip's own median when the floor rule would keep under
0.5 s — a note with no pause anywhere has no quiet region to measure against). A differing verdict drops the session, opens one in the detected language and
**replays the recording so far** with `reset: true` — replaced, not appended; a language outside
`LANGS` is never switched to. `window.NOTABENE_DICTATE = {lang: "ru"}` pins one, `{auto: false}` turns
detection off.

**It starts with the box, transcribes live, and stops when you take over.** Opening the composer
presses Dictate itself (`micBtn.click()`, `annotate.js:1003`) unless `window.NOTABENE_STT_AUTOSTART
=== false` was set before the script ran (`annotate.js:1000-1002`) — which is what `nb --no-dictate`
emits, as a `<script>` placed immediately ahead of the layer's two tags (`render.py:1018-1028`); the
permission prompt — once per page — is the only gate. `--no-dictate` is a no-op with `--no-annotate`
and absent from the default page.

An AudioWorklet resamples the device-rate mic to 16 kHz and posts 640-sample (40 ms) pieces into an
open tinyasr **session**; `partial` events drive the live line and at Stop the words
settle into the textarea at the caret through `dictSlot.show()` (`:919`, `:950`, built by `dictStart`
`:883`), which writes `ta.value` and toggles `saveBtn.disabled` directly — `save()` (`:839`) is the
**Add note** handler, not this path. Clicking into the textarea, typing, or Stop ends the utterance
(`dictStop`, `:907`); a takeover keeps the box as the user left it and the late final transcript is
discarded. Speech before the model lands is queued with a MB/% bar in `[data-dl]`.

**One MediaStream per page, not per press.** Stream, AudioContext and worklet are cached in the module;
`getUserMedia` runs once, and only a track that has *ended* re-asks — stopping the track on Stop would
force a fresh prompt mid-note. Across opens the grant is Chrome's **per-origin** policy:
`http://localhost` remembers it, `file://` does not.

## Symbol map (`annotate.js`, unless noted)

| Name | What it is |
| --- | --- |
| `inUI` `:81` | true inside the layer's own DOM — selector at `:84`; a new text-bearing element must be added or it re-anchors notes onto itself |
| `charOffset` `:153`, `textIndex` `:160` | Range offset from the article's start; live walk of its text nodes → `{node, start}`, skipping `inUI` |
| `rangeFromOffsets` `:184`, `wrapRange` `:125-135` | a Range for a stored anchor, index rebuilt per note; marks characters without changing them |
| `ordered` `:467`, `setActive` `:477`, `render` `:493` | document-order notes; the active note; redraw of the panel (empty state carries the `⌘K` hint, `:505-511`) |
| `build` `:569`, `copy` `:596`, `trim` `:564` | serialises the copy-format block — the product; puts it on the clipboard; elides long quotes |
| `openComposer` `:770`, `closeComposer` `:759` | the composer's life: creates the DOM, presses Dictate, drops pending marks |
| `save` `:839`, `addNote` `:335` | the **Add note** handler (trims, promotes `pending` marks) and the note record `{id, text, marks, fresh, quote, anchor, section, cell}` (`:341-351`) |
| `dictSlot` `:860`, `dictStart` `:883`, `dictStop` `:907` | the caret-positioned span dictation writes into; `dictSlot.show(text)` replaces `ta.value`; ending the utterance, with the takeover flag |
| `restore` `:446`, `prune` `:428` | loads the hash-keyed store, dropping a note whose range text ≠ its stored quote (`:458`); prunes by age and the 40-doc cap |
| keydown `:1008-1014` | the shortcut registry: `mod+K` opens the composer, `Esc` unwinds composer → pill → panel. `:987` and `:388-396` are textarea-scoped listeners that swallow keys while typing, so a global shortcut cannot live there |
| `--anno-w` `annotate.css:2`, `clampLeft` `annotate.js:655-657` | the panel width: one CSS variable consumed at `annotate.css:36`, `:72`, `:152`, plus a hard-coded `340` paired with the `min-width: 1060px` gate (`annotate.css:35`). Change both |

## Landmines

**Never read a quote from a Range after wrapping or `normalize()`.** Unwrapping calls
`parent.normalize()`, merging the text nodes a Range's boundaries point at and silently truncating the
quote — the UI looks perfect while the copy output is wrong. Capture quote, anchor and geometry *first*.

**Anything clickable that opens the composer must `stopPropagation()`** — the document click handler
treats a click outside the composer as "close it".

**When the article is `<body>` (html mode), the panel's text is inside it.** The sidebar repeats each
note's quote, so a text-node walk finds it twice and re-anchors marks onto the panel. `textIndex()` must
skip UI nodes (`inUI`); so must anything else reading text.

**Inline `<code>` needs `:has()`** — a `<mark>` cannot reach the code element's own padding:
`:not(pre) > code:has(mark.anno)`.

**`tinyasr_file_*` is a trap; use the session API** — the file API consumes the whole recording and
commits **zero words**, no error. `tinyasr_session_new`/`push`/`finish` streams `partial` (`open`/`tail`
word lists), `commit`, `eou`; `partial` replaces the live line, `commit` clears it.

**The AudioWorklet module must load from a `data:` URL, not a `blob:` URL** — over `file://` Chromium
rejects the blob and dictation dies at the press. The **AudioContext must be created at the device
rate**, not 16 kHz: a 16 kHz context over 48 kHz input delivers silence on some setups.

**The "raw mic is silent, ask again with processing" probe must be per page, and the stream is never
stopped on Stop** — a retry per utterance re-triggers the permission path mid-note.

**The browser assets are plain classic scripts, never ES modules.** They are loaded as cross-origin
`<script src>` tags, and the classic-script contract they rely on (`window.__notabeneDictate` as a
global, no `import`/`export`) is what makes the load order deterministic. Keep `tinyasr-client.js`
ending `window.__notabeneDictate = dictate;`.

**A missing own asset no longer affects SRI at all** — `_sri` is a pure lookup into
`ASSET_INTEGRITY`, so the emitted `integrity` is what the CDN serves whether or not the checkout
still has the file: `render.py` never reads `tinyasr-client.js`, and a locally deleted asset still
yields its tagged digest. What a missing local file breaks is `pin.py`'s checkout-drift warning
(and the release, which ships whatever the tag holds), not the page. `pin.py --check` is what
catches an absent/renamed asset, and it FAILS when `ASSET_INTEGRITY` disagrees with the CDN. The
tinyasr CDN is likewise soft: CORS `*`, no SLA.

**The dictation error labels are a message regex.** "Mic blocked" vs "Dictation failed" is decided by
matching the error text (`annotate.js:782-785`: `/AudioWorklet|fetch|network|HTTP/` is the engine's
fault, `NotAllowed|Permission|denied|NotFound|…` the mic's), and a third label `"Failed"` is written on
the final-callback error path (`:752`), flashed at `:753`. An integrity failure's message contains
none of those words, so it lands on "Dictation failed" — not "Mic blocked".

**An SRI hash that is wrong does not fail loudly — it renders nothing.** The browser refuses the
blocked `<script>` and `pageBoot.js` falls back to `<pre class="notabene-raw">`; a wrong hash on
`annotate.js` drops the layer silently. That is why the four npm hashes were fetched TWICE before
committing, why the own four are a checked-in CDN table (`ASSET_INTEGRITY`) rather than a hash of
the local bytes, and why an overridden `NOTABENE_ASSET_BASE` must emit no SRI for them.

**A `--out` with no usable path falls back to a temp dir.** `--out` at the end of the argv, or followed
by another flag, is ignored (`render.py:1048-1051` — the next token must not start with `--`) and the
render lands in `tempfile.mkdtemp(prefix="nb-")` (`:1205`); `tests/test_render.py::
test_out_followed_by_a_flag_does_not_swallow_the_flag` guards it.

## When you change notabene itself

**A user-facing behaviour change lands in three places.** `README.md`, the skill, and the JS-generated
hint strings — the shortcut list is published in `annotate.js:505-511` (empty panel), `:638` (selection
pill) and `:820` (the composer's `⌘↵ to save · Esc to cancel`). Change one and the others lie.

**A new UI affordance is a checklist, not an edit.** Class names come from JS, styles live in
`annotate.css`; a new element must be considered for the `@media (print)` hide list
(`annotate.css:266-269`), both `(pointer: coarse)` blocks (`:70-73`, `:282-285` — pill, panel, the
composer textarea's 16px, `.anno-hint`), `inUI()`'s hard-coded selector (`annotate.js:81-84`) — and, if
it sits in the panel's gutter or the panel grows, the `clampLeft` literal paired with `--anno-w`
(`annotate.js:550-551`, `annotate.css:28-29`).

**Commits:** scoped lowercase subject, prose body that names *why* and names what was deleted, not only
what was added. No generated trailers.

**A release is three steps, and `pin.py --check` is the gate.** Push the tag, bump
`PINNED_ASSET_BASE` in `render.py` to it, re-run
`python3 skills/notabene/scripts/pin.py --write-sri` so `ASSET_INTEGRITY` holds the four digests OF
THAT TAG (fetching from the CDN, not from the checkout) and refresh `INTEGRITY`
(npm sha384) and `EXPECTED` (dictation sha256+size) from `pin.py`'s printout, then run
`python3 skills/notabene/scripts/pin.py --check` — it exits non-zero on a drifted hash, a wrong size,
or an `ASSET_INTEGRITY` entry the CDN no longer serves. A checkout that differs from the tag only
WARNS (expected mid-edit: the page links the tag, not the checkout). Before the tag exists its
own-asset URLs 404: `--check` WARNS, `--write-sri` exits 1.

## Verifying

`python3 -m unittest discover -s tests` covers the Python side — the asset wiring (including that the
inlining constants are gone and an unknown option is rejected), the href scanner, the JSON escaping,
the SRI rules (`SriTests`: 8 hashes on a default page, 4 under `NOTABENE_ASSET_BASE`), the visible
metadata block (`FrontMatterVisibleTests`: escaped once, file order, sibling before the article,
inline themed CSS) and the diagram theme (`MermaidThemeTests`: scheme detection, `themeVariables`
read from the page's own tokens, the v11 object unwrap before the `typeof` guard, 8/9 SRI) — in
~0.2 s, stdlib only. `node --test 'tests/*.test.js'` covers the pure JS: `copyfmt.test.js`
for the pasted block's exact bytes, `client.test.js` for the dictation client's CacheStorage layer,
remembered language and integrity gate (all under `__test`, no DOM). What has NO unit tests is browser behaviour —
the selection/Range handling, the workers, the microphone — so drive a real browser for those. Playwright **blocks `file://`**, so serve over http:

```sh
python3 skills/notabene/scripts/render.py README.md --no-open --out demo.html
python3 -m http.server 8731     # then drive http://localhost:8731/demo.html
```

A markdown render needs the four CDN scripts, so a no-network sandbox shows the `<pre>` fallback: block
`cdn.jsdelivr.net` to exercise it and assert zero page errors, otherwise assert the parsed article
(headings with `id`s, `<table>`, `hljs` spans, `data:` images). Always exercise a selection **spanning
element boundaries** (inside `<code>` to inside `<strong>`) and check the clipboard output.

- **Touch**: a phone selection never fires `mouseup` — Android turns native handles whose motion arrives
  as `selectionchange`, so the pill is revealed by a debounced listener. Drive with `has_touch=True,
  is_mobile=True` at 390x844, setting the range programmatically.
- **Dictation** headless needs `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream
  --use-file-for-fake-audio-capture=/tmp/note.wav` (16 kHz mono); the default fake device emits a sine
  tone and the recognizer correctly answers **"Heard nothing"**.
- **Screenshots**: `sed 's/(prefers-color-scheme: dark)/(min-width: 0px)/g' demo.html > demo-dark.html`
  forces the dark palette.
- **`docs/demo.mp4`** is `docs/demo/record.py` driving a real Chromium at `assets/architecture.html` with
  `--use-file-for-fake-audio-capture=<16 kHz mono wav>` (the clip padded with 8 s of silence so the
  capture device does not replay it). The shipped cut is **31.71 s at 720x496 with an aac track**,
  built by `docs/demo/build.py` — machine stills for both terminals, the recorded webm for the page, and
  four burned-in captions (cap0/1/2/3.png) in a 46 px strip **under** every frame. It opens on the **problem**, not the
  tool: `cold_000..165` at 20 fps show the same request typed by hand — the typo `architecure`
  corrected by backspace, then ` near the retry bit?` offered as a location, then a full
  backspace-hold back to an empty prompt (8.3 s, one tick per keystroke). Then the loop:
  `tui_ask`/`tui_ask_off` blink (0.6 s) → `typ_00..25` type `/notabene architecture.md` one glyph per
  frame, a key tick each → **`think_00..05` the agent working after Enter: reading
  `skills/notabene/SKILL.md`, rendering, opening the page** → webm 12.46-18.04 the page (front matter
  and the mermaid flowchart), the drag across "A failed batch leaves …" and **the composer opening by
  itself: no pill, nothing clicked** → **the speech model downloading 10 %→100 %** →
  **"Starting the model"** → **a 0.5 s armed pause on `composer_open.png`: mic red, note box empty,
  nothing happening** → **voice starts 18.54**, text **one full second behind it at 19.58** → a hold
  for the pause between sentences → sentence two 23.46-25.04 → a still of the settled transcript →
  25.96 Add note → the notes panel slides in at 26.75 → Copy at 27.48 and the `✓ Copied` flip →
  `tui_wait` holding on an **empty command line** → `tui_after` with the copied block pasted into
  that prompt.
- **The video is rebuilt from the repo, not from a scratch directory.** `docs/demo/` holds the recipe
  and its inputs: `make.sh` runs `panels.py` (both terminals, the typed command, the agent's thinking),
  `cold.py` (the opening struggle, 166 frames + a keystroke-tick list), `captions.py` (the four bands)
  and `build.py` (segment assembly, audio mix, mux), all from `assets/` — `recording.webm` (the real
  Chromium take), `voice.ogg` (the microphone clip), the two synthesized click samples. `sh make.sh`
  takes ~20 s and reproduces `docs/demo.mp4` **byte-for-byte** (sha256 `1c7e00e9…`, re-verified from
  a clean `work/`). `record.py` writes the capture into `assets/rec/` (gitignored) and moves the take
  to `assets/recording.webm`; it never wipes `assets/`, where the voice clip, clicks and page source
  live. `make.sh` runs inside `work/`, so it copies the result to **`../../demo.mp4`** — `../demo.mp4`
  is `docs/demo/demo.mp4`, which `.gitignore` drops, and the tracked video went un-updated by every
  build until that path was fixed. Stills and the mix are written into `work/` and are not
  committed. Nothing generated is committed except the final mp4.
- **The captions change on the phase they name, not near it.** cap0 (the question) holds the whole
  cold open; cap1 flips at **8.29** as the question ends and the terminal returns; cap2 at **12.46**,
  the frame the page replaces the terminal; cap3 at **26.75**, the frame the notes panel slides in
  (webm 18.25, one frame of tolerance). A caption stamped per SEGMENT is only aligned if its
  segment boundary IS the phase boundary, so every edge is a separate segment, not a caption swap
  mid-clip.
- **The order is the point, and the build asserts it.** The download finishes before the mic is armed;
  the armed pause is exactly half a second on a still frame with an empty note box; only then does the
  voice start, and the transcript trails it by a measured **1.0 s** (text1 18.42 against speech1
  17.42) rather than running ahead of it. Nine `assert`s guard those edges: a retime that breaks the
  order fails the build instead of shipping.
- **The track is composed, not captured** — WebM recording carries no audio. The mic clip is the real
  recording, its 0.30 s lead-in trimmed so its first word lands a second before the text starts
  typing; every other sound is synthesized and placed on events measured off the webm by frame-diff,
  never guessed: the cold open's 130 keystroke ticks, 26 quiet key ticks plus a Return on the typed
  command, a tick as the page opens, Add note, Copy, and the paste into the empty prompt last. Audio is mixed in Python (`build.py` writes `mix13.wav`) rather than
  an ffmpeg graph, because `adelay` on absolute output times is where the earlier takes drifted.
  There is no gif: it was 1.2 MB, silent, and
  dropped a third of the frames under a plain `fps` filter — the README links the video instead, over
  a poster frame. If one is ever wanted again, encode with `-fps_mode cfr -r 12`.

## Deliberately not built

- **A server / live-reload** — it rewrites the `.md` under the open page, changing the hash and
  shifting every anchor.
- **Inline agent replies in each thread** — `claude -p --resume <id> --fork-session` works (verified),
  but ~$0.25 per reply against a 148K transcript is the blocker.
- **Re-anchoring notes onto a rewritten doc** — the hard problem the content-hash design avoids.
