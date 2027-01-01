#!/usr/bin/env python3
"""notabene — render a Markdown file to a styled HTML page and open it.

The markdown is parsed in the page, from a CDN, so this CLI has no package
dependencies: Python's standard library reads the file, hashes it and inlines
local images. The browser assets are plain files in ../assets relative to
this script.

The emitted page links those four assets from a PINNED TAG, never from disk:
the checkout is not what the browser loads. So the page carries the SRI of the
tag as it is SERVED (`ASSET_INTEGRITY`, a checked-in table filled by pin.py),
not a digest of the local bytes — a dirty or ahead checkout therefore renders
a page that still loads, and shows the TAGGED assets. That is correct: the
page always links the tag. To see local edits, point NOTABENE_ASSET_BASE at a
base that serves them (an override emits no integrity attributes for these
four).

Usage: nb <file.md|file.html> [--no-open] [--no-annotate] [--no-dictate]
          [--out <path>]
"""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
ASSET_DIR = os.path.join(os.path.dirname(SCRIPT_DIR), "assets")


def _asset_path(name: str) -> str:
    return os.path.join(ASSET_DIR, name)


def _read_asset(name: str) -> str:
    try:
        with open(_asset_path(name), "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        code = errno.errorcode.get(exc.errno, exc.strerror or str(exc))
        sys.stderr.write(f"nb: cannot read asset {name}: {code}\n")
        raise SystemExit(1)


PAGE_BOOT = _read_asset("pageBoot.js")

# The page links the browser assets from jsDelivr's GitHub endpoint rather than
# inlining them, so an `--out` page carries ~85 KB less than the markdown it
# renders. raw.githubusercontent.com is not usable for this: it serves
# text/plain with nosniff. The default pins a release tag, not @main, so the
# bytes at that URL only change when a tag is cut. Bumping the tag means bumping
# this default AND re-running scripts/pin.py; its --check exits non-zero on a
# hash the origin no longer serves.
#
# NOTABENE_ASSET_BASE overrides this base wholesale, so it must include the
# asset path (…/skills/notabene/assets/), not just the repo root; point it at a
# tag or sha for a pinned build.
# The version carries NO "v" prefix. Not because jsDelivr rejects the prefixed
# form — it serves `@v1.0.1` fine — but because the bare form resolved first
# when these tags were new, so it is the spelling that was actually measured
# end to end. Both spellings now return identical bytes (verified 2026-12-29
# for @v1.0.0, @1.0.0, @v1.0.1, @1.0.1 and @main); the bare form is kept for
# consistency with the release tags' numeric version.
PINNED_ASSET_BASE = (
    "https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.2/skills/notabene/assets/"
)
ASSET_BASE = os.environ.get("NOTABENE_ASSET_BASE") or PINNED_ASSET_BASE

# SRI for the tool's OWN four assets is emitted ONLY when ASSET_BASE is the
# pinned default, and it is the digest of the PINNED TAG as jsDelivr serves it
# (ASSET_INTEGRITY below) — a pure lookup, never a digest of the local file.
# Hashing the checkout was a category error: the page never loads the checkout,
# so the browser only agreed while HEAD sat exactly on the tag, and any local
# edit made all four fail SRI and the page render nothing. Under
# NOTABENE_ASSET_BASE the user is pointing at bytes this checkout has never seen
# (their fork, a local server, a stale copy), so a table hash would not match
# and the browser would BLOCK the script — losing the annotation layer
# entirely. That asymmetry is deliberate: the npm parser tags (INTEGRITY)
# always carry SRI because they are immutable version-pinned npm paths that no
# override changes; these four are emitted without SRI under an override rather
# than risk breaking the page.
ASSET_BASE_PINNED = ASSET_BASE == PINNED_ASSET_BASE


def _js_json(value) -> str:
    """JSON for a JS literal, with < escaped so it cannot close the script."""
    if isinstance(value, str):
        s = json.dumps(value, ensure_ascii=False)
    elif isinstance(value, dict):
        s = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        s = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return s.replace("<", "\\u003c")


def _esc(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "avif": "image/avif",
    "bmp": "image/bmp",
}

_ABS_HREF_RE = re.compile(r"^[a-z][a-z0-9+.-]*:|^//", re.IGNORECASE)
_MASK_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def inline_src(href: str, md_dir: str, warn: bool = True) -> str:
    if _ABS_HREF_RE.search(href):
        return href  # http:, data:, //cdn
    clean = re.sub(r"[?#].*$", "", href)
    ext = clean[clean.rfind(".") + 1:].lower()
    mime = MIME.get(ext)
    if not mime:
        return href
    try:
        from urllib.parse import unquote

        target = os.path.abspath(os.path.join(md_dir, unquote(clean)))
        with open(target, "rb") as fh:
            buf = fh.read()
    except (OSError, ValueError):
        if warn:
            sys.stderr.write(
                f"md: image not found, leaving path as-is: {clean}\n"
            )
        return href
    if len(buf) > 20 * 1024 * 1024:
        if warn:
            sys.stderr.write(
                f"md: image too large to inline (>20MB): {clean}\n"
            )
        return href
    encoded = base64.b64encode(buf).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _unescape_md(s: str) -> str:
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", s)


def norm_href(raw: str | None) -> str:
    h = (raw or "").strip()
    if len(h) > 1 and h.startswith("<") and h.endswith(">"):
        h = h[1:-1]
    return _unescape_md(h)


def mask_code(md: str) -> str:
    lines = md.split("\n")
    fence: str | None = None
    for i, line in enumerate(lines):
        m = _MASK_FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            else:
                lines[i] = " " * len(line)
                continue
        elif m:
            fence = m.group(1)
            continue
        # Outside a fence (and on fence boundary lines), blank code spans.
        lines[i] = re.sub(
            r"`+[^`]*`+", lambda mm: " " * len(mm.group(0)), line
        )
    return "\n".join(lines)


# A fence's info string: what follows the run of backticks/tildes on the
# opening line. `mermaid` is the word we are looking for, and the fence is
# case-insensitive about it.
_FENCE_INFO_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`~]*)")


def _has_mermaid(md: str) -> bool:
    """Does the document contain a ```mermaid (or ~~~mermaid) fence?

    The 2.5 MB mermaid bundle is fetched ONLY for a page that has a diagram,
    so this decides whether the page emits the loader at all. It walks the
    document tracking the OPEN fence, so a `mermaid` line inside a ```python
    block does not count, and accepts any run of 3+ backticks or tildes at up
    to three spaces of indent. A fence is closed by a run of the same
    character at least as long as the opener. Simple on purpose: this is a
    well-formed-input detector, not a CommonMark parser.
    """
    fence: str | None = None
    for line in md.split("\n"):
        m = _FENCE_INFO_RE.match(line)
        if fence is not None:
            # A closing fence is a run of the same char, at least as long, and
            # carries no info string of its own.
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                    and not m.group(2):
                fence = None
            continue
        if not m:
            continue
        info = m.group(2).strip().lower()
        # The info string's first word, matching pageBoot.js's own test — a
        # ```mermaid fence and a ```mermaid extra-words one both count, and
        # the two decisions can never disagree. (`{.mermaid}` class shorthand
        # is not handled: marked does not honour it either, so a page would not
        # carry a div to render into.)
        if info == "mermaid":
            return True
        fence = m.group(1)
    return False


# mermaid@11 paints a node or edge label by running the label TEXT through its
# own markdown renderer (marked) and then whitelisting the token types it
# knows: text, strong, em, paragraph, space, html, escape. Every other token is
# NOT rendered — the label is replaced by the literal string
# `Unsupported markdown: <type>`. So a label that merely LOOKS like a list
# (`1. Markdown file`), a codespan, a link, a table or a heading breaks the
# diagram, and the only place to fix it is the diagram source: a backslash in
# front of the marker makes marked emit an `escape` token, which is whitelisted
# and renders as the literal character. Every rule below was checked against
# the pinned mermaid@11.4.1 bundle rather than guessed from the md spec.
#
# Only label TEXT is rewritten. A diagram's structural bytes (the header, node
# ids, arrows, subgraph/class/style/click lines, `%%` comments) are copied
# through verbatim — rewriting those would change the diagram instead of the
# way its text is painted.

# Lines that carry mermaid syntax rather than label text. A `%%` comment
# quoting something, or a `click A "https://..."`, must not be read as a label
# and rewritten. Recognised at a line start, outside any label.
_SKIP_LINE = re.compile(
    r"^\s*(?:%%|click\b|classDef\b|class\s|style\s|linkStyle\b|direction\b"
    r"|accTitle\b|accDescr\b)"
)

# A leading block marker at a line start, which marked would turn into a block
# token: `N. `/`N) ` an ordered list, `- `/`* `/`+ ` a bullet, `#` a heading,
# `>` a blockquote, and a line of three or more `-`/`*`/`_`/`=` an hr or a
# setext underline.
_LINE_ORDERED = re.compile(r"^(\s*\d+)([.)])(?=[ \t]|$)")
_LINE_BULLET = re.compile(r"^(\s*)([-*+])(?=[ \t]|$)")
_LINE_HASH = re.compile(r"^(\s*)(#+)(?=[ \t]|$)")
_LINE_ANGLE = re.compile(r"^(\s*)(>+)")
_LINE_MARKS = re.compile(r"^(\s*)([-*_=]{3,})[ \t]*$")
# A GFM table delimiter row: only pipes, dashes, colons and spaces, with at
# least one dash. `| a |` above it is what makes the pair lex as a `table`.
_TABLE_SEP = re.compile(r"^[\s:|-]*-[\s:|-]*$")
# Four spaces at a line start is an indented code block. `&nbsp;` is invisible
# to the lexer's indentation test and renders as the same width, so the label
# keeps its look and loses the `code` token.
_INDENT_CODE = re.compile(r"^(?: {4}|\t)")


