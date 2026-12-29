#!/usr/bin/env python3
"""notabene — render a Markdown file to a styled HTML page and open it.

The markdown is parsed in the page, from a CDN, so this CLI has no package
dependencies: Python's standard library reads the file, hashes it and inlines
local images. The browser assets are plain files in ../assets relative to
this script.

Usage: nb <file.md|file.html> [--no-open] [--no-annotate] [--out <path>]
           [--inline-js-css]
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


def _read_asset_or_empty(name: str, label: str) -> str:
    try:
        with open(_asset_path(name), "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        code = errno.errorcode.get(exc.errno, exc.strerror or str(exc))
        sys.stderr.write(f"nb: {label} — cannot read {name} ({code})\n")
        return ""


CSS = _read_asset("styles.css")
ANNOTATE_CSS = _read_asset("annotate.css")
ANNOTATE_JS = _read_asset("annotate.js")
PAGE_BOOT = _read_asset("pageBoot.js")

# Dictation: tinyasr inlined as source text, because the page is a single file
# in a temp dir — a sibling script would not load there. The asset is already a
# classic script ending with window.__notabeneDictate = dictate.
DICTATE_SRC = _read_asset_or_empty(
    "tinyasr-client.js", "dictation unavailable"
)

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
    "https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.1/skills/notabene/assets/"
)
ASSET_BASE = os.environ.get("NOTABENE_ASSET_BASE") or PINNED_ASSET_BASE

# SRI for the tool's OWN four assets is emitted ONLY when ASSET_BASE is the
# pinned default. jsDelivr serves the repo files byte-identical to the checkout,
# so _sri() below can hash the local file at render time and get the digest the
# browser will compute. Under NOTABENE_ASSET_BASE the user is pointing at bytes
# this checkout has never seen (their fork, a local server, a stale cache), so a
# hash computed here would not match and the browser would BLOCK the script —
# losing the annotation layer entirely. That asymmetry is deliberate: the npm
# parser tags (INTEGRITY) always carry SRI because they are immutable
# version-pinned npm paths that no override changes; these four are emitted
# without SRI under an override rather than risk breaking the page.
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


def _sri(name: str) -> str:
    """sha384 SRI token for a local asset, read as bytes (no newline translation).

    Called at render time, not import time: jsDelivr serves the repo bytes
    verbatim, so the digest of the local file is the digest of the fetched one.
    Returns "" if the file is missing, so no integrity attribute is emitted.
    """
    try:
        with open(_asset_path(name), "rb") as fh:
            buf = fh.read()
    except OSError:
        return ""
    digest = hashlib.sha384(buf).digest()
    return "sha384-" + base64.b64encode(digest).decode("ascii")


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


USAGE = "usage: nb <file.md|file.html> [--no-open] [--no-annotate] [--out <path>] [--inline-js-css]\n"


def main(argv: list[str]) -> int:
    args = argv[1:]
    if "-h" in args or "--help" in args:
        sys.stdout.write(USAGE)
        return 0
    no_open = "--no-open" in args
    no_annotate = "--no-annotate" in args
    inline_assets = "--inline-js-css" in args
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

    display_path, _ = _display_path(file_arg)
    name = os.path.basename(file_arg)
    title = re.sub(r"\.[^.]+$", "", name)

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
            if inline_assets:
                inject = (
                    f"\n<style>{ANNOTATE_CSS}</style>\n"
                    + dataset
                    + (f"<script>{DICTATE_SRC}</script>\n" if DICTATE_SRC else "")
                    + f"<script>{ANNOTATE_JS}</script>\n"
                )
            else:
                inject = (
                    f'\n<link rel="stylesheet" href="{ASSET_BASE}annotate.css"{_asset_attrs("annotate.css")}>\n'
                    + dataset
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
        md_js = _js_json(src)
        img_js = _js_json(image_map(src, md_dir))
        boot = f"{PAGE_BOOT}\nwindow.__notabenePageBoot({md_js},{img_js});"
        if inline_assets:
            head_css = f"<style>{CSS}{'' if no_annotate else ANNOTATE_CSS}</style>"
        else:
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
        elif inline_assets:
            layer_js = (
                (f"<script>{DICTATE_SRC}</script>\n" if DICTATE_SRC else "")
                + f"<script>{ANNOTATE_JS}</script>"
            )
        else:
            layer_js = (
                f'<script src="{ASSET_BASE}tinyasr-client.js"{_asset_attrs("tinyasr-client.js")}></script>\n'
                f'<script src="{ASSET_BASE}annotate.js"{_asset_attrs("annotate.js")}></script>'
            )
        html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
{head_css}
</head>
<body data-md-file="{_esc(display_path)}" data-md-hash="{hash_hex}">
<article class="markdown-body"></article>
{_cdn_script("marked")}
{_cdn_script("hljs")}
{_cdn_script("markedHighlight")}
{_cdn_script("headingId")}
<script>{boot}</script>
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
                f"{title or 'preview'}.html",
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
