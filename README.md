# notabene

## What this is

A CLI (`nb foo.md`) renders a Markdown file to a **single styled HTML page**, opens it in the
browser, and lets you **annotate it** — then **copy the annotations back out as markdown** you can
paste straight into a coding agent. The page goes out as one file; the markdown parser and syntax
highlighter are fetched from a CDN, and dictation downloads its voice model and a 3.9 MB language-ID
blob.

Built for the loop where **an agent writes a doc, you read it, and you need to tell it what's
wrong** — without back-and-forth in a terminal:

```sh
nb architecture.md
```

![Annotating a document and copying the notes](docs/demo.gif)

## Why this one

- **One HTML file.** No server, no browser extension, no package install and no
  build step — the CLI uses only the Python 3 standard library. Local images are
  inlined into the page; the markdown → HTML step runs in the browser, loading
  marked + highlight.js from a CDN, and dictation fetches its speech model the
  same way. The page's own CSS and JS are linked from jsDelivr too, so they are
  not carried in the file; `--inline-js-css` puts them back in, offline-safe.
- **Works in any browser** — including the ones embedded in terminals like cmux, or
  an IDE preview pane. It's just an HTML file.
- **Output built for agents.** Notes are quote-anchored, never line-numbered, so the
  agent can still find every one after it rewrites the doc.
- **Agent-agnostic.** The feedback is plain markdown on your clipboard — paste it into
  Claude Code, Codex, or whatever you drive your codebase with.

## What the page downloads

The page does the markdown work, so opening a rendered page makes a few requests — all pinned
versions from jsDelivr over HTTPS:

| Asset | Why |
| --- | --- |
| `marked@15.0.12` | markdown → HTML |
| `@highlightjs/cdn-assets@11.13.0` | syntax highlighting in code blocks |
| `marked-highlight@2.2.4` | wires highlight.js into marked |
| `marked-gfm-heading-id@4.1.5` | heading `id` slugs |
| tinyasr model (~33 MB) + language-ID blob (~3.9 MB) | dictation only, fetched when the page opens |
| notabene's own `styles.css`, `annotate.css`, `annotate.js`, `tinyasr-client.js` | the page's look, the annotation layer, dictation — linked from jsDelivr's GitHub endpoint (a commit sha or tag via `NOTABENE_ASSET_BASE`, `@main` by default) |

They are blocking `<script>` tags, so nothing renders until they land — after that the browser
caches them like any other CDN asset. `--inline-js-css` inlines notabene's four assets instead,
leaving only the parser/highlighter CDN requests — the page then renders offline (raw markdown
fallback) and from `file://` without a network.

`nb page.html` also links those four; nothing else is fetched.

## Annotating

- **Select any text** → a *Comment* pill appears, or press <kbd>⌘K</kbd>;
  <kbd>⌘K</kbd> with nothing selected leaves a general note on the whole doc.
- <kbd>⌘↵</kbd> saves, <kbd>Esc</kbd> cancels. Notes collect in a side panel in
  document order; hover a card to edit (✎) or delete (×) it.
- **Dictate** instead of typing: dictation starts as soon as the note box opens, and
  transcribes on this device (tinyasr as WebAssembly), so audio never leaves the
  machine. Click into the box, start typing, or press Stop to end it. It is the
  expensive download — about 33 MB from a CDN on every page you open, plus a 3.9 MB
  language-ID blob fetched after it — and it needs a secure context (`file://` and
  `http://localhost` both qualify). The language is detected from the speech
  (en / ru / uk); switching mid-utterance costs a replay at ~1.2× realtime, so the
  live text lags the mic for the rest of that sentence.
  `window.NOTABENE_DICTATE = {lang:"ru"}` pins one.
- **Copy for Claude** puts the whole set on your clipboard:

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

Each note carries its section heading and the quoted passage, so the agent can find every one even
after it rewrites the doc. Notes on table cells also name the cell, since a bare `"42%"` could be
anywhere:

```
   > "42%" — in table row "Enterprise", column "Renewal rate"
```