def _escape_inline(s: str) -> str:
    """Mark the inline constructs marked would tokenise inside a paragraph."""
    s = re.sub(r"(?<!\\)`", r"\\`", s)      # codespan
    s = re.sub(r"(?<!\\)~", r"\\~", s)       # del (~~text~~)
    s = re.sub(r"(?<!\\)\[", r"\\[", s)     # link / image / reference
    s = re.sub(r"(?<!\\)\]", r"\\]", s)
    # Marking the colon defuses both `[label](https://x)` and the autolink
    # `<https://x>`: either way marked sees text, not a link.
    s = re.sub(r"(?<!\\)://", r"\\://", s)
    # marked's GFM autolinker promotes a bare `www.` or a `user@host` to a
    # link token, which the label whitelist rejects.
    s = re.sub(r"(?<!\\)www\.", r"www\\.", s)
    s = re.sub(r"(?<=[-\w])@(?=[-\w])", r"\\@", s)
    return s


def _escape_line(line: str) -> str:
    """Escape one line of label text: a block marker first, then inline.

    The block pass only rewrites the marker itself and hands the REST of the
    line to the inline pass, because both can be present at once: a label of
    `1. Read `config.yaml`` is an ordered list AND a codespan, and fixing one
    of the two still leaves the label unrenderable.
    """
    # A GFM table delimiter row is the one shape no per-character escape can
    # reach: `| a |` above `| --- |` lexes as a single `table` token, which the
    # whitelist does not know. Marking the pipes demotes the row to text, and
    # the whole table then renders as the literal lines it is.
    if "|" in line and _TABLE_SEP.match(line):
        return line.replace("|", r"\|")
    if _INDENT_CODE.match(line):
        # Four spaces is an indented code block. `&nbsp;` is invisible to the
        # lexer's indentation test and renders as the same gap, so the label
        # keeps its shape and loses the `code` token.
        line = re.sub(r"^(?: {4}|\t)", "&nbsp;" * 4, line, count=1)
    m = _LINE_MARKS.match(line)
    if m:
        # `---` alone is an hr, and one line of it under text is a setext
        # heading; marking every character is the only form marked ignores.
        return _escape_inline(m.group(1) + "".join("\\" + c for c in m.group(2)))
    for pattern in (_LINE_ORDERED, _LINE_BULLET):
        m = pattern.match(line)
        if m:
            line = m.group(1) + "\\" + m.group(2) + line[m.end():]
            break
    else:
        for pattern in (_LINE_HASH, _LINE_ANGLE):
            m = pattern.match(line)
            if m:
                line = (m.group(1) + "".join("\\" + c for c in m.group(2))
                        + line[m.end():])
                break
    return _escape_inline(line)


