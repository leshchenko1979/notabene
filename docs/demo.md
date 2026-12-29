# notabene — live demo

This page was rendered from a Markdown file by `nb`. It is the real annotation
layer, not a screenshot: **select any text here, then write or dictate a note**
and press **Copy for agent** to get a block you can paste back into a coding
agent.

- Drag-select a sentence → the note composer opens with the quote attached.
- Press the mic and speak → the text lands in the box (or use the keyboard).
- Notes are keyed to this document's content hash, so they come back on reload
  and disappear if the document changes — a stale note is worse than no note.

## What the output looks like

The copy button quotes the text, never line numbers, because the agent
rewrites the file and line numbers drift:

```
Feedback on README.md:

1. "no server, no browser extension"
   → mention that the CDN is the only network call, and that nothing works offline
2. "Notes are keyed to the document's content hash"
   → say what happens to notes after the agent edits the file
```

## Markdown renders the way the source intended

A table, a list, and a code block, to prove the page is a real renderer:

| Input | What the page does |
| --- | --- |
| `nb doc.md` | renders, opens in the browser |
| `nb doc.md --no-open` | renders, prints the path |
| `nb doc.html` | injects the annotation layer into an existing page |

1. Select text.
2. Note it.
3. Hand the notes back to the agent.

Inline code like `--out /tmp/page.html`, **bold**, *italic*, and a
[link back to the repo](https://github.com/leshchenko1979/notabene).

> A blockquote to show the typography.

## Try it for real

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
mkdir -p ~/.local/bin
ln -sf "$PWD/skills/notabene/scripts/render.py" ~/.local/bin/nb
nb README.md
```

You need Python 3 and nothing else — no Node, no build step, no server.