The header names the file by its path relative to where you ran `nb`, so the agent knows exactly
which file to act on. The whole UI follows `prefers-color-scheme` — see `docs/annotated-dark.png`.

## Persistence

Notes are saved to `localStorage`, keyed by a hash of the **markdown source** rather than the file
path: reload, tab discard or browser restart brings notes back, re-running `nb` on an unchanged file
brings them back (the temp path is irrelevant), and an edited doc does **not**, because they're
stale.

Keying on content is what keeps this simple: restore only ever runs against a byte-identical
document, so there's no fuzzy re-anchoring and no orphaned-note UI. Anchors are character offsets
into the document text, which stay valid however many highlights are already applied. Entries older
than 30 days are pruned, and only the 40 most recent documents are kept.

## Images

Local images referenced by the markdown are inlined into the HTML as `data:` URIs by the CLI — the
browser cannot read files, so this has to happen before the page is written, and it is what keeps
them working from a temp dir. Remote (`http(s)`) images are left as-is; missing files get a stderr
warning and keep their path.

## HTML files

`nb page.html` opens the page **as-is** with the annotation layer injected — same notes, same panel,
same copy format. Useful when an agent hands you an HTML artifact instead of markdown.

- The page's own styling is untouched, and the annotation UI carries its own palette
  (following `prefers-color-scheme` independently).
- Relative images and stylesheets keep working: a `<base>` pointing at the original
  directory is injected, and in-page `#links` are patched to compensate.
- `--no-annotate` leaves nothing to inject, so the file opens directly.

## Flags

```
nb <file.md|file.html> [--no-open] [--no-annotate] [--out <path>] [--inline-js-css]
```

- `--no-open` — print the generated path instead of opening a browser
- `--no-annotate` — plain rendered HTML, no annotation layer (the page still parses
  the markdown from the CDN; only the layer is dropped)
- `--out <path>` — write to a specific path instead of a temp dir
- `--inline-js-css` — inline `styles.css`, `annotate.css`, `annotate.js` and
  `tinyasr-client.js` into the page instead of linking them from jsDelivr (see
  below); the page then works offline and from `file://`

## Layout

| File | What it is |
| --- | --- |
| `render.py` | CLI entry: reads + hashes the markdown, inlines local images, emits the page whose boot script parses the markdown from the CDN, opens the browser |
| `styles.css` | Notion-inspired document styling, light + dark |
| `annotate.css` | Client-side annotation layer styling |
| `annotate.js` | Client-side annotation layer (notes, copy, composer, selection pill) |
| `pageBoot.js` | Page-side markdown parser boot (marked + highlight.js from the CDN, raw-markdown fallback) |
| `tinyasr-client.js` | On-device dictation — the recognizer behind the Dictate button, inlined into the page |
| `skills/notabene/` | Agent skill — the render → annotate → apply loop as an installable `SKILL.md` |

The five assets beside `render.py` must stay with it: the script reads them from its own directory
at startup, so a `render.py` copied out on its own exits with an error before it parses any
arguments.

## Install

Not published to any registry — there is nothing to install with `pip` or `npm`. An older
package of the same tool exists on npm, but it carries neither dictation nor the touch selection
fix. Run from a checkout; a bare clone works as-is — Python 3 is the only requirement:

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
ln -s "$PWD/render.py" ~/.local/bin/nb
ln -s "$PWD/render.py" ~/.local/bin/notabene
```

Both names do the same thing; symlink the second if you prefer the full name. A bare clone opened
offline shows the raw markdown in a `<pre>` instead of a rendered article — the designed fallback,
and it still annotates fine.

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

## Credits

Built on [mdopen](https://github.com/dahbiahmed/mdopen) by Ahmed Dahbi (MIT) — the renderer and
annotation layer. On-device dictation uses [tinyasr](https://github.com/dkaraush/tinyasr) by Dmitry
Karaush. This is an independent repo, not a GitHub fork; upstream history is preserved in git.

## License

MIT
