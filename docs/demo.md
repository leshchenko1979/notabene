---
title: notabene — live demo
author: Alexey Leshchenko
status: live
---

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
Feedback on README.md (2 notes)

1. § What the page downloads
   > "no server, no browser extension"
   Mention that the assets always come from the CDN, so with no connection
   the page renders nothing.

2. § Annotating
   > "Notes are keyed to the document's content hash"
   Say what happens to the notes after the agent edits the file.
```

The header carries the file path and the note count, each note names the section it came
from, and the quoted text sits under it as a `>` line. A note left under no heading reads
`(no section)`.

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

## Comparison

Select a cell in this table to see a note come out addressed — the export names the table, the
row and the column, not just the bare quoted number:

| Plan | Renewal rate | Seats |
| --- | --- | --- |
| Starter | 4% | 3 |
| Enterprise | 42% | 50 |

## Diagrams

A mermaid fence is drawn by mermaid.js in a ninth lazy request, and it follows the page's own
theme — dark here, dark diagrams:

```mermaid
flowchart TD
    A["1. Select text"] --> B["2. Write or dictate a note"]
    B --> C["3. Press Copy for agent"]
    C --> D["4. Agent edits the file"]
```

Numbers at the start of a label are literal text, not a markdown list — the renderer escapes them
so mermaid does not print `Unsupported markdown: list` into the diagram.

## Try it for real

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
mkdir -p ~/.local/bin
ln -sf "$PWD/skills/notabene/scripts/render.py" ~/.local/bin/nb
nb README.md
```

You need Python 3 and nothing else — no Node, no build step, no server.