def _mermaid_escape_label(text: str) -> str:
    """Escape the text of ONE label, with no delimiters around it."""
    return "\n".join(_escape_line(ln) for ln in text.split("\n"))


# The delimiter pairs mermaid itself uses to quote a label: `A[...]`,
# `A(...)`, `A{...}`, plus the `|...|` an edge label uses.
_LABEL_CLOSER = {"[": "]", "(": ")", "{": "}"}


def _mermaid_escape_labels(src: str) -> str:
    """Escape every label in a mermaid diagram source, structurally inert.

    A label is whatever sits between delimiters mermaid already recognises: a
    `"..."` quoted string, a `[...]`/`(...)`/`{...}` shape label, or a `|...|`
    edge label. Everything outside those delimiters — the diagram header, node
    ids, arrows, keywords — is copied through byte for byte, so this pass can
    change the text a diagram paints but never its structure.

    Delimiters nest (`A[label "quoted"]`) and are tracked on a stack. A
    backslash the author already wrote is copied as a pair, so the character
    it protects is never mistaken for a delimiter.
    """
    out: list[str] = []
    buf: list[str] = []  # label text collected since the last delimiter
    stack: list[str] = []  # closing delimiters we are currently inside
    i, n = 0, len(src)
    at_line_start = True

    def close(delim: str) -> None:
        # Escape what has been collected, then re-attach the delimiter. One
        # buffer, so the escaping can never reorder the diagram.
        if buf:
            out.append(_mermaid_escape_label("".join(buf)))
            buf.clear()
        out.append(delim)

    while i < n:
        ch = src[i]
        if not stack and at_line_start:
            end = src.find("\n", i)
            if end == -1:
                end = n
            line = src[i:end]
            if _SKIP_LINE.match(line):
                out.append(line)
                i = end
                continue
            at_line_start = False
        if stack:
            top = stack[-1]
            if ch == "\\" and i + 1 < n:
                buf.append(src[i:i + 2])
                i += 2
                continue
            if top == '"':
                if ch == '"':
                    stack.pop()
                    close('"')
                else:
                    buf.append(ch)
                i += 1
                continue
            # Inside a shape label a quote starts a quoted region of its own,
            # but the quote is part of the text, so it is emitted, not dropped.
            if ch == '"':
                stack.append('"')
                close('"')
                i += 1
                continue
            if ch in _LABEL_CLOSER:
                stack.append(_LABEL_CLOSER[ch])
                close(ch)
                i += 1
                continue
            if ch == top:
                stack.pop()
                close(ch)
                i += 1
                continue
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            stack.append('"')
            close('"')
        elif ch in _LABEL_CLOSER:
            stack.append(_LABEL_CLOSER[ch])
            close(ch)
        elif ch == "|":
            # `A -->|edge label| B`. A lone pipe outside any label is not
            # mermaid syntax, so an unpaired one simply stays text.
            stack.append("|")
            close(ch)
        else:
            out.append(ch)
            if ch == "\n":
                at_line_start = True
        i += 1
    if buf:
        out.append(_mermaid_escape_label("".join(buf)))
    return "".join(out)


def _mermaid_label_hazards(src: str) -> list[str]:
    """Label constructs the escape table leaves as written, with the reason.

    Each of these is either something a backslash cannot neutralise or markup
    the author put there on purpose; rather than mangle the diagram the render
    names it on stderr, once, with the file and the diagram's ordinal.
    """
    found: list[str] = []
    if re.search(r"<\s*(?:script|style)\b", src, re.IGNORECASE):
        found.append("raw <script>/<style> in a label")
    if re.search(r"(?m)^[ \t]*~~~", src):
        found.append("a ~~~ fence inside a label")
    return found


def _mermaid_fences(md: str, label: str | None = None) -> str:
    """Rewrite the BODY of every ```mermaid fence in a markdown document.

    This is the text the page boots from, so escaping here is what makes the
    diagram mermaid loads paint its labels instead of reporting them as
    unsupported markdown. The fence lines themselves are untouched — still a
    ```mermaid fence with the same run of backticks — so `_has_mermaid` and
    the page's code renderer keep recognising it. `label` is only the name the
    stderr line carries; this never raises.
    """
    out: list[str] = []
    fence: str | None = None
    body: list[str] = []
    ordinal = 0
    for line in md.split("\n"):
        m = _FENCE_INFO_RE.match(line)
        if fence is not None:
            closed = (m and m.group(1)[0] == fence[0]
                      and len(m.group(1)) >= len(fence) and not m.group(2))
            if closed:
                escaped = _mermaid_escape_labels("\n".join(body))
                for reason in _mermaid_label_hazards(escaped):
                    sys.stderr.write(
                        f"nb: {label or 'document'} diagram {ordinal}: "
                        f"{reason} left as written\n"
                    )
                out.append(escaped)
                out.append(line)
                fence = None
                body = []
            else:
                body.append(line)
            continue
        if m and m.group(2).strip().lower() == "mermaid":
            fence = m.group(1)
            ordinal += 1
        out.append(line)
    if fence is not None:
        # An unterminated fence runs to the end of the document in the page's
        # parser too, so its labels are escaped the same way.
        out.append(_mermaid_escape_labels("\n".join(body)))
    return "\n".join(out)


