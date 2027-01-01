# notabene

Review a doc your agent wrote by pointing at it. notabene renders any Markdown file to one HTML
page: select the sentence, type or dictate the note, press **Copy for agent**, and paste back
markdown that quotes what you selected and names exactly where it is — the heading, the table row
and column, or the DOM node.

**[Live demo](https://leshchenko1979.github.io/notabene/)** — select text on that page and press
**Copy for agent** to see this block come out of a real document.

```text
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

In chat the only location you can give the agent is a description, and the description is where the
misread comes from. Here the quote and the address are read out of the DOM you clicked in.

One Python 3 script with no build step: the markdown is parsed in the page from a pinned CDN, so
there is nothing to `pip install` and nothing to run but `nb <file.md>`. The page needs a network
connection for its styling and annotation layer; offline it falls back to raw markdown in a `<pre>`.

[![Annotate a document, then paste the notes into your agent](docs/demo-poster.webp)](https://leshchenko1979.github.io/notabene/demo.mp4)

*31 seconds, real microphone clip: it opens on the struggle — the same request typed by hand,
mistyped, erased — then **1** ask the skill for the page, **2** select the sentence and dictate the
note, **3** copy the result and paste it into your agent.*

### What the note buys you

| What you are comparing | Describing it in chat | Pointing at it with notabene |
| --- | --- | --- |
| **The location** | a description you type and hope survives | the quote plus its heading, or its table row × column, or its node |
| **The quote** | retyped, and it drifts | read out of the DOM you selected in |
| **A long paragraph** | arrives as a wall of text | a locator: first 150 chars, ` … `, last 70 |
| **Notes you left yesterday** | scrollback | restored on reload, keyed to the source bytes |
| **Dictation** | audio to somebody's server | tinyasr in WebAssembly, on your machine |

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
else. The floor is deliberate and checked, not assumed: every file parses under the 3.7 grammar
(`ast.parse(feature_version=(3,7))`) and only modules present in 3.7 are imported. CI runs 3.12,
which is the oldest interpreter these tests have actually executed on.

Keep `pageBoot.js` beside the script: `render.py` reads it from `../assets` at import, so a
script copied out on its own exits 1 before it parses any argument. The other four assets are only
ever linked by URL from the pinned tag, never opened locally. On
Windows symlinks are awkward: run `python skills/notabene/scripts/render.py README.md` from the
checkout instead; the CLI picks the right browser launcher (`open` / `start` / `xdg-open`).

That clone is the install for every other agent — Codex, Cursor, OpenCrabs — and for a human who
just wants the CLI. The skill file is `skills/notabene/SKILL.md`; drop it wherever your agent looks
for skills, and point it at the checkout.

### Then, either way

Two commands and you are reviewing:

```sh
nb docs/architecture.md                                         # opens the page in your browser
```

```sh
nb docs/architecture.md --no-open --out /tmp/annotate/spec.html # prints the path instead
```

`--out` writes exactly where you say and creates no directory, so `mkdir -p` first. Run `nb` from
the directory your editor is rooted at — the exported block names the file relative to that cwd, so
the agent knows which file to act on.

1. **Select a sentence.** The note box opens by itself.
2. **Type or dictate the note.** <kbd>⌘↵</kbd> saves it. Dictation starts with the box and pulls the
   model the first time — press **Stop**, or render with `--no-dictate`, to keep the microphone shut.
3. **Press Copy for agent** and paste the block into your agent's prompt. Your agent edits the file;
   the next render starts clean, because notes are keyed to the source bytes.

A table cell and a metadata row come out addressed rather than quoted bare — this is the real
output, and both are reproducible on [the live demo](https://leshchenko1979.github.io/notabene/):

```text
1. § Comparison
   > "42%" — table 2 row "Enterprise", column "Renewal rate" (row 3 × column 2)

2. front matter › title
   > "notabene — live demo"
```

The row and column are 1-based and name the header cell, so an agent can index the cell without
counting. When the table sits under a different heading than the note, the section is named in
parentheses — `table 2 (after § "Cost")` — and a header cell reads `header row, column …`.

### From a checkout

A bare clone works as-is, and there is nothing here to install with `pip` or `npm` — the `notabene`
name on PyPI belongs to an unrelated 2015 OpenStack library, so it can never be this one. The
symlinks above (`nb`, or `notabene` for the long name, both the same script) make the checkout's
edits live with no install step. That covers `render.py` **only**: the assets are always fetched
from the pinned CDN tag, so editing `annotate.js` in your checkout changes nothing in the browser —
point `NOTABENE_ASSET_BASE` at your copy to serve those locally. Keep `render.py` executable — it
has a shebang, and the symlink path breaks without it. `git clone --branch v1.0.2` is the tag everything is pinned to; a checkout
ahead of it puts your local assets and the CDN's out of step, which is expected and harmless,
because the page always links the tagged bytes.

### Tests

```sh
python3 -m unittest discover -s tests   # CLI: SRI rules, href scanner, JSON escaping
node --test 'tests/*.test.js'           # page logic: paste format, asset cache, language memory
```

The glob must be quoted, and the reason is portability, not silence: a bare `node --test tests/`
recurses on Node 20 (what CI pins) but on Node 22 fails outright with `Cannot find module
'…/tests'`, rc 1. The quoted glob works on every version.

Neither suite has been run on every version it claims to support — the Python floor above is a
syntax-and-imports check, and the JS suite is exercised on the Node CI pins. If you hit a version
where something breaks, that is a bug worth a report, not a documented limitation.

## Why this one

- **No Node, no local server.** The review tools in this space want an npm server, a local daemon or
  an editor extension. Here the page is one HTML file you reach by a link — no account, nothing to
  run on the machine that receives it, which is what makes it usable from a messenger.
- **The note carries its own address.** The agent cannot see your screen: in chat the only location
  you can give it is a description, and the description is where the misread comes from. A quote
  from a paragraph arrives under its heading; a quote from a table cell also names the table, the
  row, the column and the 1-based position, because a bare `"42%"` could be anywhere; a quote from
  outside the document body is named by its node. Quotes over 240 characters are elided to head
  150 + ` … ` + tail 70, so a long paragraph arrives as a locator, not a reprint.
- **Agent-agnostic.** The block is plain markdown on your clipboard — Claude Code, Codex, or whatever
  you drive the codebase with.
- **Dictation on the device.** The recognizer is tinyasr in WebAssembly, so audio never leaves the
  machine, and the language is read off your speech: no picker.
- **HTML works too.** `nb page.html` injects only the annotation layer; same notes, same block. See
  *HTML files*.
- **Front matter and diagrams.** A leading `---` block is parsed, not printed: `title:` becomes the
  page title and the rest shows as a key/value table above the document, in file order. Mermaid
  fences draw as diagrams in the page's own light or dark palette, and mermaid is fetched only for a
  document that has one. Labels are escaped for you, so a node reading `1. Do the thing` renders as
  that text.
- **Works on a phone and in embedded browsers.** Touch selections open the note box once the range
  stops changing; the page runs in a terminal's embedded browser or an IDE preview pane. "Runs" is
  not "saves": see *Persistence*.

## What the page downloads

A rendered Markdown page carries **eight** remote references. Four are parser tags, fetched at open
and blocking, so nothing renders until they land:

| Asset | Why |
| --- | --- |
| `marked@15.0.12` | markdown → HTML |
| `@highlightjs/cdn-assets@11.13.0` | syntax highlighting in code blocks |
| `marked-highlight@2.2.4` | wires highlight.js into marked |
| `marked-gfm-heading-id@4.1.5` | heading `id` slugs |

The other four are the tool's own `styles.css`, `annotate.css`, `annotate.js` and
`tinyasr-client.js`, linked from
`https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.2/skills/notabene/assets/` — the release
tag, never `@main` — each with `integrity="sha384-…" crossorigin="anonymous"`. Subresource
integrity is a hash the browser checks before it runs the file. Those digests are a checked-in table
(`ASSET_INTEGRITY` in `render.py`) of the bytes the tag serves, not of your checkout, so a local
edit to `annotate.js` changes nothing in the browser and cannot break the page. `pin.py --check`
re-fetches all four and fails if the table has drifted.

There is no inlining mode: those four are always CDN links, so a rendered page needs the network for
its styling and its annotation layer. `NOTABENE_ASSET_BASE` points the page at your own `assets/`
directory instead; under an override those four tags drop `integrity` on purpose, because a stale
hash would block them and take the layer with it. The four npm tags keep their SRI in every mode.

**Dictation is a second third-party origin, verified by sha256.** The wasm, the silero VAD, the
language-ID blob and the speech model come from `https://dkaraush.github.io/tinyasr`, so a page you
dictate on talks to two third parties. `<script integrity>` cannot cover a `fetch()`, so
`tinyasr-client.js` hashes the five files with `crypto.subtle.digest("SHA-256", …)` against a
pinned table before any of them is loaded; a mismatch throws naming the file, both digests and the
escape hatch. It does not cover interception at TLS time: a compromised origin is caught on the load
after it changes. `window.NOTABENE_DICTATE = {integrity: false}` turns the check off, and an
unpinned `model` passes through unchecked because there is nothing to compare it to.

Nothing for dictation is fetched until dictation starts, on the composer's **Dictate** press, which
the layer fires itself when a note box opens. First use pulls **~41 MB on the wire** (33.4 MB of
weights + 3.9 MB language ID + 1.9 MB VAD + 0.9 MB engine + 0.7 MB optional paragraph hints);
after that all five files sit in
`CacheStorage`, which belongs to the browser profile, so a second page downloads none of them. That
matters because the origin serves `max-age=600` — on its own headers the browser would re-fetch the
model ten minutes later. Clearing site data or switching profile downloads it again.

**Mermaid is a lazy ninth reference.** A ```mermaid fence adds one 2.5 MB request, made by an inline
loader only on a page whose document has that fence, so a doc without a diagram pays nothing. It
carries SRI (`MERMAID_INTEGRITY` in `render.py`, checked by `pin.py --check`) and is initialised with
`theme: 'dark' | 'default'` plus the page's own `--bg`, `--block-bg`, `--fg`, `--muted` and
`--border-strong` read back out of the live page, so the diagram follows the light or dark palette.

Without a connection the page falls back to raw markdown in a `<pre>` — neither rendered nor
annotatable, since the annotation layer is a CDN request too.

## Annotating
- **Select any text** → the note box opens by itself (on touch, once the selection stops changing).
  <kbd>⌘K</kbd> / <kbd>Ctrl-K</kbd> opens it on the current selection too; with nothing selected it
  leaves a general note on the whole doc. `window.NOTABENE_AUTO_OPEN = false` brings back the
  *Comment* pill, which opens the box on click.
- <kbd>⌘↵</kbd> saves, <kbd>Esc</kbd> cancels. Notes collect in a side panel in document order;
  hover a card to edit (✎) or delete (×) it.
- **Dictate** instead of typing. Dictation starts as soon as the note box opens — which also starts
  the ~41 MB model download and opens the microphone, on nothing but a selection. If you would
  rather it waited for the button, set `window.NOTABENE_STT_AUTOSTART = false`; to keep the
  *Comment* pill and open no box at all, `window.NOTABENE_AUTO_OPEN = false`. It transcribes on
  this device, so audio never leaves the machine. Click into the box, start typing, or press Stop to
  end it. It needs a secure context (`file://` and `http://localhost` both qualify). The language is
  detected from the speech (en / ru / uk); a mid-utterance switch drops the session and replays the
  recording so far into a new one, so the live text pauses until it catches up. Switches can only
  happen at confidence checkpoints after a second or two of speech, so a short note never pays it.
  `window.NOTABENE_DICTATE = {lang:"ru"}` pins one. Every `window.NOTABENE_*` setting goes in the
  page's console or a `<script>` you add before `annotate.js` — it is not a shell variable.
- **The copy button** says *Copy for agent* and puts the whole set on your clipboard — the block at
  the top of this file. The header names the file by its path relative to where you ran `nb`
  (absolute if the file was outside it), so the agent knows exactly which file to act on. A note
  under no heading at all is emitted as `(no section)`. The whole UI follows
  `prefers-color-scheme`.

## Persistence
Notes are saved to `localStorage`, keyed by a hash of the **markdown source** rather than the file
path: reload, tab discard or browser restart brings notes back, re-running `nb` on an unchanged file
brings them back (the temp path is irrelevant), and an edited doc does **not**, because they're
stale.

Keying on content means restore only ever runs against a byte-identical document: no fuzzy
re-anchoring, no orphaned-note UI. Anchors are character offsets into the document text, which stay
valid however many highlights are already applied. Entries older than 30 days are pruned, and only
the 40 most recent documents are kept.

**Will I lose my notes?** In some browsers and embedded webviews, yes — Safari and the app webviews
this tool targets (cmux, IDE preview panes) throw on `localStorage`. The layer probes once, falls
back to in-memory notes for that page, and warns on `beforeunload` that a reload loses them. So the
answer is "they survive a reload" in Chrome — the one browser driven end to end here — and "they
survive until you reload" in Safari and the embedded webviews. Firefox is **unverified**: assume the
in-memory behaviour until someone tests it.
Nothing is shared, synced or backed up: the notes live in this browser profile's storage for this
origin, and only there.

Driven end to end in Chromium: annotate, copy, dictate, notes restored after reload, and `file://`
pages where annotate, copy and the microphone all work (the recording path was driven; a real
transcript on `file://` was not). Firefox, Safari and the embedded webviews are unverified.

## When the page looks broken
Five failures worth recognising, because each is a design decision rather than a crash:

| What you see | What it is | What to do |
| --- | --- | --- |
| The body is raw markdown inside a `<pre>` | The four parser tags never arrived — no network, or a CDN block. The annotation layer is a CDN request too, so with no connection the page is neither rendered nor annotatable. | Read it in the `<pre>` and annotate nothing, or restore the connection and reload. This is the designed fallback, not a bug. |
| Nothing renders, and the console names a file and a digest | A pinned asset failed SRI: the bytes served for that tag are not the bytes the page was built from. | Usually a CDN edge serving mixed versions — reload. If it persists, `python3 skills/notabene/scripts/pin.py --check` names the drifted file. |
| **Dictate** does nothing, or the console reports an insecure context | The page is on a plain `http://` origin that is not localhost — only there is the microphone refused. `file://` and `http://localhost` are both secure contexts. | Serve over localhost or open the file directly; `http://192.168.…` will not work. |
| **Dictate** does nothing and there is **no** context warning | The browser is holding a **denied** mic permission for this origin — the button reads `Mic blocked` and the toast says `Microphone unavailable: …`. Or the ~41 MB model is still arriving: the bar under the composer shows the percentage and MB. | Padlock in the address bar → Microphone → Allow, then press **Dictate** again. On first use, wait for the bar to finish — it caches, so this happens once per browser profile. |
| Notes are gone after a reload | The in-memory fallback above; the page warned on `beforeunload` before you left. | Nothing recovers them. Budget for it on Safari/webviews, where `localStorage` throws. |

## Flags
```
nb <file.md|file.html> [--no-open] [--no-annotate] [--no-dictate] [--out <path>]
```

- `--no-open` — print the generated path instead of opening a browser
- `--no-annotate` — rendered HTML with no annotation layer (the page still parses the markdown from
  the CDN, so it still needs the network)
- `--no-dictate` — the note box opens, the microphone does not, and **Dictate** waits for a press
- `--out <path>` — write exactly here instead of a temp dir; the directory must already exist

`--help` prints that line and exits 0. No file argument is exit 1. An unknown option — including
`--inline-js-css`, removed in 1.0.2, since there is no inlining mode — prints `nb: unknown option …`
plus the usage line and exits 2, so an old script fails loudly instead of silently rendering a page
that needs the network.

## What it does not do
- **No server, no live-reload** — it would rewrite the `.md` under the open page, changing the hash
  and shifting every anchor.
- **No inline agent replies** in each thread — the loop is copy → paste into your agent → apply.
- **No re-anchoring.** Edit the doc and the old notes are dropped; re-matching a note after a
  rewrite is the hard problem the content-hash design avoids.
- **Clipboard only** — no export-to-file, no save button. Paste it where you want it.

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
is no second implementation to rot. A tag whose jsDelivr URL still 404s is a **failure**, not a
warning: the page links that exact URL, so the table cannot be verified and the gate exits 1. The
only warning is a local checkout that differs from the tag — expected mid-edit, harmless, because
the page links the tag rather than this tree.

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

Only `pageBoot.js` is read from `../assets`, at import: a `render.py` copied out of the tree exits
with an error before it parses any arguments. The other four are referenced by URL from the pinned
tag and never opened locally.

## A note on trust
The rendered page executes any raw HTML the markdown contains — that's how markdown works. Fine for
docs you or your agent wrote; think twice before running `nb` on someone else's.

The asset path is the other half: which remote scripts and stylesheets a page executes, and how each
one is verified, is in *What the page downloads*. Records of your notes are stored under the page's
origin in `localStorage`, readable by anything else served from that origin.

## Credits
Built on [mdopen](https://github.com/dahbiahmed/mdopen) by Ahmed Dahbi (MIT) — the renderer and
annotation layer. On-device dictation uses [tinyasr](https://github.com/dkaraush/tinyasr) by Dmitry
Karaush (**Apache-2.0**), including the tinylid language-ID model; voice-activity detection is
[silero-vad](https://github.com/snakers4/silero-vad) (**MIT**), served through that same origin.
Those are the licences of the wasm and the weights this tool downloads and runs — the repo itself
stays MIT. This is an independent repo, not a GitHub fork; upstream history is preserved in git.

## License
MIT
