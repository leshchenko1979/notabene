#!/usr/bin/env python3
"""pin.py — print, or verify, every hash notabene ships for remote bytes.

Two groups of remote bytes, two hash families:

  npm   the four parser/highlighter scripts in render.py's `CDN` table, paired
        with `INTEGRITY`. Immutable version-pinned npm URLs; the tag carries
        the sha384 SRI token the browser checks.

  mermaid  the lazy diagram renderer (`MERMAID` / `MERMAID_INTEGRITY` in
        render.py). Deliberately NOT in `CDN`/`INTEGRITY`: every entry in that
        table is a blocking `<script>` tag on every page, while this 2.5 MB
        bundle is emitted only for a document that has a ```mermaid fence.

  dict  the files tinyasr-client.js loads from the dictation origin (wasm,
        silero VAD, paragraph hints, tinylid, the speech model), paired with
        `EXPECTED` in the client. The client checks sha256 at runtime, over the
        bytes the loader CONSUMES: the .gz files are inflated by ungz() before
        use, so their digest is of the decompressed bytes, while tinyasr.wasm
        is hashed as served. `size` is the same consumed-byte count.

  own   the tool's own four assets (styles.css, annotate.css, annotate.js,
        tinyasr-client.js), paired with `ASSET_INTEGRITY` in render.py. The
        page links them from the pinned CDN tag, so what it must hash is what
        jsDelivr serves at that tag — never the local checkout, which a
        developer may have edited. `--write-sri` regenerates that table; a
        checkout that differs from the tag is only a warning, because the page
        does not load the checkout (point NOTABENE_ASSET_BASE at your own base
        to see local edits, which drops the SRI for these four).

  pin.py               fetch everything and print all three tables, ready to
                       paste.
  pin.py --check       fetch everything and exit 1 if a hash, a size, or a
                       table entry no longer matches the origin.
  pin.py --write-sri   re-fetch the four own assets from the pinned base and
                       rewrite ASSET_INTEGRITY in render.py in place.

Python 3 stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import base64
import gzip
import hashlib
import importlib.util
import os
import re
import sys
import urllib.error
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
SKILL_DIR = os.path.dirname(SCRIPT_DIR)
ASSET_DIR = os.path.join(SKILL_DIR, "assets")
RENDER_PATH = os.path.join(SCRIPT_DIR, "render.py")
CLIENT_PATH = os.path.join(ASSET_DIR, "tinyasr-client.js")

OWN_ASSETS = ["styles.css", "annotate.css", "annotate.js", "tinyasr-client.js"]
DICT_CDN = "https://dkaraush.github.io/tinyasr"
DICT_FILES = [
    "web/tinyasr.wasm",
    "models/silero_vad.onnx.gz",
    "models/tinypar.tpar.gz",
    "models/tinylid.bin.gz",
    "models/en-ru-uk.tzf.gz",
]
# CFG.model picks the model at run time; the default is the only one pinned.
DEFAULT_MODEL = "models/en-ru-uk.tzf.gz"

_TIMEOUT = 300


def _fetch(url: str) -> bytes:
    last: Exception | None = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "notabene-pin"})
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} for {url}") from None
        except (urllib.error.URLError, OSError) as exc:  # a flaky origin: retry
            last = exc
    raise RuntimeError(f"cannot fetch {url}: {last}")


def sha384_sri(buf: bytes) -> str:
    return "sha384-" + base64.b64encode(hashlib.sha384(buf).digest()).decode("ascii")


def consumed(buf: bytes) -> bytes:
    """The bytes tinyasr-client.js consumes: ungz() inflates on the gzip magic."""
    if buf[:2] == b"\x1f\x8b":
        return gzip.decompress(buf)
    return buf


def _dict_literal(src: str, name: str) -> dict:
    m = re.search(rf"^{name} = (\{{.*?^\}})", src, re.MULTILINE | re.DOTALL)
    if not m:
        raise RuntimeError(f"no {name} table found")
    return ast.literal_eval(m.group(1))


def _read_render_src() -> str:
    with open(RENDER_PATH, encoding="utf-8") as fh:
        return fh.read()


def _str_literal(src: str, name: str) -> str:
    """One `NAME = "..."` string constant from render.py."""
    m = re.search(rf'^{name} = "([^"]+)"', src, re.MULTILINE)
    if not m:
        raise RuntimeError(f"no {name} constant found")
    return m.group(1)


def read_render_tables() -> tuple[
    dict[str, str], dict[str, str], dict[str, str], str, dict[str, tuple[str, str]]
]:
    """(CDN, INTEGRITY, ASSET_INTEGRITY, default asset base, MERMAID) from render.py.

    The last element is `{"mermaid": (url, integrity)}` — the lazy diagram
    renderer. It is deliberately NOT in CDN/INTEGRITY (those are the four
    blocking parser tags emitted on every page, and a 2.5 MB bundle must not
    be one of them), so it has no dict-shaped table to literal-eval and is
    read as the two module-level constants it is.
    """
    src = _read_render_src()
    cdn = _dict_literal(src, "CDN")
    integrity = _dict_literal(src, "INTEGRITY")
    own = _dict_literal(src, "ASSET_INTEGRITY")
    m = re.search(
        r'^PINNED_ASSET_BASE = \(\s*\n\s*"([^"]+)"', src, re.MULTILINE
    )
    if not m:
        raise RuntimeError("no PINNED_ASSET_BASE in render.py")
    mermaid = {
        "mermaid": (
            _str_literal(src, "MERMAID"),
            _str_literal(src, "MERMAID_INTEGRITY"),
        )
    }
    return cdn, integrity, own, m.group(1), mermaid


def read_client_table() -> dict[str, tuple[int, str]]:
    """{path below CDN: (size, sha256)} from tinyasr-client.js EXPECTED."""
    with open(CLIENT_PATH, encoding="utf-8") as fh:
        src = fh.read()
    m = re.search(r"const EXPECTED = \{(.*?)\n\};", src, re.DOTALL)
    if not m:
        raise RuntimeError("no EXPECTED table in tinyasr-client.js")
    out: dict[str, tuple[int, str]] = {}
    for key, body in re.findall(r'"([^"]+)":\s*\{([^}]*)\}', m.group(1)):
        size = re.search(r"size:\s*(\d+)", body)
        sha = re.search(r'sha256:\s*"([0-9a-f]{64})"', body)
        if not (size and sha):
            raise RuntimeError(f"malformed EXPECTED entry for {key}")
        out[key] = (int(size.group(1)), sha.group(1))
    return out


def cmd_print() -> int:
    cdn, _integrity, _own, base, mermaid = read_render_tables()
    print("# npm — the INTEGRITY table in render.py")
    for key, url in cdn.items():
        buf = _fetch(url)
        print(f'    "{key}": "{sha384_sri(buf)}",  # {len(buf)} bytes  {url}')
    print()
    # Mermaid sits outside CDN/INTEGRITY: it is lazy, never a blocking tag.
    print("# mermaid — the MERMAID_INTEGRITY constant in render.py")
    for key, (url, _want) in mermaid.items():
        buf = _fetch(url)
        print(f'    MERMAID = "{url}"')
        print(
            f'    MERMAID_INTEGRITY = "{sha384_sri(buf)}"'
            f"  # {len(buf)} bytes"
        )
    print()
    print("# own assets — the ASSET_INTEGRITY table in render.py")
    try:
        for name in OWN_ASSETS:
            buf = _fetch(base + name)
            print(f'    "{name}": "{sha384_sri(buf)}",')
    except RuntimeError as exc:
        print(f"# cannot fetch the pinned base {base}: {exc}")
    print()
    print("# dictation — the EXPECTED table in tinyasr-client.js")
    print("# (sha256 of the CONSUMED bytes: the .gz files inflated; size = those bytes)")
    for rel in DICT_FILES:
        wire = _fetch(DICT_CDN + "/" + rel)
        buf = consumed(wire)
        sha = hashlib.sha256(buf).hexdigest()
        print(
            f'  "{rel}": {{ size: {len(buf)}, sha256: "{sha}" }},'
            f"  # {len(buf)} bytes consumed ({len(wire)} on the wire)"
        )
    return 0


def cmd_check() -> int:
    cdn, integrity, own, base, mermaid = read_render_tables()
    expected = read_client_table()
    failures = 0
    warnings = 0

    # --- npm: the sha384 in INTEGRITY is what the origin serves -------------
    for key, url in cdn.items():
        want = integrity.get(key)
        if not want:
            print(f"FAIL npm {key}: no INTEGRITY entry in render.py")
            failures += 1
            continue
        got = sha384_sri(_fetch(url))
        if got != want:
            print(f"FAIL npm {key}: render.py has {want}, origin serves {got}")
            failures += 1
        else:
            print(f"ok   npm {key}")

    # --- mermaid: the lazy diagram renderer has its own pair of constants ---
    # Not in CDN/INTEGRITY on purpose (a 2.5 MB bundle is emitted ONLY for a
    # page with a mermaid fence), so it needs its own check: the SRI in
    # MERMAID_INTEGRITY must be what MERMAID's URL serves.
    for key, (url, want) in mermaid.items():
        got = sha384_sri(_fetch(url))
        if got != want:
            print(
                f"FAIL mermaid {key}: render.py has {want}, origin serves {got}"
            )
            failures += 1
        else:
            print(f"ok   mermaid {key}")

    # --- dictation: the sha256 in EXPECTED is what the origin serves --------
    if list(expected) != DICT_FILES:
        print(
            "FAIL dict: EXPECTED covers "
            f"{list(expected)}, this script knows {DICT_FILES}"
        )
        failures += 1
    for rel in DICT_FILES:
        wire = _fetch(DICT_CDN + "/" + rel)
        buf = consumed(wire)
        got = (len(buf), hashlib.sha256(buf).hexdigest())
        want = expected.get(rel)
        if got != want:
            print(
                f"FAIL dict {rel}: client has {want}, origin serves "
                f"size={got[0]} sha256={got[1]}"
            )
            failures += 1
        else:
            print(f"ok   dict {rel} ({got[0]} bytes consumed)")

    # --- own assets: ASSET_INTEGRITY must be what the PINNED BASE serves, since
    # that is the URL the page links and therefore the byte string the browser
    # hashes. The checkout is NOT compared as a failure: a dirty or ahead
    # checkout renders a working page that shows the tagged assets, which is
    # correct — the page never loads the checkout. It warns so a developer sees
    # why their local edit is not in the page.
    if "@main" in base:
        print(f"FAIL asset base: {base} is a branch, not a pinned tag/sha")
        failures += 1
    if sorted(own) != sorted(OWN_ASSETS):
        print(
            f"FAIL sri table in {RENDER_PATH}: ASSET_INTEGRITY covers "
            f"{sorted(own)}, expected {sorted(OWN_ASSETS)}"
        )
        failures += 1
    for name in OWN_ASSETS:
        try:
            served = _fetch(base + name)
        except RuntimeError as exc:
            # A pinned asset that cannot be fetched is a FAILURE, not a warning.
            # The page links this exact URL and SRI hashes exactly these bytes:
            # if it 404s, every rendered page is broken and the table cannot be
            # verified at all. Only the *checkout* comparison below is a warn.
            print(
                f"FAIL asset {name}: {exc} — the pinned base serves nothing; "
                "is the tag cut and pushed?"
            )
            failures += 1
            continue
        got = sha384_sri(served)
        want = own.get(name)
        if got != want:
            print(
                f"FAIL sri {name}: ASSET_INTEGRITY in {RENDER_PATH} has "
                f"{want!r}, {base}{name} serves {got} — run "
                "pin.py --write-sri"
            )
            failures += 1
        else:
            print(f"ok   sri {name} ({got})")
        # A checkout that differs from the tag is expected mid-edit and is not
        # an error: the page links the tag, not this tree.
        path = os.path.join(ASSET_DIR, name)
        with open(path, "rb") as fh:
            local = fh.read()
        if served != local:
            print(
                f"WARN checkout {name}: local differs from {base}{name} "
                f"(local {sha384_sri(local)}) — local edits are not served unless "
                "NOTABENE_ASSET_BASE points at them"
            )
            warnings += 1

    if failures:
        print(f"{failures} check(s) failed — re-run pin.py and update the tables")
        return 1
    if warnings:
        print(f"all pinned assets match the origin ({warnings} warning(s) above)")
        return 0
    print("all hashes match the origin")
    return 0


_ASSET_TABLE_RE = re.compile(
    r"^ASSET_INTEGRITY = \{.*?^\}\n", re.MULTILINE | re.DOTALL
)


def format_asset_table(integrity: dict[str, str]) -> str:
    """The ASSET_INTEGRITY block, formatted exactly as render.py spells it."""
    missing = [name for name in OWN_ASSETS if name not in integrity]
    if missing:
        raise RuntimeError(f"no digest for {missing} — refusing to write a partial table")
    lines = ["ASSET_INTEGRITY = {"]
    for name in OWN_ASSETS:
        lines.append(f'    "{name}": "{integrity[name]}",')
    lines.append("}")
    return "\n".join(lines) + "\n"


def apply_asset_table(src: str, integrity: dict[str, str]) -> str:
    """render.py source with its ASSET_INTEGRITY block replaced."""
    new_src, n = _ASSET_TABLE_RE.subn(
        lambda _m: format_asset_table(integrity), src, count=1
    )
    if n != 1:
        raise RuntimeError(f"no ASSET_INTEGRITY table found in {RENDER_PATH}")
    return new_src


def cmd_write_sri() -> int:
    """Re-fetch the four own assets from the pinned base; rewrite render.py."""
    _cdn, _integrity, _own, base, _mermaid = read_render_tables()
    if "@main" in base:
        print(f"FAIL asset base: {base} is a branch, not a pinned tag/sha")
        return 1
    fetched: dict[str, str] = {}
    for name in OWN_ASSETS:
        try:
            buf = _fetch(base + name)
        except RuntimeError as exc:
            print(f"FAIL asset {name}: {exc}")
            return 1
        fetched[name] = sha384_sri(buf)
        print(f"{name}: {fetched[name]} ({len(buf)} bytes)")
    src = _read_render_src()
    new_src = apply_asset_table(src, fetched)
    if new_src == src:
        print(f"{RENDER_PATH}: ASSET_INTEGRITY already up to date")
        return 0
    with open(RENDER_PATH, "w", encoding="utf-8", newline="") as fh:
        fh.write(new_src)
    print(f"{RENDER_PATH}: ASSET_INTEGRITY rewritten")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Print or verify notabene's pinned remote-asset hashes."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute from the origins and exit 1 on any mismatch",
    )
    parser.add_argument(
        "--write-sri",
        action="store_true",
        help="re-fetch the four own assets and rewrite ASSET_INTEGRITY in render.py",
    )
    args = parser.parse_args(argv[1:])
    if args.write_sri:
        return cmd_write_sri()
    return cmd_check() if args.check else cmd_print()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