def _mermaid_block(emit: bool) -> str:
    """The style block and lazy loader for ```mermaid fences, or "".

    Nothing here runs on a page with no diagram: both parts exist only when
    `emit` is true. The loader is emitted AFTER the boot script, so the
    `.notabene-mermaid` divs the boot created are in the DOM by the time it
    looks for them — and it fetches mermaid dynamically rather than as a
    blocking tag, so a slow or failed CDN cannot hold up the page. The raw
    fence text stays visible until (and if) mermaid replaces it.
    """
    if not emit:
        return ""
    css = (
        "<style>"
        ".notabene-mermaid{overflow-x:auto;margin:1.2em 0;text-align:center}"
        ".notabene-mermaid:not([data-processed]){font:13px/1.45 ui-monospace,SFMono-Regular,"
        "Menlo,Consolas,monospace;white-space:pre;text-align:left;padding:.8em 1em;"
        "border:1px solid rgba(127,127,127,.28);border-radius:6px;overflow-x:auto}"
        "</style>"
    )
    url_js = _js_json(MERMAID)
    sri_js = _js_json(MERMAID_INTEGRITY)
    # The theme is derived from the PAGE's own :root custom properties rather
    # than hardcoded here, because styles.css is linked from a pinned release
    # tag: a palette tweak lands in the browser long before this script is
    # re-tagged, and a copy baked into the loader would drift into a lookalike.
    # The literal after each `||` is only the fallback for an empty variable
    # (a page whose stylesheet failed to load), so the diagram still renders
    # legibly instead of with empty colours. `prefers-color-scheme` picks the
    # fallback set AND mermaid's own base theme, so mermaid's defaults line up
    # with the overrides in both schemes.
    theme_js = (
        "var dark=!!(window.matchMedia&&"
        "window.matchMedia('(prefers-color-scheme: dark)').matches);"
        "var init={startOnLoad:false};"
        "try{"
        "var cs=getComputedStyle(document.documentElement);"
        "var cv=function(n,f){var v=(cs.getPropertyValue(n)||'').trim();"
        "return v||f;};"
        "init={startOnLoad:false,theme:dark?'dark':'default',themeVariables:{"
        "background:cv('--bg',dark?'#191919':'#ffffff'),"
        "primaryColor:cv('--block-bg',dark?'#252525':'#f7f6f3'),"
        "primaryTextColor:cv('--fg',dark?'#d4d4d2':'#37352f'),"
        "primaryBorderColor:cv('--border-strong',dark?'#ffffff26':'#37352f2e'),"
        "secondaryColor:cv('--block-bg',dark?'#252525':'#f7f6f3'),"
        "secondaryTextColor:cv('--fg',dark?'#d4d4d2':'#37352f'),"
        "tertiaryColor:cv('--bg',dark?'#191919':'#ffffff'),"
        "lineColor:cv('--fg',dark?'#d4d4d2':'#37352f'),"
        "textColor:cv('--muted',dark?'#9b9b98':'#787066'),"
        # The page's own code stack (assets/styles.css), so the diagram's text
        # sits in the same face as a `code` span rather than a browser default.
        "fontFamily:'\\\"SF Mono\\\",ui-monospace,SFMono-Regular,Menlo,"
        "Consolas,\\\"Liberation Mono\\\",monospace',"
        "fontSize:'14px'"
        "}};"
        "}catch(e){}"
        "window.mermaid.initialize(init);"
    )
    # The whole body is wrapped so that no line of it can throw synchronously:
    # a missing DOM, a blocked script or a mermaid that fails to evaluate must
    # all leave the `<pre>`-like text in place, never break the page.
    loader = (
        "<script>"
        "(function(){"
        "try{"
        "if(window.__notabeneMermaidArmed)return;"
        "var els=document.querySelectorAll('.notabene-mermaid');"
        "if(!els.length)return;"
        "window.__notabeneMermaidArmed=true;"
        "var s=document.createElement('script');"
        f"s.src={url_js};"
        f"s.integrity={sri_js};"
        "s.crossOrigin='anonymous';"
        "s.onload=function(){"
        "try{"
        "if(!window.mermaid||!window.mermaid.render)return;"
        + theme_js +
        "var es=document.querySelectorAll('.notabene-mermaid');"
        "for(var i=0;i<es.length;i++){(function(el,n){"
        "var txt=el.textContent||'';"
        "try{"
        "var out=window.mermaid.render('notabene-mermaid-'+(n+1),txt);"
        "var done=function(res){"
        "var svg=res;"
        "if(res&&typeof res==='object'){svg=res.svg;}"
        "if(typeof svg!=='string'||!svg){return;}"
        "el.innerHTML=svg;"
        "if(res&&typeof res.bindFunctions==='function'){"
        "try{res.bindFunctions(el);}catch(e){}"
        "}"
        "el.setAttribute('data-processed','1');"
        "};"
        "if(out&&typeof out.then==='function'){out.then(done,function(){});}"
        "else{done(out);}"
        "}catch(e){}"
        "})(es[i],i);}"
        "}catch(e){}"
        "};"
        "s.onerror=function(){};"
        "(document.head||document.documentElement).appendChild(s);"
        "}catch(e){}"
        "})();"
        "</script>"
    )
    return "\n" + css + "\n" + loader


def _is_md_punct(ch: str) -> bool:
    o = ord(ch)
    return (
        (33 <= o <= 47)
        or (58 <= o <= 64)
        or (91 <= o <= 96)
        or (123 <= o <= 126)
    )


