# mdopen

Render a Markdown file to a **self-contained, styled HTML page**, open it in
the browser, and **annotate it** — then **copy the annotations back out as
markdown** you can paste straight into a coding agent. The page goes out as one
file; the one thing it downloads for itself is the voice model and a 3.9 MB
language-ID blob.

Built for the loop where **an agent writes a doc, you read it, and you need to
tell it what's wrong** — without tedious back-and-forth in a terminal.

```sh
md architecture.md
```

![Annotating a document and copying the notes](docs/demo.gif)

## Why this one

- **One self-contained HTML file.** No server, no build step, no browser
  extension. CSS, JS, and images are all inlined into the page. The one
  exception is dictation, which fetches its speech model and language-ID blob
  from a CDN on demand.
- **Works in any browser** — including the ones embedded in terminals like
  cmux, or an IDE preview pane. It's just an HTML file; if something can
  render HTML, it works.
- **Output built for agents.** Notes are quote-anchored, never line-numbered,
  so the agent can still find every one after it rewrites the doc.
- **Agent-agnostic.** The feedback is plain markdown on your clipboard — paste
  it into Claude Code, Codex, or whatever you drive your codebase with.

## Annotating

- **Select any text** → a *Comment* pill appears, or press <kbd>⌘K</kbd>.
- <kbd>⌘K</kbd> with nothing selected leaves a general note on the whole doc.
- <kbd>⌘↵</kbd> saves, <kbd>Esc</kbd> cancels.
- Notes collect in a side panel, sorted into document order. Hover a card to
  edit (✎) or delete (×) it.
- **Dictate** instead of typing: dictation starts as soon as the note box
  opens, and transcribes on this device (tinyasr as WebAssembly), so audio
  never leaves the machine. Click into the box, start typing, or press Stop to
  end it. It is the
  one thing fetched at runtime — about 33 MB from a CDN, on every page you open,
  plus a 3.9 MB language-ID blob fetched after it — and it needs a secure
  context (`file://` and `http://localhost` both qualify). The language is
  detected from the speech (en / ru / uk); `window.MDOPEN_DICTATE = {lang:"ru"}`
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
URIs, so they render even though the page lives in a temp dir. Remote
(`http(s)`) images are left as-is. Missing files get a warning on stderr and
keep their original path.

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
- `--no-annotate` — plain rendered HTML, no annotation layer
- `--out <path>` — write to a specific path instead of a temp dir

## Layout

| File | What it is |
| --- | --- |
| `render.mjs` | CLI entry: markdown → HTML, injects CSS + JS, opens the browser |
| `styles.mjs` | `CSS` — Notion-inspired document styling, light + dark |
| `annotate.mjs` | `ANNOTATE_CSS` + `ANNOTATE_JS` — the client-side annotation layer |
| `tinyasr-client.mjs` | On-device dictation — the recognizer behind the Dictate button, inlined into the page |
| `skills/mdopen/` | Agent skill — the render → annotate → apply loop as an installable `SKILL.md` |

## Install

Not on npm. This fork is not published — the `@dahbiahmed/mdopen` package is
upstream 0.3.0 and carries neither dictation nor the touch selection fix. Run
from a checkout; edits are live, no install step:

```sh
git clone https://github.com/leshchenko1979/mdopen && cd mdopen
npm install   # or: bun install
ln -s "$PWD/render.mjs" ~/.local/bin/md
```

You get two commands, **`md`** and **`mdopen`**, both doing the same thing
(symlink whichever you like).

> **oh-my-zsh users:** it aliases `md` to `mkdir -p`, and the alias wins over
> the command. Use `mdopen`, or put `unalias md` in your `~/.zshrc`.

### As an agent skill

The loop — render, hand the human a link, collect the notes, apply them — is
also shipped as a skill for whichever agent you drive:

```sh
ln -s "$PWD/skills/mdopen" ~/.claude/skills/mdopen   # Claude Code
```

Point your harness at `skills/mdopen/SKILL.md` however it discovers skills;
the file is plain frontmatter + markdown, no harness-specific glue.

## A note on trust

The rendered page executes any raw HTML the markdown contains — that's how
markdown works. Fine for docs you or your agent wrote; think twice before
running `md` on markdown from someone you don't trust.

## License

MIT
