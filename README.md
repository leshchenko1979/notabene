# notabene

Render a Markdown file to a **styled HTML page**, open it in the browser, and
**annotate it** — then **copy the annotations back out as markdown** you can
paste straight into a coding agent. The page goes out as one file; the markdown
parser and syntax highlighter are fetched from a CDN, and dictation downloads
its voice model and a 3.9 MB language-ID blob.

Built for the loop where **an agent writes a doc, you read it, and you need to
tell it what's wrong** — without tedious back-and-forth in a terminal.

```sh
md architecture.md
```

![Annotating a document and copying the notes](docs/demo.gif)

## Why this one

- **One HTML file.** No server, no build step, no browser extension, and no
  package install — the CLI uses only the Python 3 standard library. CSS, JS,
  and local images are all inlined into the page; the markdown → HTML step runs
  in the browser, loading marked + highlight.js from a CDN, and dictation
  fetches its speech model and language-ID blob the same way. Offline, the page
  falls back to showing the raw markdown in a `<pre>`.
- **Works in any browser** — including the ones embedded in terminals like
  cmux, or an IDE preview pane. It's just an HTML file; if something can
  render HTML, it works.
- **Output built for agents.** Notes are quote-anchored, never line-numbered,
  so the agent can still find every one after it rewrites the doc.
- **Agent-agnostic.** The feedback is plain markdown on your clipboard — paste
  it into Claude Code, Codex, or whatever you drive your codebase with.

## What the page downloads

The CLI has no dependencies; the page does the markdown work, so opening a
rendered page makes a few requests. All are pinned versions, fetched from
jsDelivr over HTTPS:

| Asset | Why |
| --- | --- |
| `marked@15.0.12` | markdown → HTML |
| `@highlightjs/cdn-assets@11.13.0` | syntax highlighting in code blocks |
| `marked-highlight@2.2.4` | wires highlight.js into marked |
| `marked-gfm-heading-id@4.1.5` | heading `id` slugs |
| tinyasr model (~33 MB) + language-ID blob (~3.9 MB) | dictation only, fetched when the page opens |

They are blocking `<script>` tags, so nothing renders until they land — after
that the browser caches them like any other CDN asset. **Offline, the page
degrades instead of breaking:** the raw markdown is shown in a `<pre>`, so you
can still read and annotate it, and there are no page errors. HTML files
(`md page.html`) don't fetch anything at all.

## Annotating

- **Select any text** → a *Comment* pill appears, or press <kbd>⌘K</kbd>.
- <kbd>⌘K</kbd> with nothing selected leaves a general note on the whole doc.
- <kbd>⌘↵</kbd> saves, <kbd>Esc</kbd> cancels.
- Notes collect in a side panel, sorted into document order. Hover a card to
  edit (✎) or delete (×) it.
- **Dictate** instead of typing: dictation starts as soon as the note box
  opens, and transcribes on this device (tinyasr as WebAssembly), so audio
  never leaves the machine. Click into the box, start typing, or press Stop to
  end it. It is the expensive download — about 33 MB from a CDN, on every page
  you open, plus a 3.9 MB language-ID blob fetched after it — and it needs a
  secure context (`file://` and `http://localhost` both qualify). The language is
  detected from the speech (en / ru / uk); `window.NOTABENE_DICTATE = {lang:"ru"}`
  pins one.
- **Copy for Claude** puts the whole set on your clipboard:

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

Each note carries its section heading and the quoted passage, so the agent can
find every one even after it rewrites the doc. Notes on table cells also name
the cell, since a bare `"42%"` could be anywhere:

```
   > "42%" — in table row "Enterprise", column "Renewal rate"
```

The header names the file by its path relative to where you ran `md`, so the
agent knows exactly which file to act on.

## Persistence

Notes are saved to `localStorage`, keyed by a hash of the **markdown source**
rather than the file path. So:

- Reload, tab discard, or browser restart → notes come back.
- Re-running `md` on an unchanged file → notes come back (the temp path is
  irrelevant).
- The doc gets edited → notes do **not** come back, because they're stale.

Keying on content is what keeps this simple: restore only ever runs against a
byte-identical document, so there's no fuzzy re-anchoring and no orphaned-note
UI. Anchors are character offsets into the document text, which stay valid
regardless of how many highlights are already applied.

Entries older than 30 days are pruned automatically.

## Dark mode

Follows `prefers-color-scheme`.

![Dark mode](docs/annotated-dark.png)

## Images

Local images referenced by the markdown are inlined into the HTML as `data:`
URIs by the CLI, so they render even though the page lives in a temp dir (the
browser cannot read files, so this has to happen before the page is written).
Remote (`http(s)`) images are left as-is. Missing files get a warning on stderr
and keep their original path.

## HTML files

`md page.html` opens the page **as-is** with the annotation layer injected —
same notes, same panel, same copy format. Useful when an agent hands you an
HTML artifact instead of markdown.

- The page's own styling is untouched, and the annotation UI carries its own
  palette (following `prefers-color-scheme` independently of the page's theme).
- Relative images and stylesheets keep working: a `<base>` pointing at the
  original directory is injected, and in-page `#links` are patched to
  compensate.
- With `--no-annotate` there is nothing to inject, so the original file is
  opened directly.

## Flags

```
md <file.md|file.html> [--no-open] [--no-annotate] [--out <path>]
```

- `--no-open` — print the generated path instead of opening a browser
- `--no-annotate` — plain rendered HTML, no annotation layer (the page still
  parses the markdown from the CDN; only the annotation layer is dropped)
- `--out <path>` — write to a specific path instead of a temp dir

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

## Install

Not published to any registry. The `@dahbiahmed/mdopen` package on npm is the
upstream tool at 0.3.0, which carries neither dictation nor the touch selection
fix. Run from a checkout; there is nothing to install and no build step —
`render.py` has **zero third-party dependencies** (Python 3 standard library
only), so a bare clone works as-is:

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
ln -s "$PWD/render.py" ~/.local/bin/md
```

Python 3 is the only requirement — no packages to install, no `npm` or `pip`.
The markdown parsing happens in the page, which fetches marked + highlight.js
from jsDelivr when you open it (see
[What the page downloads](#what-the-page-downloads)).

You get two commands, **`md`** and **`notabene`**, both doing the same thing
(`~/.local/bin/md` and `~/.local/bin/notabene` both symlink to `render.py`, or
symlink whichever you like).

> **oh-my-zsh users:** it aliases `md` to `mkdir -p`, and the alias wins over
> the command. Use `notabene`, or put `unalias md` in your `~/.zshrc`.

### As an agent skill

The loop — render, hand the human a link, collect the notes, apply them — is
also shipped as a skill for whichever agent you drive:

```sh
ln -s "$PWD/skills/notabene" ~/.claude/skills/notabene   # Claude Code
```

Point your harness at `skills/notabene/SKILL.md` however it discovers skills;
the file is plain frontmatter + markdown, no harness-specific glue.

## A note on trust

The rendered page executes any raw HTML the markdown contains — that's how
markdown works. Fine for docs you or your agent wrote; think twice before
running `md` on markdown from someone you don't trust.

## Credits

Built on [mdopen](https://github.com/dahbiahmed/mdopen) by Ahmed Dahbi (MIT) —
the renderer and annotation layer. On-device dictation uses
[tinyasr](https://github.com/dkaraush/tinyasr) by Dmitry Karaush (WASM speech
recognition). This is an independent repo, not a GitHub fork; upstream history
is preserved in git.

## License

MIT