def scan_image_hrefs(md: str) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []

    def add(raw: str, at: int) -> None:
        href = norm_href(raw)
        if not href:
            return
        line_start = md.rfind("\n", 0, at) + 1
        indent_match = re.match(r"[ \t]*", md[line_start:])
        indent = indent_match.group(0) if indent_match else ""
        confident = len(indent) < 4 and "\t" not in indent
        found.append((href, confident))

    n = len(md)
    # inline: ![alt](dest "title") — dest may be <angled>, may carry balanced
    # parens, and may even start on the next line.
    i = 0
    while i < n - 1:
        if md[i] != "!" or md[i + 1] != "[":
            i += 1
            continue
        j = i + 2
        while j < n:
            if md[j] == "\\":
                j += 2
                continue
            if md[j] == "]":
                break
            j += 1
        if j >= n or md[j] != "]" or j + 1 >= n or md[j + 1] != "(":
            i += 1
            continue
        k = j + 2
        while k < n and md[k].isspace():
            k += 1
        if k < n and md[k] == "<":
            e = k + 1
            while e < n and md[e] != ">" and md[e] != "\n":
                if md[e] == "\\":
                    e += 1
                e += 1
            if e >= n or md[e] != ">":
                i += 1
                continue
            add(md[k + 1:e], i)
            i += 1
            continue
        start = k
        depth = 0
        while k < n:
            c = md[k]
            # marked's href pattern excludes whitespace outright, so a
            # backslash only escapes punctuation — `a\ b.png` is not a link
            # at all, and skipping the space here would invent a href nothing
            # will ever ask for.
            if c == "\\" and k + 1 < n and _is_md_punct(md[k + 1]):
                k += 2
                continue
            if c == "(":
                depth += 1
                k += 1
                continue
            if c == ")":
                if not depth:
                    break
                depth -= 1
                k += 1
                continue
            if c.isspace():
                break
            k += 1
        if k > start:
            add(md[start:k], i)
        i += 1

    # `[id]: href` definitions, then the reference forms that consume them:
    # `![alt][id]`, `![id][]` and the shortcut `![id]`.
    defs: dict[str, tuple[str, int]] = {}
    def_re = re.compile(
        r"^ {0,3}\[([^\]\n]+)\]:[ \t]*(<[^>\n]*>|\S+)", re.MULTILINE
    )
    for m in def_re.finditer(md):
        key = re.sub(r"\s+", " ", m.group(1).strip()).lower()
        if key not in defs:
            defs[key] = (m.group(2), m.start())

    def hit(key: str | None, at: int) -> None:
        norm = re.sub(r"\s+", " ", (key or "").strip()).lower()
        d = defs.get(norm)
        if d:
            add(d[0], at)

    for m in re.finditer(r"!\[([^\]\n]*)\]\[([^\]\n]*)\]", md):
        hit(m.group(2) or m.group(1), m.start())
    for m in re.finditer(r"!\[([^\]\n]+)\](?!\[|\()", md):
        hit(m.group(1), m.start())
    return found


def image_map(md: str, md_dir: str) -> dict[str, str]:
    seen: set[str] = set()
    out: dict[str, str] = {}
    for href, confident in scan_image_hrefs(mask_code(md)):
        key = ("" if confident else "\u0000") + href
        if key in seen:
            continue
        seen.add(key)
        inlined = inline_src(href, md_dir, confident)
        if inlined != href:
            out[href] = inlined
    return out


_BOM = "\ufeff"
_FM_KEY_RE = re.compile(r"^([^\s:#][^:]*):(.*)$")


def _parse_front_matter_block(block: list[str]) -> dict[str, str]:
    """Flat key/value pairs from the lines between the `---` delimiters.

    Only the subset a page actually needs is parsed: `key: value`, quoted
    values, a `>`/`|` block scalar, and a key whose value is only a nested
    mapping (stored as "" — never built into a dict, because nothing on the
    page reads one). A line outside that shape is skipped rather than fatal:
    this is document metadata and a syntax quirk must never stop a render.
    """
    meta: dict[str, str] = {}
    i = 0
    n = len(block)
    while i < n:
        line = block[i].rstrip()
        i += 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line[:1] in (" ", "\t"):
            continue  # an indented line with no key above it
        m = _FM_KEY_RE.match(line)
        if not m:
            continue  # malformed: skipped, not fatal
        key = m.group(1).strip().lower()
        if not key:
            continue
        raw_val = m.group(2).strip()
        # More-indented (or blank) lines belong to this key — either the body
        # of a block scalar or a nested mapping we deliberately do not build.
        tail: list[str] = []
        while i < n and (not block[i].strip() or block[i][:1] in (" ", "\t")):
            tail.append(block[i].rstrip())
            i += 1
        if raw_val in (">", "|"):
            meta[key] = _block_scalar(raw_val, tail)
        elif raw_val == "":
            meta[key] = ""  # nested mapping (or nothing): keep the key, no dict
        else:
            val = raw_val
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            meta[key] = val.strip()
    return meta


def _block_scalar(indicator: str, lines: list[str]) -> str:
    """The value of a `>` (folded) or `|` (literal) block scalar.

    The block's own indentation is removed from every line first, then leading
    and trailing blank lines are dropped: `>` joins the rest with a single
    space, `|` keeps the newlines.
    """
    nonblank = [ln for ln in lines if ln.strip()]
    if not nonblank:
        return ""
    indent = min(len(ln) - len(ln.lstrip()) for ln in nonblank)
    dedented = [ln[indent:] if ln.strip() else "" for ln in lines]
    while dedented and not dedented[0].strip():
        dedented.pop(0)
    while dedented and not dedented[-1].strip():
        dedented.pop()
    if indicator == ">":
        return " ".join(ln.strip() for ln in dedented if ln.strip())
    return "\n".join(dedented).strip()


def split_front_matter(src: str) -> tuple[dict[str, str], str]:
    """Split a leading `---` front-matter block off a markdown document.

    Returns `(meta, body)` where `meta` is the parsed flat block and `body` is
    the rest of the document with the block — delimiters included — gone.

    The block is recognised ONLY when the opening delimiter is the very first
    line (`---`, trailing whitespace tolerated) AND a closing `---` or `...`
    line exists. Everything else returns `({}, src)` byte-identical, because a
    document that merely STARTS with `---` is also how markdown spells a
    horizontal rule and a setext heading: eating the top of such a document
    would silently delete its text. Never raises.
    """
    text = src[1:] if src.startswith(_BOM) else src
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        return {}, src
    close = -1
    for i in range(1, len(lines)):
        # rstrip, not strip: trailing whitespace (and the \r of a CRLF file)
        # is tolerated, leading spaces are not — an indented `---` is body text.
        if lines[i].rstrip() in ("---", "..."):
            close = i
            break
    if close == -1:
        return {}, src
    try:
        meta = _parse_front_matter_block(lines[1:close])
    except Exception:  # pragma: no cover — a parser bug must not stop a render
        meta = {}
    body_lines = lines[close + 1:]
    # The convention puts one blank line between the block and the text; drop
    # at most that one, so a document that really opens with blank lines keeps
    # them.
    if body_lines and not body_lines[0].strip():
        body_lines = body_lines[1:]
    return meta, "\n".join(body_lines)


