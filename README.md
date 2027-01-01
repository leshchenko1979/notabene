# notabene

Reviewing a doc your agent wrote is clumsy in chat: you point at a paragraph by describing it ("no,
the third one, under the schema table") and then type the correction out. The browser review tools
do not fix that — they need Node and a local server, which is no use when the agent lives in a
messenger and can only hand you a link.

notabene renders any Markdown file to one HTML page you annotate in place: select the sentence,
dictate or type the note, press one button, and the notes come back as plain markdown for the agent.
One Python 3 file with nothing to install — no extension, no build step.

**[Live demo](https://leshchenko1979.github.io/notabene/)** — the real annotation layer, nothing to
install. Select text on that page, write or dictate a note, press **Copy for agent**.

## Install
### As a Claude Code plugin (one line)

```
/plugin install notabene --marketplace leshchenko1979/notabene
```

Claude Code 2.1.275+. The repo is its own marketplace, so that line is the whole
install: no clone, nothing on `PATH`. The skill then calls the script out of the
plugin directory through `${CLAUDE_PLUGIN_ROOT}`, so a plugin update is a plugin
update rather than a second copy of the tool. Auto-update is opt-in on your side:
`/plugin` → marketplaces → enable auto-update.

### Any agent with the skills CLI

```
npx skills add leshchenko1979/notabene
```

That is [skills.sh](https://www.skills.sh/leshchenko1979/notabene) pulling `skills/notabene/` into
the skill directory of Claude Code, Cursor, Codex or whatever else the CLI supports. Listing is
automatic for a public repo with `skills/<name>/SKILL.md`, so nothing on the repo side can go stale.

### Any other agent, or by hand

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
mkdir -p ~/.local/bin
ln -sf "$PWD/skills/notabene/scripts/render.py" ~/.local/bin/nb
nb README.md
```

That needs `~/.local/bin` on your `PATH` (stock macOS does not add it) and Python 3.7+ — nothing
else. The five asset files in `skills/notabene/assets/` must stay in place,
since the script reads them from `../assets` relative to itself. On
Windows symlinks are awkward: run `python skills/notabene/scripts/render.py README.md` from the
checkout instead; the CLI picks the right browser launcher (`open` / `start` / `xdg-open`).

That clone is the install for every other agent — Codex, Cursor, OpenCrabs — and for a human who
just wants the CLI. The skill file is `skills/notabene/SKILL.md`; drop it wherever your agent looks
for skills, and point it at the checkout.

### Then, either way

1. **Select a sentence.** The note box opens by itself.
2. **Type or dictate the note.** <kbd>⌘↵</kbd> saves it. Dictation switches on with the box and
   starts the ~37 MB download on first use — press **Stop**, or render with `--no-dictate`, to keep
   the microphone shut.
3. **Press Copy for agent** in the side panel.
4. **Paste it into your agent's prompt.** That block is the whole product.

**This is what your agent receives:**

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

That block is the whole product: plain markdown, quotes not line numbers, your words untouched.

Verify without a browser:

```sh
python3 -m unittest discover -s tests   # the CLI: SRI rules, href scanner, JSON escaping
node --test 'tests/*.test.js'           # the page's pure JS: paste format, asset cache, language memory
```

The glob must be quoted — `node --test tests/` matches nothing and exits green having run no tests.
None of this is needed to *use* the tool: only `python3` is, and the CLI suite alone covers it. The
JS suite is how the page's own logic is tested, and it needs Node 20+.

### From a checkout

A bare clone works as-is, and there is nothing here to install with `pip` or `npm` — the `notabene`
name on PyPI belongs to an unrelated 2015 OpenStack library, so it can never be this one. The
symlinks above (`nb`, or `notabene` for the long name, both the same script) make the checkout's
edits live with no install step. That covers `render.py` **only**: the five assets are always
fetched from the pinned CDN tag, so editing `annotate.js` in your checkout changes nothing in the
browser — point `NOTABENE_ASSET_BASE` at your copy to serve those locally. Keep `render.py` executable — it has a shebang, and the symlink
path breaks without it. `git clone --branch v1.0.2` is the tag everything is pinned to; a checkout
ahead of it puts your local assets and the CDN's out of step, which is expected and harmless,
because the page always links the tagged bytes.

## Why this one
- **No Node at runtime, no local server.** The review tools in this space want an npm server, a local daemon or
  an editor extension. Here the page is one HTML file you reach by a link — no account, nothing to
  run on the machine that receives it, which is what makes it usable from a messenger.
- **Agent-agnostic.** The feedback is plain markdown on your clipboard — paste it into Claude Code,
  Codex, or whatever you drive your codebase with.
- **On-device dictation.** Press **Dictate** — or let it start by itself when the note box opens,
  unless you rendered with `--no-dictate` — and speak;
  the recognizer is tinyasr compiled to WebAssembly, so audio never leaves the machine. It detects
  en / ru / uk from your speech — no language picker.
- **Notes built for agents.** Each note carries its section heading and the quoted passage, and a
  note on a table cell also names the table, the row, the column and its position — a bare `"42%"`
  could be anywhere — and a note on anything outside the document body is named by where it sits. Quotes over
  240 characters are elided to head 150 + ` … ` + tail 70, so a long paragraph arrives as a locator,
  not a reprint.
- **Handles HTML artifacts too.** `nb page.html` opens a page as-is with the same notes and the same
  copy format — useful when an agent hands you an HTML artifact instead of markdown.
- **YAML front matter is parsed and shown as a metadata block, and ```mermaid fences become
  diagrams.** A leading `---` block sets the page title from its `title:` key and is never rendered
  as `---` text; instead its keys are laid out as a compact key/value table above the document, in
  the order they appear in the file. A ```mermaid fenced block draws its diagram in the page's own
  palette — the diagram's colours are read from the page's CSS variables, so it is a dark diagram on
  a dark page — and mermaid (2.5 MB) is fetched only for a document that contains one, so an
  ordinary page downloads nothing extra. Labels that merely *look* like markdown are escaped
  before the diagram is drawn, so a node reading `1. Do the thing` or `- a step` renders as that
  text instead of mermaid's `Unsupported markdown: list` — mermaid runs node labels through a
  whitelist that accepts only plain text, bold, italic and `<br>`, and prints the rejection into
  the label for anything else. You write the label normally; the page escapes it.
- **Touch works.** Phone selection turns native handles rather than firing `mouseup`, and the layer
  follows it: the note box opens once the selection stops changing, 16 px textarea, no keyboard
  hints where there is no keyboard.
- **Runs in any browser** — including the ones embedded in terminals like cmux, or an IDE preview
  pane. It's just an HTML page. "Runs" is not "saves": see *Persistence* for where notes survive.

## What the page downloads
One question, two halves. **The markdown parser and highlighter are fetched at open** — four
blocking `<script>` tags, so nothing renders until they land, and the browser caches them like any
other CDN asset:

| Asset | Why |
| --- | --- |
| `marked@15.0.12` | markdown → HTML |
| `@highlightjs/cdn-assets@11.13.0` | syntax highlighting in code blocks |
| `marked-highlight@2.2.4` | wires highlight.js into marked |
| `marked-gfm-heading-id@4.1.5` | heading `id` slugs |

A fifth script, `mermaid@11.4.1`, is NOT in that table and is not fetched at open: it draws
```mermaid fences, weighs 2.5 MB, and is requested lazily by an inline loader only on a page whose
document actually contains a mermaid fence. It too carries SRI (`MERMAID_INTEGRITY` in `render.py`,
verified by `pin.py --check`). The loader initializes mermaid with the page's own theme tokens
(`--bg`, `--block-bg`, `--fg`, `--muted`, `--border-strong`) read back out of the live page and
`theme: 'dark' | 'default'` from `prefers-color-scheme`, so the diagram follows the light/dark
palette instead of mermaid's default light one.

**The tool's own four assets are fetched too, and pinned with SRI** — subresource integrity, a hash
the browser checks before it runs the file. `styles.css`, `annotate.css`,
`annotate.js` and `tinyasr-client.js` are linked from
`https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.2/skills/notabene/assets/` — the release
tag, not `@main` — and each `<link>` / `<script src>` carries an `integrity="sha384-…"` hash and
`crossorigin="anonymous"`. Those digests are a checked-in table (`ASSET_INTEGRITY` in
`render.py`) of the bytes the tag actually serves, so rendering never hashes your checkout: edit
`annotate.js` locally and the page still emits the tagged digest and still works. `pin.py --check`
re-fetches all four and fails if the table has drifted from what the CDN serves. `NOTABENE_ASSET_BASE` still overrides the
base wholesale (include the `…/skills/notabene/assets/` path), and under an override those four
tags deliberately ship with **no** `integrity` — your fork or local server may serve different
bytes, and a stale hash would block them and break the page. The four npm parser tags keep their
SRI in every mode, and the four own assets are always linked from the CDN — there is no inlining
mode, so a rendered page needs the network for its styling and its annotation layer.

**Dictation comes from a second third-party origin, checked by sha256 in the client.** The wasm,
the silero VAD, the language-ID blob and the 33 MB weights are served from
`https://dkaraush.github.io/tinyasr` (the upstream project's GitHub Pages), not from jsDelivr — so a
page you dictate on talks to two third parties, not one. None of it is browser-verified (`<script
integrity>` cannot cover a `fetch()`), so this repo's own client does it: before any of the five
files is loaded, its bytes are hashed with `crypto.subtle.digest("SHA-256", …)` and compared to a
pinned digest in `tinyasr-client.js`; a mismatch throws with the file, both digests and the escape
hatch. What that does **not** cover is interception at TLS time: a compromised origin is caught on
the load after it changes, not before the bytes arrive. `window.NOTABENE_DICTATE = {integrity: false}`
turns the check off (the same object as `{lang, auto}`), and a `model` the release has not pinned is
passed through unchecked because there is nothing to compare it to.

**It is also the expensive download, and it is not fetched at open.** The 33 MB model and the
3.9 MB language-ID blob load only when dictation actually starts — on the composer's **Dictate**
press, which the layer fires itself when a note box opens. Two things follow, and both are
surprising: the page does **not** wait for 37 MB before first paint, and once fetched the model stays
fetched — the page puts all five dictation files through `CacheStorage`, which belongs to the browser
profile rather than to the page. Measured in one Chromium profile: the first open made 5 requests to
that origin, a second page in a fresh temp dir made **0**, and ~38 MB was consumed once. That matters
because the origin itself serves `max-age=600` — on its own headers the browser would re-fetch the
model ten minutes later. Clearing site data or switching browser profile re-downloads it. A page you
never dictate on costs nothing this side.

The four parser/highlighter tags are blocking. A rendered Markdown page carries **eight** remote
references — four npm parser scripts and four of our own. `--no-annotate` leaves five; an injected
`nb page.html` carries three, since there is no parser to fetch. A **ninth** appears only when the
document has a ```mermaid fence: the 2.5 MB diagram renderer is fetched lazily by an inline loader
for that page alone, never as a blocking tag, so a doc without a diagram pays nothing for it. The tool's own four are always
linked from their CDN, never inlined, so a page needs the network for its styling and its annotation
layer — without a connection it falls back to raw markdown in a `<pre>`, neither rendered nor
annotatable.

## Annotating
- **Select any text** → the note box opens by itself (on touch, once the selection stops changing).
  <kbd>⌘K</kbd> / <kbd>Ctrl-K</kbd> opens it on the current selection too; with nothing selected it
  leaves a general note on the whole doc. `window.NOTABENE_AUTO_OPEN = false` brings back the
  *Comment* pill, which opens the box on click.
- <kbd>⌘↵</kbd> saves, <kbd>Esc</kbd> cancels. Notes collect in a side panel in document order;
  hover a card to edit (✎) or delete (×) it.
- **Dictate** instead of typing. Dictation starts as soon as the note box opens — which also starts
  the ~37 MB model download and opens the microphone, on nothing but a selection. If you would
  rather it waited for the button, set `window.NOTABENE_STT_AUTOSTART = false`; to keep the
  *Comment* pill and open no box at all, `window.NOTABENE_AUTO_OPEN = false`. It transcribes on
  this device, so audio never leaves the machine. Click into the box, start typing, or press Stop to
  end it. It needs a secure context (`file://` and `http://localhost` both qualify). The language is
  detected from the speech (en / ru / uk); switching mid-utterance costs a replay at ~1.2× realtime,
  so the live text lags the mic for the rest of that sentence.
  `window.NOTABENE_DICTATE = {lang:"ru"}` pins one. Every `window.NOTABENE_*` setting goes in the
  page's console or a `<script>` you add before `annotate.js` — it is not a shell variable.
- **The copy button** says *Copy for agent* and puts the whole set on your clipboard — the block at
  the top of this file. The header names the file by its path relative to where you ran `nb`
  (absolute if the file was outside it), so the agent knows exactly which file to act on. A note
  under no heading at all is emitted as `(no section)`. The whole UI follows
  `prefers-color-scheme`.

[![Annotate a document, then paste the notes into your agent](docs/demo-poster.webp)](docs/demo.mp4)

*30-second [video](docs/demo.mp4), captioned, with the real microphone clip. Four steps: it opens on
the struggle — the same request typed by hand, mistyped, erased — then **1** ask the skill for the
page, **2** select the sentence and dictate the note, **3** copy the result and paste it back into the
agent's prompt. The speech model downloads before dictation starts, and the transcript trails the
voice the way it does live. Rebuild it from the assets in `docs/demo/` with `sh make.sh`.*

## Persistence
Notes are saved to `localStorage`, keyed by a hash of the **markdown source** rather than the file
path: reload, tab discard or browser restart brings notes back, re-running `nb` on an unchanged file
brings them back (the temp path is irrelevant), and an edited doc does **not**, because they're
stale.

Keying on content is what keeps this simple: restore only ever runs against a byte-identical
document, so there's no fuzzy re-anchoring and no orphaned-note UI. Anchors are character offsets
into the document text, which stay valid however many highlights are already applied. Entries older
than 30 days are pruned, and only the 40 most recent documents are kept.

**Will I lose my notes?** In some browsers and embedded webviews, yes — Safari and the app webviews
this tool targets (cmux, IDE preview panes) throw on `localStorage`. The layer probes once, falls
back to in-memory notes for that page, and warns on `beforeunload` that a reload loses them. So the
answer is "they survive a reload" in Chrome — the one browser driven end to end here — and "they
survive until you reload" in Safari and the embedded webviews. Firefox is **unverified**: assume the
in-memory behaviour until someone tests it.
Nothing is shared, synced or backed up: the notes live in this browser profile's storage for this
origin, and only there.

What has actually been driven end to end: Chromium — annotate, copy, dictate, notes restored after a
reload — and `file://` pages in it, where annotate, copy and the microphone all work: `file://` is a
secure context in Chromium, so dictation starts there too (the recording path was driven; a real
speech transcript on `file://` was not). Firefox, Safari and the embedded webviews are **not** verified here; the
Safari/webview row is the one that degrades to in-memory, as above.

## When the page looks broken
Five failures worth recognising, because each is a design decision rather than a crash:

| What you see | What it is | What to do |
| --- | --- | --- |
| The body is raw markdown inside a `<pre>` | The four parser tags never arrived — no network, or a CDN block. The annotation layer is a CDN request too, so with no connection the page is neither rendered nor annotatable. | Read it in the `<pre>` and annotate nothing, or restore the connection and reload. This is the designed fallback, not a bug. |
| Nothing renders, and the console names a file and a digest | A pinned asset failed SRI: the bytes served for that tag are not the bytes the page was built from. | Usually a CDN edge serving mixed versions — reload. If it persists, `python3 skills/notabene/scripts/pin.py --check` names the drifted file. |
| **Dictate** does nothing, or the console reports an insecure context | The page is on a plain `http://` origin that is not localhost — only there is the microphone refused. `file://` and `http://localhost` are both secure contexts. | Serve over localhost or open the file directly; `http://192.168.…` will not work. |
| **Dictate** does nothing and there is **no** context warning | The browser is holding a **denied** mic permission for this origin — the button reads `Mic blocked` and the toast says `Microphone unavailable: …`. Or the ~37 MB model is still arriving: the bar under the composer shows the percentage and MB. | Padlock in the address bar → Microphone → Allow, then press **Dictate** again. On first use, wait for the bar to finish — it caches, so this happens once per browser profile. |
| Notes are gone after a reload | The in-memory fallback above; the page warned on `beforeunload` before you left. | Nothing recovers them. Budget for it on Safari/webviews, where `localStorage` throws. |
| An existing script now exits 2 on an unknown option | `--inline-js-css` was removed in 1.0.1 — there is no offline mode. | Drop the flag. Every asset comes from its CDN. |

## Flags
```
nb <file.md|file.html> [--no-open] [--no-annotate] [--no-dictate] [--out <path>]
```

- `--no-open` — print the generated path instead of opening a browser
- `--no-annotate` — plain rendered HTML, no annotation layer (the page still parses the markdown
  from the CDN; only the layer is dropped)
- `--no-dictate` — render with dictation switched off: the note box opens, the microphone does not,
  and **Dictate** waits for a press. No 37 MB download until someone asks for it.
- `--out <path>` — write to a specific path instead of a temp dir

`nb --help` prints that line and exits 0. Running `nb` with no file at all is a usage error and
exits 1. An unrecognised `--option` is an error too: it exits 2 with the option named on stderr and
the usage line — no option is silently ignored. `--inline-js-css` was **removed** in 1.0.1: there is
no inlining mode, every asset comes from its CDN, and a rendered page needs the network. Passing it is
that same hard error (exit 2), not a no-op, so an old script fails loudly instead of producing a page
that silently needs the connection.

## What it does not do
- **No server, no live-reload** — it would rewrite the `.md` under the open page, changing the hash
  and shifting every anchor.
- **No inline agent replies** in each thread — the loop is copy → paste into your agent → apply.
- **No re-anchoring.** Edit the doc and the old notes are dropped; re-matching a note after a
  rewrite is the hard problem the content-hash design avoids.
- **Clipboard only** — no export-to-file, no save button. Paste it where you want it.
- **Notes are per-browser-profile `localStorage`** — nothing shared, synced or backed up.

## HTML files
`nb page.html` opens the page **as-is** with the annotation layer injected — same notes, same panel,
same copy format.

- The page's own styling is untouched, and the annotation UI carries its own palette (following
  `prefers-color-scheme` independently).
- Relative images and stylesheets keep working: a `<base>` pointing at the original directory is
  injected, and in-page `#links` are patched to compensate.
- Three assets are linked into the page (`annotate.css`, `tinyasr-client.js`, `annotate.js`);
  `styles.css` is not, since the host page styles itself.
- `--no-annotate` leaves nothing to inject, so the file opens directly.

## Images
Local images referenced by the markdown are inlined into the HTML as `data:` URIs by the CLI — the
browser cannot read files, so this has to happen before the page is written, and it is what keeps
them working from a temp dir. Remote (`http(s)`) images are left as-is; missing files get a stderr
warning and keep their path. Anything over 20 MB is left as a path with a warning too — and since
the page lands in a temp dir, that image will then be broken.

## As an agent skill
The loop — render, hand the human a link, collect the notes, apply them — ships as a skill for
whichever agent you drive:

```sh
ln -s "$PWD/skills/notabene" ~/.claude/skills/notabene   # Claude Code
```

Point your harness at `skills/notabene/SKILL.md` however it discovers skills — plain frontmatter +
markdown, no harness-specific glue.

## Releasing (maintainers)
The default asset base is a version (`1.0.2`), not `@main`, and the `ASSET_INTEGRITY` table for the
tool's own four plus the sha256 table in `tinyasr-client.js` are only correct while the hashes match
what the origins serve. Cutting a release therefore means three steps, not one:

1. push the tag, then bump `PINNED_ASSET_BASE` (and so the `ASSET_BASE` default) in
   `skills/notabene/scripts/render.py` to the new tag;
2. run `python3 skills/notabene/scripts/pin.py --write-sri` to regenerate the `ASSET_INTEGRITY`
   table from the new tag's bytes, and `python3 skills/notabene/scripts/pin.py` to print the
   refreshed `INTEGRITY` (sha384, npm) and `EXPECTED` (sha256 + size, dictation) entries to paste in;
3. run `python3 skills/notabene/scripts/pin.py --check` — it re-fetches everything and exits
   non-zero if any hash, size, or SRI table entry has drifted. That is the gate.

`pin.py` uses only the standard library and the same sha384/sha256 the browser computes, so there
is no second implementation to rot. It warns (does not fail) when the tag's jsDelivr URL still 404s
— the chicken-and-egg before a tag exists.

## Layout
| File | What it is |
| --- | --- |
| `skills/notabene/scripts/render.py` | CLI entry: reads + hashes the markdown, inlines local images, emits the page whose boot script parses the markdown from the CDN (with SRI on every remote reference), opens the browser |
| `skills/notabene/scripts/pin.py` | Prints or `--check`s the pinned hashes: sha384 SRI for the npm parser scripts, sha256+size for the dictation assets, and the sha384 table for the tool's own four as the tag serves them (`--write-sri` regenerates that table) |
| `skills/notabene/assets/styles.css` | Notion-inspired document styling, light + dark |
| `skills/notabene/assets/annotate.css` | Client-side annotation layer styling |
| `skills/notabene/assets/annotate.js` | Client-side annotation layer (notes, copy, composer, selection pill) |
| `skills/notabene/assets/pageBoot.js` | Page-side markdown parser boot (marked + highlight.js from the CDN, raw-markdown fallback) |
| `skills/notabene/assets/tinyasr-client.js` | On-device dictation — the recognizer behind the Dictate button, linked from the CDN like the rest of the layer; verifies every fetched dictation asset by sha256 before use |
| `docs/demo.md` | Source of the live demo page (`docs/index.html`, served by GitHub Pages) |
| `skills/notabene/SKILL.md` | Agent skill — the render → annotate → apply loop as an installable `SKILL.md` |

The five assets in `skills/notabene/assets/` must stay there: the script reads them from `../assets`
relative to itself at startup, so a `render.py` copied out on its own exits with an error before it
parses any arguments.

## A note on trust
The rendered page executes any raw HTML the markdown contains — that's how markdown works. Fine for
docs you or your agent wrote; think twice before running `nb` on someone else's.

The asset path is the other half and it is easy to miss: a rendered page executes **eight** remote
scripts and stylesheets, four of them ours. The four npm parser scripts are pinned by version and
SRI; the tool's own four by version `1.0.2` and an SRI table of the tagged bytes. The **five**
dictation fetches behind `tinyasr-client.js` cannot carry SRI — `<script integrity>` does not cover
`fetch()` — so the client hashes them by sha256 instead (see *What the page downloads* above).
`NOTABENE_ASSET_BASE` drops SRI
for the tool's own four when you point it somewhere else. Records of your notes are stored under
the page's origin in `localStorage`, readable by anything else served from that origin.

## Credits
Built on [mdopen](https://github.com/dahbiahmed/mdopen) by Ahmed Dahbi (MIT) — the renderer and
annotation layer. On-device dictation uses [tinyasr](https://github.com/dkaraush/tinyasr) by Dmitry
Karaush (**Apache-2.0**), including the tinylid language-ID model; voice-activity detection is
[silero-vad](https://github.com/snakers4/silero-vad) (**MIT**), served through that same origin.
Those are the licences of the wasm and the weights this tool downloads and runs — the repo itself
stays MIT. This is an independent repo, not a GitHub fork; upstream history is preserved in git.

## License
MIT
