---
name: notabene
description: >
  Render a Markdown file to one annotatable HTML page and hand it to the human
  as a link; they select text, write or dictate notes, and paste the notes back
  as markdown. Use when a document needs review from the human, or when they
  ask to "notabene" a file.
license: MIT
compatibility: Requires Python 3 and an HTML browser.
metadata:
  author: leshchenko1979
---

# notabene

Render a Markdown file to one styled HTML page; the human annotates it in the
browser and pastes the notes back as plain markdown.

## Run it

```sh
mkdir -p /tmp/annotate
nb <file.md> --no-open --out /tmp/annotate/<name>.html
```

Installed as a plugin, the script lives inside the plugin and there is nothing to
put on `PATH` — call it where it is:

```sh
mkdir -p /tmp/annotate
python3 "${CLAUDE_PLUGIN_ROOT}/skills/notabene/scripts/render.py" <file.md> --no-open --out /tmp/annotate/<name>.html
```

`nb` on `PATH` is the convenience for a manual clone. Install it once:

```sh
git clone https://github.com/leshchenko1979/notabene && cd notabene
ln -sf "$PWD/skills/notabene/scripts/render.py" ~/.local/bin/nb
```

Python 3 stdlib only — nothing to `pip` or `npm`. notabene is not on PyPI: the
`notabene` name there is an unrelated 2015 OpenStack library, so do not install it.

## Hand it over

Reply with a markdown link to the absolute path the render wrote:

```
[spec.html](/tmp/annotate/spec.html)
```

Channels (Telegram, Discord, …) turn a link to a real local file into a
document attachment. One line of prose after it.

Run `nb` from the cwd the human's editor is rooted at — the header of the
pasted block names the file **relative to the cwd you ran it from**, and that
path is how you know which file to edit.

## Then

1. They paste back a block starting `Feedback on <path> (N notes)`.
2. Apply the notes to the source markdown, then re-render for the next round —
   notes are keyed to a hash of the source, so an edited doc starts clean.

## What the page renders

A leading YAML front-matter block (`---` … `---`) is parsed, not rendered as
text: its `title:` key becomes the page title, and the rest of the block is
shown as a compact key/value metadata table above the document in file order —
so a document's `name:`, `description:`, `license:` or `version:` is visible on
the page rather than silently dropped. A nested mapping renders with an empty
value. A ```mermaid fenced block renders as a diagram in the page's own palette
— its colours are read from the page's CSS variables, so it matches a dark page
as well as a light one — and mermaid is fetched only for a document that
actually contains one, so an ordinary page carries no extra download.

## What you will receive

```
Feedback on docs/architecture.md (2 notes)

1. § Database schema
   > "a single users table with a tenant_id column"
   Won't work — tenants need physical isolation for the SOC2 story.

2. General
   Too much detail on schema, not enough on failure modes.
```

A note on a table cell names the table, the row, the column and the cell's
position, since a bare `"42%"` could be anywhere:

```
1. § 3. Cost
   > "42%" — table 2 ("Comparison") row "Enterprise", column "Renewal rate" (row 3 × column 2)
```

A selection outside the document body — the metadata block above the article,
say — is named by where it sits, never by a guessed section:

```
2. front matter › title
   > "Q4 architecture review"
```