def _front_matter_block(meta: dict[str, str]) -> str:
    """The document's metadata as a visible block, or "" when there is none.

    The block is emitted as a SIBLING BEFORE `<article class="markdown-body">`
    on purpose: annotate.js anchors the user's notes to nodes inside
    `.markdown-body`, so a node that appears or disappears ahead of the body
    text would renumber that tree and detach every existing annotation from
    the paragraph it was written on. Sitting outside the article, the metadata
    is visible without ever being part of the annotated document.

    Rendered server-side rather than through marked, because the front matter
    is deliberately NOT in the markdown payload handed to the parser — it is
    metadata, not body text.

    The CSS is an inline `<style>` emitted with the block, not a rule in
    assets/styles.css: the page links that stylesheet from a PINNED RELEASE
    TAG, so a local edit would sit in this checkout and never reach a browser
    until the tag is cut again. Everything here is expressed in the page's own
    custom properties (--block-bg, --border, --muted, --fg, --code-bg), so the
    block follows the light/dark sets in styles.css without naming a colour.

    Keys keep the order they appeared in the file (`split_front_matter` builds
    an ordered dict); a nested mapping arrives as "" and is shown as an empty
    value — the key is real, its expansion is not built.
    """
    if not meta:
        return ""
    rows = "".join(
        f'<tr><th scope="row">{_esc(k)}</th><td>{_esc(v)}</td></tr>'
        for k, v in meta.items()
    )
    css = (
        "<style>"
        # Same measure as .markdown-body (720px + 60px gutters) so the block
        # lines up with the article text it introduces, and the same 680px
        # breakpoint the article's own gutter shrinks at.
        ".notabene-frontmatter{max-width:720px;margin:0 auto;padding:24px 60px 0;"
        "font-size:.8em;line-height:1.5;overflow-x:auto}"
        "@media (max-width:680px){.notabene-frontmatter{padding:16px 24px 0}}"
        ".notabene-frontmatter table{width:100%;border-collapse:collapse;"
        "background:var(--block-bg);border:1px solid var(--border);border-radius:6px}"
        ".notabene-frontmatter th,.notabene-frontmatter td{padding:.34em .7em;"
        "text-align:left;vertical-align:top;border-bottom:1px solid var(--border)}"
        ".notabene-frontmatter tr:last-child th,.notabene-frontmatter tr:last-child td"
        "{border-bottom:0}"
        ".notabene-frontmatter th{width:1%;white-space:nowrap;font-weight:600;"
        "color:var(--muted);background:var(--code-bg)}"
        ".notabene-frontmatter td{color:var(--fg);word-break:break-word;"
        "white-space:pre-wrap;"
        'font-family:"SF Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,'
        '"Liberation Mono",monospace}'
        "@media print{.notabene-frontmatter{max-width:none;padding:0 0 .8em}"
        ".notabene-frontmatter table{background:none}}"
        "</style>"
    )
    block = (
        '<div class="notabene-frontmatter">'
        f"<table>{rows}</table>"
        "</div>"
    )
    return "\n" + css + "\n" + block + "\n"


# Pinned to the versions the page was written against (see git history):
# highlight.js comes from @highlightjs/cdn-assets because
# `highlight.js/lib/common.min.js` on a CDN is a broken build that calls
# require("./core").
CDN = {
    "marked": "https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js",
    "hljs": "https://cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.13.0/highlight.min.js",
    "markedHighlight": "https://cdn.jsdelivr.net/npm/marked-highlight@2.2.4/lib/index.umd.js",
    "headingId": "https://cdn.jsdelivr.net/npm/marked-gfm-heading-id@4.1.5/lib/index.umd.js",
}

# SRI for the four npm parser scripts: sha384 of the exact URL in CDN, computed
# by scripts/pin.py and verified by fetching each URL twice before committing.
# These are immutable version-pinned npm paths, so the bytes never change and a
# stale hash means a version bump that forgot to re-pin — pin.py --check is the
# gate. Unlike the tool's own assets (see ASSET_BASE_PINNED), these attributes
# are ALWAYS emitted, including under NOTABENE_ASSET_BASE: an override changes
# where annotate.js and friends come from, not the npm scripts.
INTEGRITY = {
    "marked": "sha384-948ahk4ZmxYVYOc+rxN1H2gM1EJ2Duhp7uHtZ4WSLkV4Vtx5MUqnV+l7u9B+jFv+",
    "hljs": "sha384-UMsiOjbmGv1ol2vjUtOTDPN71jmOgxg9XMx1COgalJlvYvOoWBCdSHphcif+1FuY",
    "markedHighlight": "sha384-BjBE0bY2PIGsLgdqaC1+iwO397c7jxwJdNszWabXYxrbMXBTS9QCPxXJElH8xOE/",
    "headingId": "sha384-AfBBApo8mdLz/88akCqlD8FBp9ckhcuqWvfy2E32yJ/5u9z858eGxW7sLxvEdOgR",
}

# SRI for the tool's OWN four assets — the digests of the PINNED TAG as served
# by jsDelivr's GitHub endpoint, NOT of the local checkout. The page links the
# tag (PINNED_ASSET_BASE), so these are the bytes the browser will actually
# hash; a digest of a local file would be right only while HEAD sits on the tag,
# and a wrong integrity attribute blocks the script and drops the layer.
# Regenerate with `python3 skills/notabene/scripts/pin.py --write-sri`;
# `pin.py --check` fails if any of these disagrees with what the CDN serves.
# Only used when ASSET_BASE is the pinned default (see ASSET_BASE_PINNED): an
# overridden base emits no integrity attribute for these four at all.
ASSET_INTEGRITY = {
    "styles.css": "sha384-+XT6WkD5GInMiBINdl1yVPIKmOKRA5sum6x0bIKU3MQE2BBrHvpjmG8n/E9yInDA",
    "annotate.css": "sha384-TKCXqfaPSQSqo0StJPcZK30NY56DJnZBcA32KSUtabJL0wf4LuOLqxEVoeahPDVT",
    "annotate.js": "sha384-GY+/vi8sFR6fwYPlYMoELpqWHrvfxZbiNR4L6MdGYlm038D7tiB/869R9m6eG/hl",
    "tinyasr-client.js": "sha384-VM6dOu87nSNQ3Y7PVwfz/Hg5EQN2VVJgnVi0bpShAvm7ImevpX+ADxWNjvz1+e/X",
}

