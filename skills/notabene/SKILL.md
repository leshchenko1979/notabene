---
name: notabene
description: >
  Render a Markdown file to one annotatable HTML page and hand it to the human
  as a link; they select text, write or dictate notes, and paste the notes back
  as markdown. Use when a document needs review from the human, or when they
  ask to "notabene" a file.
---

# notabene — annotatable Markdown pages

A CLI that turns a Markdown file into one styled HTML page. The human
annotates it in the browser (text or voice), copies the notes, and pastes them
back as plain markdown. Works with any agent — the feedback is just text.

## Install (once)

Python 3 and nothing else — `notabene` has **zero third-party dependencies**
(standard library only): the markdown parser is loaded from a CDN by the page
itself.

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
ln -s "$PWD/render.py" ~/.local/bin/md
```

That is the whole install: no server, no build step, no `pip install`, no
browser extension. `md` runs the file in place, so edits to the repo are live.
The same script also works as a `notabene` command, so `ln -s "$PWD/render.py"
~/.local/bin/notabene` works the same way.

> Do **not** use `npm install -g @dahbiahmed/mdopen`. notabene is **not
> published to npm**; that package is a different, older upstream tool (0.3.0)
> and ships neither dictation nor the touch selection fix — this repo adds both.

## The loop

1. **Render** — `md <file.md> --no-open --out <any absolute path>`.
   `--out` writes to a path you choose; the temp dir is fine too, but you are
   about to hand that path to the human, so pick one you can type back.
2. **Hand it over as a path they can open**, as a markdown link whose target is
   the file that now exists on disk:

   ```
   [spec.html](/tmp/annotate/spec.html)
   ```

   Channels (Telegram, Discord, …) turn a link to a real local file into a
   document attachment; terminals just show the path. Either way, the absolute
   path is what the human needs. One line of prose after it.
3. **They annotate** — select a passage, write or dictate a note, Save, then
   **Copy** in the panel. They paste back a block starting
   `Feedback on <path> (N notes)`.
4. **Apply** the notes to the source markdown, then **re-render** for the next
   round — notes are keyed to a hash of the source, so the edited doc starts
   with no notes on it. Nothing to migrate; that is by design.

Run `md` from the directory the human's editor is rooted at, or at least from a
sensible cwd: the header of the pasted block names the file **relative to the
cwd you ran it from**, and that path is how you know which file to edit.

## The page

- **Select any text** → a *Comment* pill appears; or press <kbd>Ctrl</kbd>+<kbd>K</kbd>
  (<kbd>⌘K</kbd> on Mac) for a note on the whole doc. <kbd>Ctrl</kbd>+<kbd>↵</kbd>
  saves, <kbd>Esc</kbd> cancels. Works on touch: the pill appears from a real
  selection on a phone too.
- **Dictate** — on-device speech recognition (tinyasr, WebAssembly). Starts on
  its own when the note box opens; clicking into the box, typing, or Stop ends
  it. Language is detected from the speech (`en` / `ru` / `uk`); pin it with
  `window.NOTABENE_DICTATE = {lang:"ru"}`. Audio never leaves the browser.
- **The runtime downloads**: the page loads marked + highlight.js (four pinned
  scripts, ~190 KB) from jsDelivr to parse the markdown — offline it falls back
  to showing the raw markdown. Dictation additionally fetches the speech model
  (~33 MB) plus a ~3.9 MB language-ID blob, on every page open — not cached
  between opens. Needs a secure context (`file://` and `http://localhost` both
  qualify).
- **Notes persist** in `localStorage` keyed by a hash of the markdown source:
  an unchanged file gets its notes back whatever the page's path; an edited file
  gets none. Entries older than 30 days are pruned.
- `--no-annotate` renders plain HTML with no annotation layer; `--no-open`
  prints the output path instead of launching a browser.

## Copy format

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

Notes on table cells name the cell, since a bare `"42%"` could be anywhere:

```
   > "42%" — in table row "Enterprise", column "Renewal rate"
```

Anchors are character offsets into the document text, so they survive the doc
being rewritten into different line numbers — but not into different wording.

## When you change notabene itself

Two traps that bite: client code is inlined into the page as plain script text,
so it cannot close over module scope and must never contain a literal `</script>`;
and never read a quote out of a DOM Range after wrapping or `normalize()`. Verify
UI changes by driving a real browser, not by reading the diff.
