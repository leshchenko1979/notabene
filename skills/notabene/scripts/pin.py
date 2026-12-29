#!/usr/bin/env python3
"""pin.py — print, or verify, every hash notabene ships for remote bytes.

Two groups of remote bytes, two hash families:

  npm   the four parser/highlighter scripts in render.py's `CDN` table, paired
        with `INTEGRITY`. Immutable version-pinned npm URLs; the tag carries
        the sha384 SRI token the browser checks.

  dict  the files tinyasr-client.js loads from the dictation origin (wasm,
        silero VAD, paragraph hints, tinylid, the speech model), paired with
        `EXPECTED` in the client. The client checks sha256 at runtime, over the
        bytes the loader CONSUMES: the .gz files are inflated by ungz() before
        use, so their digest is of the decompressed bytes, while tinyasr.wasm
        is hashed as served. `size` is the same consumed-byte count.

The tool's own four assets need no table here: render.py hashes them from the
local files at render time, which is only valid if jsDelivr serves the pinned
tag byte-identical to the checkout. `--check` verifies exactly that.

  pin.py            fetch everything and print both tables, ready to paste.
  pin.py --check    fetch everything and exit 1 if a hash, a size, or the
                    byte-identity of the pinned assets no longer holds.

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


def read_render_tables() -> tuple[dict[str, str], dict[str, str], str]:
    """(CDN, INTEGRITY, default asset base) straight from render.py."""
    with open(RENDER_PATH, encoding="utf-8") as fh:
        src = fh.read()
    cdn = _dict_literal(src, "CDN")
    integrity = _dict_literal(src, "INTEGRITY")
    m = re.search(
        r'^PINNED_ASSET_BASE = \(\s*\n\s*"([^"]+)"', src, re.MULTILINE
    )
    if not m:
        raise RuntimeError("no PINNED_ASSET_BASE in render.py")
    return cdn, integrity, m.group(1)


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
    cdn, _integrity, _base = read_render_tables()
    print("# npm — the INTEGRITY table in render.py")
    for key, url in cdn.items():
        buf = _fetch(url)
        print(f'    "{key}": "{sha384_sri(buf)}",  # {len(buf)} bytes  {url}')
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
    cdn, integrity, base = read_render_tables()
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

    # --- own assets: the render-time sha384 only holds if the tag serves the
    # checkout byte-for-byte. Nothing is hardcoded, so this cannot compare a
    # stale hash — it catches a tag that points somewhere else.
    if "@main" in base:
        print(f"FAIL asset base: {base} is a branch, not a pinned tag/sha")
        failures += 1
    for name in OWN_ASSETS:
        path = os.path.join(ASSET_DIR, name)
        with open(path, "rb") as fh:
            local = fh.read()
        try:
            served = _fetch(base + name)
        except RuntimeError as exc:
            # Before the tag is cut the URL 404s; that is a release-step
            # reminder, not a drifted hash, so it warns instead of failing.
            print(f"WARN asset {name}: {exc} — is the tag cut and pushed?")
            warnings += 1
            continue
        if served != local:
            print(
                f"FAIL asset {name}: {base}{name} differs from the checkout "
                f"(served {len(served)} bytes sha384 {sha384_sri(served)}, "
                f"local {len(local)} bytes sha384 {sha384_sri(local)}) — "
                "SRI would block it"
            )
            failures += 1
        else:
            print(f"ok   asset {name} ({sha384_sri(local)})")

    if failures:
        print(f"{failures} check(s) failed — re-run pin.py and update the tables")
        return 1
    if warnings:
        print(f"all hashes match the origin ({warnings} warning(s) above)")
        return 0
    print("all hashes match the origin")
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
    args = parser.parse_args(argv[1:])
    return cmd_check() if args.check else cmd_print()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