# Mermaid renders ```mermaid fences. It is 2.5 MB, so it is NEVER emitted on a
# page that has no diagram — that is why it lives outside CDN, whose every entry
# is a blocking tag on every page (and why it is not in INTEGRITY: that table is
# keyed by CDN, one entry per blocking tag). pin.py --check verifies this pair
# too.
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"
MERMAID_INTEGRITY = "sha384-rbtjAdnIQE/aQJGEgXrVUlMibdfTSa4PQju4HDhN3sR2PmaKFzhEafuePsl9H/9I"


def _sri(name: str) -> str:
    """sha384 SRI token for an own asset, looked up in the PINNED-TAG table.

    The page links PINNED_ASSET_BASE, so the browser hashes the bytes that tag
    serves — never the checkout. ASSET_INTEGRITY is those digests, so this is a
    lookup and touches no file: a dirty or ahead checkout still emits a hash the
    browser accepts. Returns "" when the name is not in the table, so no
    integrity attribute is emitted.
    """
    return ASSET_INTEGRITY.get(name, "") or ""


def _asset_attrs(name: str) -> str:
    """` integrity="…" crossorigin="anonymous"` for a linked own asset.

    Empty unless ASSET_BASE is the pinned default (see ASSET_BASE_PINNED): an
    overridden base may serve different bytes, and a wrong integrity attribute
    blocks the script and drops the layer. crossorigin is what makes the
    browser check SRI on a cross-origin subresource at all.
    """
    if not ASSET_BASE_PINNED:
        return ""
    sri = _sri(name)
    if not sri:
        return ""
    return f' integrity="{sri}" crossorigin="anonymous"'


def _cdn_script(key: str) -> str:
    """One of the four blocking npm parser tags, always with its SRI."""
    return (
        f'<script src="{CDN[key]}" integrity="{INTEGRITY[key]}" '
        'crossorigin="anonymous"></script>'
    )


def _errno_code(exc: OSError) -> str:
    if exc.errno is not None:
        return errno.errorcode.get(exc.errno, exc.strerror or str(exc))
    return exc.strerror or str(exc)


def _display_path(file_arg: str) -> tuple[str, str]:
    resolved = os.path.abspath(file_arg)
    cwd = os.getcwd()
    rel = os.path.relpath(resolved, cwd)
    if rel == ".":
        rel = ""
    if rel and not rel.startswith(".."):
        return rel, resolved
    return resolved, resolved


def _file_url(path: str) -> str:
    # pathToFileURL(...).href equivalent for a local absolute path.
    from urllib.parse import quote

    p = os.path.abspath(path)
    encoded = quote(p, safe="/:@-._~!$&'()*+,;=")
    if not encoded.startswith("/"):
        encoded = "/" + encoded
    return "file://" + encoded


USAGE = (
    "usage: nb <file.md|file.html> [--no-open] [--no-annotate] [--no-dictate]"
    " [--out <path>]\n"
)

KNOWN_OPTIONS = frozenset(
    ("--help", "--no-open", "--no-annotate", "--no-dictate", "--out")
)


def _no_dictate_js(no_dictate: bool) -> str:
    """A script tag that disarms dictation's autostart, or "" to leave it be.

    `annotate.js` checks `window.NOTABENE_STT_AUTOSTART` when the composer
    opens and presses Dictate itself unless it is exactly `false`. Setting the
    global BEFORE that script runs is the only lever the page has, so the tag
    is emitted immediately ahead of the layer's own scripts.
    """
    if not no_dictate:
        return ""
    return "<script>window.NOTABENE_STT_AUTOSTART = false;</script>\n"


