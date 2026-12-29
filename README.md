# notabene

Reviewing a doc your agent wrote is clumsy in chat: you point at a paragraph by describing it ("no,
the third one, under the schema table") and then type the correction out. The browser review tools
do not fix that — they need Node and a local server, which is no use when the agent lives in a
messenger and can only hand you a link.

notabene renders any Markdown file to one HTML page you annotate in place: select the sentence,
dictate or type the note, press one button, and the notes come back as plain markdown for the agent.
One Python 3 file with nothing to install — no server, no extension, no build step.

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

### Any other agent, or by hand

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
mkdir -p ~/.local/bin
ln -sf "$PWD/skills/notabene/scripts/render.py" ~/.local/bin/nb
nb README.md
```

That needs `~/.local/bin` on your `PATH` (stock macOS does not add it) and Python 3.7+ — nothing
else. A bare clone works as-is; the five asset files in `skills/notabene/assets/` must stay there,
since the script reads them from `../assets` relative to itself. On
Windows symlinks are awkward: run `python skills/notabene/scripts/render.py README.md` from the
checkout instead; the CLI picks the right browser launcher (`open` / `start` / `xdg-open`).

That clone is the install for every other agent — Codex, Cursor, OpenCrabs — and for a human who
just wants the CLI. The skill file is `skills/notabene/SKILL.md`; drop it wherever your agent looks
for skills, and point it at the checkout.

### Then, either way

1. **Select a sentence.** The note box opens by itself.
2. **Type or dictate the note.** <kbd>⌘↵</kbd> saves it.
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
python3 -m unittest discover -s tests   # the CLI: asset modes, href scanner, JSON escaping
node --test 'tests/*.test.js'           # the page's pure JS: paste format, asset cache, language memory
```

The glob must be quoted — `node --test tests/` matches nothing and exits green having run no tests.

## Why this one

- **No Node, no local server.** The review tools in this space want an npm server, a local daemon or
  an editor extension. Here the page is one HTML file you reach by a link — no account, nothing to
  run on the machine that receives it, which is what makes it usable from a messenger.
- **Agent-agnostic.** The feedback is plain markdown on your clipboard — paste it into Claude Code,
  Codex, or whatever you drive your codebase with.
- **On-device dictation.** Press **Dictate** (it starts by itself when the note box opens) and speak;
  the recognizer is tinyasr compiled to WebAssembly, so audio never leaves the machine. It detects
  en / ru / uk from your speech — no language picker.
- **Notes built for agents.** Each note carries its section heading and the quoted passage, and a
  note on a table cell also names the row and column — a bare `"42%"` could be anywhere. Quotes over
  240 characters are elided to head 150 + ` … ` + tail 70, so a long paragraph arrives as a locator,
  not a reprint.
- **Handles HTML artifacts too.** `nb page.html` opens a page as-is with the same notes and the same
  copy format — useful when an agent hands you an HTML artifact instead of markdown.
- **Touch works.** Phone selection turns native handles rather than firing `mouseup`, and the layer
  follows it: the note box opens once the selection stops changing, 16 px textarea, no keyboard
  hints where there is no keyboard.
- **Works in any browser** — including the ones embedded in terminals like cmux, or an IDE preview
  pane. It's just an HTML page.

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

**The tool's own four assets are fetched too, and are not pinned.** `styles.css`, `annotate.css`,
`annotate.js` and `tinyasr-client.js` are linked from
`https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@main/skills/notabene/assets/` by default —
`@main`, which jsDelivr caches for 12 hours, with no `integrity` hash anywhere in the generated
page. Set `NOTABENE_ASSET_BASE` to a tag or commit sha — the full asset directory URL, since the
override replaces the base wholesale — to pin them; that is the mitigation, not a knob.
`--inline-js-css` inlines all four instead, leaving only the parser tags.

**Dictation comes from a second third-party origin.** The wasm, the silero VAD and the 33 MB
weights are served from `https://dkaraush.github.io/tinyasr` (the upstream project's GitHub Pages),
not from jsDelivr — so a page you dictate on talks to two third parties, not one. None of it is
pinned by this repo and none of it carries an `integrity` hash.

**It is also the expensive download, and it is not fetched at open.** The 33 MB model and the
3.9 MB language-ID blob load only when dictation actually starts — on the composer's **Dictate**
press, which the layer fires itself when a note box opens. Two things follow, and both are
surprising: the page does **not** wait for 37 MB before first paint, and the model is **not cached
between opens** — measured 34.69 MiB then 31.87 MiB on the wire across two opens in one Chromium
profile, the model re-fetched in full each time (the CDN serves `max-age=600`). WASM, VAD and the
hints do come from disk cache. A page you never dictate on costs nothing this side.

The four parser/highlighter tags are blocking. `--inline-js-css` removes the other four, which is
what makes a page work from `file://` with no network — but those parser tags stay remote, so
without a connection a rendered page falls back to raw markdown in a `<pre>`. Annotatable, not
rendered.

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
  `window.NOTABENE_DICTATE = {lang:"ru"}` pins one.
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
answer is "they survive a reload" in Chrome and Firefox, "they survive until you reload" there.
Nothing is shared, synced or backed up: the notes live in this browser profile's storage for this
origin, and only there.

## Flags

```
nb <file.md|file.html> [--no-open] [--no-annotate] [--out <path>] [--inline-js-css]
```

- `--no-open` — print the generated path instead of opening a browser
- `--no-annotate` — plain rendered HTML, no annotation layer (the page still parses the markdown
  from the CDN; only the layer is dropped)
- `--out <path>` — write to a specific path instead of a temp dir
- `--inline-js-css` — inline `styles.css`, `annotate.css`, `annotate.js` and `tinyasr-client.js`
  into the page instead of linking them from jsDelivr. The page then works from `file://` and
  renders offline, though the four parser tags above stay remote

`nb --help` prints that line and exits 0. Running `nb` with no file at all is a usage error and
exits 1.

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

## Layout

| File | What it is |
| --- | --- |
| `skills/notabene/scripts/render.py` | CLI entry: reads + hashes the markdown, inlines local images, emits the page whose boot script parses the markdown from the CDN, opens the browser |
| `skills/notabene/assets/styles.css` | Notion-inspired document styling, light + dark |
| `skills/notabene/assets/annotate.css` | Client-side annotation layer styling |
| `skills/notabene/assets/annotate.js` | Client-side annotation layer (notes, copy, composer, selection pill) |
| `skills/notabene/assets/pageBoot.js` | Page-side markdown parser boot (marked + highlight.js from the CDN, raw-markdown fallback) |
| `skills/notabene/assets/tinyasr-client.js` | On-device dictation — the recognizer behind the Dictate button, linked from the CDN like the rest of the layer |
| `docs/demo.md` | Source of the live demo page (`docs/index.html`, served by GitHub Pages) |
| `skills/notabene/SKILL.md` | Agent skill — the render → annotate → apply loop as an installable `SKILL.md` |

The five assets in `skills/notabene/assets/` must stay there: the script reads them from `../assets`
relative to itself at startup, so a `render.py` copied out on its own exits with an error before it
parses any arguments.

## Install

Not published to any registry — there is nothing to install with `pip` or `npm`. Run from a
checkout; a bare clone works as-is. The symlinks above (`nb`, or `notabene` for the long name, both
the same script) make the checkout's edits live with no install step. Keep `render.py` executable —
it has a shebang, and the symlink path breaks without it.

### As an agent skill

The loop — render, hand the human a link, collect the notes, apply them — ships as a skill for
whichever agent you drive:

```sh
ln -s "$PWD/skills/notabene" ~/.claude/skills/notabene   # Claude Code
```

Point your harness at `skills/notabene/SKILL.md` however it discovers skills — plain frontmatter +
markdown, no harness-specific glue.

## A note on trust

The rendered page executes any raw HTML the markdown contains — that's how markdown works. Fine for
docs you or your agent wrote; think twice before running `nb` on someone else's.

The asset path is the other half and it is easy to miss: every page also executes eight remote
scripts, four of them fetched from `@main` with no `integrity` hash (see *What the page downloads*
above). Pinning via `NOTABENE_ASSET_BASE` — or `--inline-js-css` for a self-contained page — is how
you stop depending on whatever `main` happens to hold. Records of your notes are stored under the
page's origin in `localStorage`, readable by anything else served from that origin.

## Credits

Built on [mdopen](https://github.com/dahbiahmed/mdopen) by Ahmed Dahbi (MIT) — the renderer and
annotation layer. On-device dictation uses [tinyasr](https://github.com/dkaraush/tinyasr) by Dmitry
Karaush. This is an independent repo, not a GitHub fork; upstream history is preserved in git.

## License

MIT