def main(argv: list[str]) -> int:
    args = argv[1:]
    if "-h" in args or "--help" in args:
        sys.stdout.write(USAGE)
        return 0
    # An unrecognised option is an error, not a no-op: a typo (or a flag that
    # used to exist) must not silently render a different page than the one
    # asked for. Exit 2 keeps it distinct from a missing file argument (1).
    for a in args:
        if a.startswith("--") and a not in KNOWN_OPTIONS:
            sys.stderr.write(f"nb: unknown option {a}\n")
            sys.stderr.write(USAGE)
            return 2
    no_open = "--no-open" in args
    no_annotate = "--no-annotate" in args
    no_dictate = "--no-dictate" in args
    out_path = None
    if "--out" in args:
        out_idx = args.index("--out")
        if out_idx + 1 < len(args) and not args[out_idx + 1].startswith("--"):
            out_path = args[out_idx + 1]

    file_arg = None
    for i, a in enumerate(args):
        if not a.startswith("--") and (i == 0 or args[i - 1] != "--out"):
            file_arg = a
            break

    if not file_arg:
        sys.stderr.write(USAGE)
        return 1

    is_html = bool(re.search(r"\.html?$", file_arg, re.IGNORECASE))

    resolved_file = os.path.abspath(file_arg)
    try:
        with open(resolved_file, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        sys.stderr.write(f"nb: cannot read {file_arg}: {_errno_code(exc)}\n")
        return 1

    src = raw.decode("utf-8", "replace")
    md_dir = os.path.dirname(resolved_file)
    # A leading `---` front-matter block is DOCUMENT METADATA, not text: it
    # sets the page title and never reaches the parser. `hash_hex` below stays
    # a hash of `raw`, the whole file with the block, on purpose — notes are
    # keyed to a byte-identical document, and editing the front matter changes
    # the document.
    meta, body = split_front_matter(src)

    display_path, _ = _display_path(file_arg)
    name = os.path.basename(file_arg)
    title = (meta.get("title") or "").strip() or re.sub(r"\.[^.]+$", "", name)
    # A front-matter title is document content, so unlike a filename it can
    # carry a path separator. <title> keeps the document's own string; only the
    # temp-file name is neutralised.
    title_file = re.sub(r"[/\\]", "_", title)

    # Notes are restored only against a byte-identical document, so the source
    # hash is the storage key: edit the doc and the old notes are stale by
    # definition and simply don't come back.
    hash_hex = hashlib.sha256(raw).hexdigest()[:16]

    if is_html:
        html = src
        if not no_annotate:
            # The copy lives in a temp dir, so keep the page's relative assets
            # resolving against its original directory. (The client
            # compensates for the side effect on same-page #links.) The
            # source was read as utf-8, so pages that never declare a charset
            # get one — otherwise the browser falls back to Latin-1 and
            # mangles the injected layer's §/⌘/✓ glyphs.
            head = ""
            if not re.search(r"<base\b", html, re.IGNORECASE):
                head = f'<base href="{_esc(_file_url(md_dir) + "/")}">'
            if not re.search(r"<meta[^>]+charset", html, re.IGNORECASE):
                head = '<meta charset="utf-8">' + head
            if head:
                m = re.search(r"<head\b[^>]*>", html, re.IGNORECASE)
                if m:
                    html = (
                        html[:m.start()]
                        + m.group(0)
                        + head
                        + html[m.end():]
                    )
                else:
                    html = head + html
            # <-escape so a hostile path can't smuggle a </script> in.
            file_js = _js_json(display_path)
            dataset = (
                "<script>Object.assign(document.body.dataset,"
                f"{{mdFile:{file_js},mdHash:\"{hash_hex}\"}});</script>\n"
            )
            inject = (
                f'\n<link rel="stylesheet" href="{ASSET_BASE}annotate.css"{_asset_attrs("annotate.css")}>\n'
                + dataset
                + _no_dictate_js(no_dictate)
                + f'<script src="{ASSET_BASE}tinyasr-client.js"{_asset_attrs("tinyasr-client.js")}></script>\n'
                + f'<script src="{ASSET_BASE}annotate.js"{_asset_attrs("annotate.js")}></script>\n'
            )
            lower = html.lower()
            i = lower.rfind("</body>")
            if i == -1:
                html = html + inject
            else:
                html = html[:i] + inject + html[i:]
    else:
        # Both payloads are JS string/object literals in the page: `<-escaped
        # so a `</script>` (or `<!--`) in the document or a path cannot end
        # the script.
        # Escaped BEFORE the boot payload is built, so what reaches mermaid is
        # the diagram with its label markers defused. `_has_mermaid` and the
        # `data-md-hash` above stay keyed to the unescaped document: the fence
        # is still a fence, and notes are keyed to the file the user has.
        body = _mermaid_fences(body, name)
        md_js = _js_json(body)
        img_js = _js_json(image_map(body, md_dir))
        boot = f"{PAGE_BOOT}\nwindow.__notabenePageBoot({md_js},{img_js});"
        head_css = (
            f'<link rel="stylesheet" href="{ASSET_BASE}styles.css"'
            f'{_asset_attrs("styles.css")}>'
        )
        if not no_annotate:
            head_css += (
                f'\n<link rel="stylesheet" href="{ASSET_BASE}annotate.css"'
                f'{_asset_attrs("annotate.css")}>'
            )
        if no_annotate:
            layer_js = ""
        else:
            layer_js = (
                _no_dictate_js(no_dictate)
                + f'<script src="{ASSET_BASE}tinyasr-client.js"{_asset_attrs("tinyasr-client.js")}></script>\n'
                f'<script src="{ASSET_BASE}annotate.js"{_asset_attrs("annotate.js")}></script>'
            )
        # Emitted ONLY for a document that has a mermaid fence: 2.5 MB on every
        # ordinary page is not a trade this makes. It sits immediately after
        # the boot script, so the `.notabene-mermaid` divs it looks for exist
        # by the time it runs.
        mermaid_html = _mermaid_block(_has_mermaid(body))
        # The metadata block precedes the article as a SIBLING (see
        # _front_matter_block): the annotated node tree must start at the
        # article, so nothing here may land inside it. Empty when the document
        # has no front matter — no stray empty div, no orphan style block.
        front_matter_html = _front_matter_block(meta)
        html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
{head_css}
</head>
<body data-md-file="{_esc(display_path)}" data-md-hash="{hash_hex}">{front_matter_html}
<article class="markdown-body"></article>
{_cdn_script("marked")}
{_cdn_script("hljs")}
{_cdn_script("markedHighlight")}
{_cdn_script("headingId")}
<script>{boot}</script>{mermaid_html}
{layer_js}
</body>
</html>"""

    if is_html and no_annotate and not out_path:
        dest = resolved_file  # nothing to inject — open the original in place
        write = False
    else:
        if out_path:
            dest = out_path
        else:
            dest = os.path.join(
                tempfile.mkdtemp(prefix="nb-"),
                f"{title_file or 'preview'}.html",
            )
        write = True

    if write:
        try:
            with open(dest, "wb") as fh:
                fh.write(html.encode("utf-8"))
        except OSError as exc:
            sys.stderr.write(f"nb: cannot write {dest}: {_errno_code(exc)}\n")
            return 1

    if no_open:
        print(dest)
    else:
        if sys.platform == "darwin":
            opener = "open"
            open_args = [dest]
        elif sys.platform == "win32":
            opener = "cmd"
            open_args = ["/c", "start", "", dest]
        else:
            opener = "xdg-open"
            open_args = [dest]
        try:
            proc = subprocess.Popen([opener] + open_args)
            rc = proc.wait()
        except OSError as exc:
            sys.stderr.write(f"nb: could not open browser: {exc}\n")
            print(dest)
            return 0
        if rc != 0:
            sys.stderr.write(
                f"nb: could not open browser: Command failed: {opener} {dest}\n"
            )
            print(dest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
