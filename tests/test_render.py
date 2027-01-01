"""Pure-Python tests for notabene's render.py CLI.

No browser, no Playwright, no network: every test exercises stdlib helpers or
calls render.main() against fixtures written into a temp directory.

Run from the repo root:

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import struct
import sys
import tempfile
import unittest
import zlib

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(REPO_ROOT, "skills", "notabene")
RENDER_PATH = os.path.join(SKILL_DIR, "scripts", "render.py")


def _load_render():
    """Import render.py by path (it is a script, not part of a package).

    NOTABENE_ASSET_BASE is cleared while loading so the expected CDN base is
    the documented default even if the caller's environment overrides it.
    """
    saved = os.environ.pop("NOTABENE_ASSET_BASE", None)
    try:
        spec = importlib.util.spec_from_file_location("notabene_render", RENDER_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if saved is not None:
            os.environ["NOTABENE_ASSET_BASE"] = saved


render = _load_render()

# A statement from annotate.js that exists nowhere else (pageBoot.js starts
# with `(function () {` too, so the skeleton line is not a usable marker).
ANNOTATE_MARKER = "const notes = [];"

DEFAULT_ASSET_BASE = (
    "https://cdn.jsdelivr.net/gh/leshchenko1979/notabene@1.0.1/skills/notabene/assets/"
)

SRI_ATTR = ' integrity="sha384-'
ASSET_TEXT_CACHE = {}


def asset_text(name):
    """The literal text of an asset file, read from disk.

    render.py no longer keeps styles.css/annotate.css/annotate.js in memory (they
    are linked, never inlined), so tests that need the bytes read the file.
    """
    if name not in ASSET_TEXT_CACHE:
        with open(os.path.join(SKILL_DIR, "assets", name), encoding="utf-8") as fh:
            ASSET_TEXT_CACHE[name] = fh.read()
    return ASSET_TEXT_CACHE[name]


def _load_render_with_env(asset_base):
    """Import a fresh render.py with NOTABENE_ASSET_BASE set to `asset_base`.

    ASSET_BASE and ASSET_BASE_PINNED are decided at import time, so exercising
    an override means importing the module again under that environment rather
    than mutating the already-loaded one.
    """
    saved = os.environ.pop("NOTABENE_ASSET_BASE", None)
    os.environ["NOTABENE_ASSET_BASE"] = asset_base
    try:
        spec = importlib.util.spec_from_file_location(
            "notabene_render_override", RENDER_PATH
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        os.environ.pop("NOTABENE_ASSET_BASE", None)
        if saved is not None:
            os.environ["NOTABENE_ASSET_BASE"] = saved


def own_sri(name):
    """The sha384 SRI token render.py emits for one of its own four assets.

    That is the digest of the PINNED CDN TAG (render.ASSET_INTEGRITY) — the
    bytes the page's URL actually resolves to — NOT a digest of the checkout:
    a local edit must leave what is emitted unchanged.
    """
    return render.ASSET_INTEGRITY[name]


def local_sri(name):
    """The sha384 of the local file — deliberately NOT what render.py emits."""
    with open(os.path.join(SKILL_DIR, "assets", name), "rb") as fh:
        return "sha384-" + base64.b64encode(hashlib.sha384(fh.read()).digest()).decode(
            "ascii"
        )


def _tag(html, url):
    """The opening tag whose src/href attribute is exactly `url`."""
    m = re.search(r"<[^>]*\b(?:src|href)=\"" + re.escape(url) + r'"[^>]*>', html)
    return m.group(0) if m else None

ASSET_NAMES = (
    "styles.css",
    "annotate.css",
    "annotate.js",
    "pageBoot.js",
    "tinyasr-client.js",
)


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def make_png() -> bytes:
    """A real 1x1 RGBA PNG, assembled byte-wise so no binary fixture is needed."""
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


@contextlib.contextmanager
def captured():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err


def run_main(argv):
    """Call render.main(argv) with stdout/stderr captured."""
    with captured() as (out, err):
        rc = render.main(argv)
    return rc, out.getvalue(), err.getvalue()


class JsJsonTests(unittest.TestCase):
    def test_string_escapes_lt_so_it_cannot_close_a_script_tag(self):
        self.assertEqual(render._js_json("</script>"), '"\\u003c/script>"')
        self.assertNotIn("<", render._js_json("</script>"))

    def test_dict_escapes_lt(self):
        out = render._js_json({"a": "</script>", "b": "<b>"})
        self.assertEqual(out, '{"a":"\\u003c/script>","b":"\\u003cb>"}')
        self.assertNotIn("<", out)

    def test_nested_values_are_escaped_and_round_trip(self):
        value = {"md": "<script>alert(1)</script>", "imgs": {"<x>.png": "data:x"}}
        out = render._js_json(value)
        self.assertNotIn("<", out)
        self.assertEqual(json.loads(out), value)

    def test_string_round_trips_through_json_loads(self):
        value = 'a < b && "</script>" \u00e9'
        out = render._js_json(value)
        self.assertNotIn("<", out)
        self.assertEqual(json.loads(out), value)
        self.assertIn("\u00e9", out)  # ensure_ascii=False keeps unicode readable


class NormHrefTests(unittest.TestCase):
    def test_strips_surrounding_whitespace(self):
        self.assertEqual(render.norm_href("  img.png \n"), "img.png")

    def test_strips_angle_brackets(self):
        self.assertEqual(render.norm_href("<my img.png>"), "my img.png")

    def test_strips_backslash_escapes_of_markdown_punctuation(self):
        self.assertEqual(render.norm_href(r"a\)b\(1\).png"), "a)b(1).png")
        self.assertEqual(render.norm_href(r"<a\_b.png>"), "a_b.png")

    def test_non_punctuation_backslash_is_left_alone(self):
        # \\ before a letter is not a markdown escape.
        self.assertEqual(render.norm_href(r"a\b.png"), "a\\b.png")

    def test_none_and_empty(self):
        self.assertEqual(render.norm_href(None), "")
        self.assertEqual(render.norm_href(""), "")


class MaskCodeTests(unittest.TestCase):
    def test_preserves_length_and_line_structure(self):
        md = "before\n\n```py\n![a](x.png)\nprint(1)\n```\n\nafter `![b](y.png)` end\n"
        masked = render.mask_code(md)
        self.assertEqual(len(masked), len(md))
        self.assertEqual(masked.count("\n"), md.count("\n"))
        for a, b in zip(md.split("\n"), masked.split("\n")):
            self.assertEqual(len(a), len(b))

    def test_blanks_fenced_block_body(self):
        md = "before\n\n```py\n![a](x.png)\nprint(1)\n```\n\nafter\n"
        masked = render.mask_code(md)
        lines = masked.split("\n")
        self.assertEqual(lines[0], "before")
        # fence boundary lines stay intact, body lines become spaces
        self.assertEqual(lines[2], "```py")
        self.assertEqual(lines[3], " " * len("![a](x.png)"))
        self.assertEqual(lines[4], " " * len("print(1)"))
        # the closing fence is blanked too: three backticks read as a code span
        self.assertEqual(lines[5].strip(), "")
        self.assertEqual(lines[7], "after")
        self.assertNotIn("x.png", masked)
        self.assertNotIn("print", masked)

    def test_blanks_tilde_fences_too(self):
        md = "~~~\n![a](x.png)\n~~~\ndone ![b](real.png)\n"
        masked = render.mask_code(md)
        self.assertNotIn("x.png", masked)
        self.assertIn("done ", masked)
        self.assertIn("real.png", masked)

    def test_unclosed_fence_blanks_to_end_of_document(self):
        md = "keep\n\n```\n![a](x.png)\nmore text\n"
        masked = render.mask_code(md)
        self.assertIn("keep", masked)
        self.assertNotIn("x.png", masked)
        self.assertNotIn("more text", masked)

    def test_blanks_inline_code_spans_and_keeps_surrounding_text(self):
        md = "see `![a](x.png)` here\n"
        masked = render.mask_code(md)
        self.assertEqual(len(masked), len(md))
        self.assertTrue(masked.startswith("see "))
        self.assertTrue(masked.endswith(" here\n"))
        self.assertNotIn("x.png", masked)
        self.assertNotIn("`", masked)

    def test_four_space_indent_is_not_a_fence(self):
        md = "    ```\n    ![a](x.png)\n"
        masked = render.mask_code(md)
        self.assertIn("x.png", masked)


class ScanImageHrefsTests(unittest.TestCase):
    def scan(self, md):
        return render.scan_image_hrefs(render.mask_code(md))

    def hrefs(self, md):
        return [href for href, _ in self.scan(md)]

    def test_inline_image(self):
        self.assertEqual(self.hrefs("![alt](img.png)\n"), ["img.png"])

    def test_inline_image_with_title(self):
        self.assertEqual(self.hrefs('![alt](img.png "a title")\n'), ["img.png"])

    def test_inline_image_with_balanced_parens(self):
        self.assertEqual(self.hrefs("![alt](pic(1).png)\n"), ["pic(1).png"])

    def test_inline_image_with_escaped_paren(self):
        self.assertEqual(self.hrefs(r"![alt](a\)b.png)" + "\n"), ["a)b.png"])

    def test_angle_bracket_destination_with_space(self):
        self.assertEqual(self.hrefs("![alt](<my img.png>)\n"), ["my img.png"])

    def test_reference_definition_used_by_full_reference(self):
        md = "[id]: img.png\n\n![alt][id]\n"
        self.assertEqual(self.hrefs(md), ["img.png"])

    def test_reference_definition_angle_brackets(self):
        md = "[pic]: <my pic.png>\n\n![alt][pic]\n"
        self.assertEqual(self.hrefs(md), ["my pic.png"])

    def test_reference_definition_lookup_is_case_and_space_insensitive(self):
        md = "[My  Id]: img.png\n\n![alt][my id]\n"
        self.assertEqual(self.hrefs(md), ["img.png"])

    def test_collapsed_reference(self):
        md = "[logo]: logo.png\n\n![logo][]\n"
        self.assertEqual(self.hrefs(md), ["logo.png"])

    def test_shortcut_reference(self):
        md = "[id]: img.png\n\n![id]\n"
        self.assertEqual(self.hrefs(md), ["img.png"])

    def test_undefined_reference_is_ignored(self):
        self.assertEqual(self.hrefs("![missing]\n"), [])

    def test_skips_fenced_code_block(self):
        md = "![real](real.png)\n\n```md\n![fake](fake.png)\n```\n"
        self.assertEqual(self.hrefs(md), ["real.png"])

    def test_skips_inline_code_span(self):
        md = "text `![fake](fake.png)` and ![real](real.png)\n"
        self.assertEqual(self.hrefs(md), ["real.png"])

    def test_indentation_sets_confident_flag(self):
        found = self.scan("    ![a](ind.png)\n\n\t![b](tab.png)\n\n![c](top.png)\n")
        self.assertEqual(
            found, [("ind.png", False), ("tab.png", False), ("top.png", True)]
        )


class InlineSrcTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.png = make_png()
        self.png_path = os.path.join(self.dir, "shot.png")
        with open(self.png_path, "wb") as fh:
            fh.write(self.png)

    def test_png_is_a_real_png(self):
        self.assertTrue(self.png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", self.png)

    def test_absolute_http_and_https_are_returned_unchanged(self):
        for href in (
            "http://example.com/a.png",
            "https://example.com/a.png",
            "HTTPS://EXAMPLE.COM/A.PNG?x=1",
        ):
            with self.subTest(href=href):
                with captured() as (_, err):
                    self.assertEqual(render.inline_src(href, self.dir), href)
                self.assertEqual(err.getvalue(), "")

    def test_protocol_relative_and_data_hrefs_are_unchanged(self):
        for href in ("//cdn.example.com/a.png", "data:image/png;base64,AAAA"):
            with self.subTest(href=href):
                self.assertEqual(render.inline_src(href, self.dir), href)

    def test_local_png_is_inlined_as_a_data_uri(self):
        expected = "data:image/png;base64," + base64.b64encode(self.png).decode(
            "ascii"
        )
        with captured() as (_, err):
            got = render.inline_src("shot.png", self.dir)
        self.assertEqual(got, expected)
        self.assertEqual(err.getvalue(), "")
        # the payload decodes back to the exact bytes on disk
        self.assertEqual(base64.b64decode(got.split(",", 1)[1]), self.png)

    def test_query_and_fragment_are_stripped_before_opening_the_file(self):
        expected = "data:image/png;base64," + base64.b64encode(self.png).decode(
            "ascii"
        )
        with captured() as (_, err):
            self.assertEqual(render.inline_src("shot.png?v=2", self.dir), expected)
            self.assertEqual(render.inline_src("shot.png#frag", self.dir), expected)
        self.assertEqual(err.getvalue(), "")

    def test_uppercase_extension_is_inlined(self):
        upper = os.path.join(self.dir, "UPPER.PNG")
        with open(upper, "wb") as fh:
            fh.write(self.png)
        with captured():
            got = render.inline_src("UPPER.PNG", self.dir)
        self.assertTrue(got.startswith("data:image/png;base64,"), got)

    def test_missing_file_is_left_unchanged_with_a_stderr_note(self):
        with captured() as (out, err):
            got = render.inline_src("missing.png", self.dir)
        self.assertEqual(got, "missing.png")
        self.assertEqual(out.getvalue(), "")
        self.assertIn("missing.png", err.getvalue())
        self.assertIn("image not found", err.getvalue())

    def test_missing_file_silent_when_warn_is_false(self):
        with captured() as (_, err):
            got = render.inline_src("missing.png", self.dir, warn=False)
        self.assertEqual(got, "missing.png")
        self.assertEqual(err.getvalue(), "")

    def test_unknown_extension_is_left_unchanged_without_a_note(self):
        with captured() as (_, err):
            got = render.inline_src("doc.pdf", self.dir)
        self.assertEqual(got, "doc.pdf")
        self.assertEqual(err.getvalue(), "")


class AssetResolutionTests(unittest.TestCase):
    def test_script_dir_is_the_scripts_subdir_of_the_skill(self):
        self.assertEqual(
            render.SCRIPT_DIR, os.path.realpath(os.path.join(SKILL_DIR, "scripts"))
        )

    def test_asset_dir_is_the_skills_assets_subdir(self):
        self.assertEqual(
            render.ASSET_DIR, os.path.realpath(os.path.join(SKILL_DIR, "assets"))
        )

    def test_asset_path_resolves_into_the_asset_dir(self):
        self.assertEqual(
            render._asset_path("annotate.js"),
            os.path.join(render.ASSET_DIR, "annotate.js"),
        )

    def test_all_five_assets_exist_in_the_asset_dir(self):
        for name in ASSET_NAMES:
            path = os.path.join(render.ASSET_DIR, name)
            with self.subTest(asset=name):
                self.assertTrue(os.path.isfile(path), f"missing asset: {path}")
                self.assertGreater(os.path.getsize(path), 0, f"empty asset: {path}")

    def test_loaded_asset_constants_are_non_empty(self):
        # PAGE_BOOT is the only asset render.py reads into memory; the other
        # four are linked from the CDN and never loaded here.
        self.assertTrue(render.PAGE_BOOT, "PAGE_BOOT is empty")

    def test_inlined_asset_text_constants_are_gone(self):
        # The inlining path is deleted, so no constant may hold an asset's text
        # any more: a leftover one is dead code at best and a second copy of
        # the asset at worst.
        for name in ("CSS", "ANNOTATE_CSS", "ANNOTATE_JS", "DICTATE_SRC"):
            with self.subTest(gone=name):
                self.assertFalse(
                    hasattr(render, name),
                    f"{name} must not survive: it existed only for --inline-js-css",
                )

    def test_annotate_marker_comes_from_annotate_js(self):
        self.assertIn(ANNOTATE_MARKER, asset_text("annotate.js"))
        for name in ("styles.css", "annotate.css", "pageBoot.js"):
            with self.subTest(other=name):
                self.assertNotIn(ANNOTATE_MARKER, asset_text(name))

    def test_default_asset_base(self):
        self.assertEqual(render.ASSET_BASE, DEFAULT_ASSET_BASE)


class MainMarkdownTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.png = make_png()
        with open(os.path.join(self.dir, "shot.png"), "wb") as fh:
            fh.write(self.png)
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")
        self.write_md("# Title\n\n![shot](shot.png)\n")

    def write_md(self, text):
        with open(self.md_path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def render_md(self, *flags):
        argv = [
            "render.py",
            self.md_path,
            "--no-open",
            "--out",
            self.out_path,
            *flags,
        ]
        rc, out, err = run_main(argv)
        self.assertEqual(rc, 0, f"main() failed: {err}")
        self.assertEqual(err, "")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read(), out

    def extract_hash(self, html):
        m = re.search(r'data-md-hash="([0-9a-f]+)"', html)
        self.assertIsNotNone(m, "no data-md-hash in rendered page")
        return m.group(1)

    def test_default_links_annotate_js_and_does_not_embed_it(self):
        html, stdout = self.render_md()
        self.assertIn(
            f'<script src="{DEFAULT_ASSET_BASE}annotate.js" integrity="{own_sri("annotate.js")}" crossorigin="anonymous"></script>',
            html,
        )
        self.assertIn(f"{DEFAULT_ASSET_BASE}styles.css", html)
        self.assertIn(f"{DEFAULT_ASSET_BASE}annotate.css", html)
        self.assertNotIn(ANNOTATE_MARKER, html)
        self.assertNotIn(asset_text("annotate.js"), html)
        self.assertEqual(stdout.strip(), self.out_path)

    def test_default_page_still_inlines_the_local_image(self):
        html, _ = self.render_md()
        data_uri = "data:image/png;base64," + base64.b64encode(self.png).decode(
            "ascii"
        )
        self.assertIn(data_uri, html)
        self.assertIn("# Title", html)

    def test_no_annotate_default_mode(self):
        html, _ = self.render_md("--no-annotate")
        self.assertNotIn("annotate.js", html)
        self.assertNotIn("annotate.css", html)
        self.assertNotIn(ANNOTATE_MARKER, html)
        self.assertNotIn(asset_text("annotate.js"), html)
        self.assertNotIn(asset_text("annotate.css"), html)
        self.assertIn(f"{DEFAULT_ASSET_BASE}styles.css", html)

    def assert_rejected(self, opt):
        """`opt` is an error: non-zero exit, named on stderr, no page written."""
        if os.path.exists(self.out_path):
            os.remove(self.out_path)
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path, opt]
        )
        self.assertNotEqual(rc, 0, f"{opt} must not succeed")
        self.assertIn(opt, err, f"stderr must name {opt}: {err!r}")
        self.assertIn("usage: nb <file.md|file.html>", err)
        self.assertEqual(out, "")
        self.assertFalse(os.path.exists(self.out_path), f"{opt} must write no page")

    def test_removed_inline_flag_is_rejected_not_silently_ignored(self):
        # No compatibility shim: --inline-js-css is gone, and passing it must
        # fail loudly. Silently ignoring it would hand back a CDN page to a
        # caller who asked for a self-contained one.
        self.assert_rejected("--inline-js-css")

    def test_unknown_option_is_rejected(self):
        self.assert_rejected("--bogus")

    def test_known_flags_are_all_accepted(self):
        for flags in (
            (),
            ("--no-open",),
            ("--no-annotate",),
            ("--no-annotate", "--no-open"),
            ("--no-dictate",),
            ("--no-dictate", "--no-open"),
        ):
            with self.subTest(flags=flags):
                html, _ = self.render_md(*flags)
                self.assertIn('<article class="markdown-body">', html)

    def test_data_md_hash_changes_when_the_source_changes(self):
        html_a, _ = self.render_md()
        hash_a = self.extract_hash(html_a)
        with open(self.md_path, "rb") as fh:
            expected_a = hashlib.sha256(fh.read()).hexdigest()[:16]
        self.assertEqual(hash_a, expected_a)

        self.write_md("# Title\n\n![shot](shot.png)\n\nA new paragraph.\n")
        html_b, _ = self.render_md()
        hash_b = self.extract_hash(html_b)
        self.assertNotEqual(hash_a, hash_b)
        with open(self.md_path, "rb") as fh:
            expected_b = hashlib.sha256(fh.read()).hexdigest()[:16]
        self.assertEqual(hash_b, expected_b)

        # same source rendered again reproduces the same hash
        html_c, _ = self.render_md()
        self.assertEqual(self.extract_hash(html_c), hash_b)


# A front-matter block is metadata, never page text. These tests cover the
# splitter directly AND through render.main(), because the two failure modes
# are different: a wrong parse loses a title, while an over-eager split eats
# the top of a document that only looks like front matter.

FM_DOC = (
    "---\n"
    "name: demo\n"
    "description: >\n"
    "  folded text\n"
    "title: Real Title From Front Matter\n"
    "license: MIT\n"
    "---\n"
    "\n"
    "# Heading\n"
)


class SplitFrontMatterTests(unittest.TestCase):
    def test_a_plain_block_is_split_off_and_never_reaches_the_body(self):
        # 1. front matter stripped: no key line leaks into the body, the
        #    heading survives, and neither delimiter is retained.
        meta, body = render.split_front_matter(FM_DOC)
        self.assertEqual(meta["name"], "demo")
        self.assertEqual(meta["license"], "MIT")
        self.assertFalse(body.lstrip().startswith("---"))
        self.assertNotIn("name: demo", body)
        self.assertNotIn("---", body)
        self.assertTrue(body.startswith("# Heading"), f"body: {body!r}")

    def test_folded_block_scalar_joins_its_lines_with_one_space(self):
        # 2. the exact case the parent confirmed: `description: >` plus two
        #    two-space-indented lines is ONE line, joined by a single space.
        meta, _ = render.split_front_matter(
            "---\ndescription: >\n  folded text\n  second line\n---\n\n# H\n"
        )
        self.assertEqual(meta["description"], "folded text second line")

    def test_literal_block_scalar_keeps_its_newlines(self):
        meta, _ = render.split_front_matter(
            "---\nbody: |\n  one\n  two\n---\n\nx\n"
        )
        self.assertEqual(meta["body"], "one\ntwo")

    def test_a_nested_mapping_is_tolerated_and_stored_as_empty(self):
        # 3. `metadata:` with indented children must not raise, must not build
        #    a dict, and must not leave those lines in the body.
        meta, body = render.split_front_matter(
            "---\ntitle: T\nmetadata:\n  author: x\n  year: 2026\n---\n\n# H\n"
        )
        self.assertEqual(meta["metadata"], "")
        self.assertEqual(meta["title"], "T")
        self.assertNotIn("author", body)
        self.assertNotIn("author", "".join(meta.values()))
        self.assertEqual(body.lstrip(), "# H\n")

    def test_a_document_with_no_front_matter_is_returned_identical(self):
        # 4. byte-identical, so a caller can pass a plain document straight on.
        src = "# Heading\n\nJust text.\n"
        self.assertEqual(render.split_front_matter(src), ({}, src))
        # a body that mentions --- on a later line is not front matter either
        later = "# Heading\n\n---\n\nname: not front matter\n---\n"
        self.assertEqual(render.split_front_matter(later), ({}, later))

    def test_a_document_that_starts_with_a_dash_line_but_never_closes_is_kept(self):
        # 5. the dangerous case: `---` is how markdown spells a horizontal
        #    rule and a setext heading underline. With no closing delimiter
        #    the whole document — including the `---` — must come back.
        for src in (
            "---\n\nA horizontal rule and a paragraph.\n",
            "---\nname: no closing delimiter\n# Heading\n",
            "---\n",
        ):
            with self.subTest(src=src):
                self.assertEqual(render.split_front_matter(src), ({}, src))

    def test_crlf_front_matter_parses(self):
        # 6. a Windows checkout must parse and still strip cleanly.
        meta, body = render.split_front_matter(
            "---\r\ntitle: CRLF Title\r\nname: demo\r\n---\r\n\r\n# Heading\r\n"
        )
        self.assertEqual(meta["title"], "CRLF Title")
        self.assertEqual(meta["name"], "demo")
        self.assertNotIn("---", body)
        self.assertNotIn("title:", body)

    def test_quoted_values_lose_their_quotes(self):
        meta, _ = render.split_front_matter(
            "---\nsingle: 'quoted'\ndouble: \"also quoted\"\n---\n\nx\n"
        )
        self.assertEqual(meta["single"], "quoted")
        self.assertEqual(meta["double"], "also quoted")

    def test_keys_are_lowercased_and_comments_and_blank_lines_skipped(self):
        meta, _ = render.split_front_matter(
            "---\n# a comment\n\nTITLE: Mixed Case\n  \n---\n\nx\n"
        )
        self.assertEqual(meta["title"], "Mixed Case")
        self.assertNotIn("# a comment", "".join(meta.keys()))

    def test_a_malformed_line_is_skipped_not_fatal(self):
        meta, body = render.split_front_matter(
            "---\ntitle: T\nthis line has no colon\n: nameless\nname: demo\n---\n\n# H\n"
        )
        self.assertEqual(meta["title"], "T")
        self.assertEqual(meta["name"], "demo")
        self.assertTrue(body.startswith("# H"))

    def test_a_closing_dots_delimiter_also_closes_the_block(self):
        meta, body = render.split_front_matter(
            "---\ntitle: Dots Close\n...\n\n# H\n"
        )
        self.assertEqual(meta["title"], "Dots Close")
        self.assertTrue(body.startswith("# H"))

    def test_at_most_one_leading_blank_line_is_removed_from_the_body(self):
        # one blank line after the delimiter is the convention and is dropped;
        # a second one is document content and must survive.
        _, body = render.split_front_matter("---\nk: v\n---\n\n\n# H\n")
        self.assertEqual(body, "\n# H\n")

    def test_an_indented_dash_line_does_not_close_the_block(self):
        # Only trailing whitespace is tolerated on a delimiter: a `  ---` is
        # body text, so a block with no unindented closer is not front matter
        # at all (and the document comes back whole).
        src = "---\nk: v\n  ---\n# H\n"
        self.assertEqual(render.split_front_matter(src), ({}, src))

    def test_a_leading_bom_is_normalised_so_the_block_still_opens(self):
        # An editor that writes a BOM must not make the block invisible; the
        # BOM is dropped from the returned body.
        meta, body = render.split_front_matter("\ufeff---\ntitle: BOM Doc\n---\n\n# H\n")
        self.assertEqual(meta["title"], "BOM Doc")
        self.assertTrue(body.startswith("# H"), f"body: {body!r}")

    def test_trailing_whitespace_on_the_delimiters_is_tolerated(self):
        meta, _ = render.split_front_matter("---  \ntitle: Padded\n---\t\n\n# H\n")
        self.assertEqual(meta["title"], "Padded")


class FrontMatterRenderTests(unittest.TestCase):
    """The split end-to-end: what the page gets, and what it keeps hashing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")

    def write_md(self, text):
        with open(self.md_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def render_md(self):
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path]
        )
        self.assertEqual(rc, 0, f"main() failed: {err}")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def boot_payload(self, html):
        """The markdown string handed to __notabenePageBoot, JSON-decoded."""
        m = re.search(r"__notabenePageBoot\((\".*?\"),\{", html)
        self.assertIsNotNone(m, "no boot call in the page")
        return json.loads(m.group(1))

    def test_the_boot_payload_has_the_body_and_no_front_matter_keys(self):
        self.write_md(FM_DOC)
        html = self.render_md()
        payload = self.boot_payload(html)
        self.assertNotIn("name: demo", payload)
        self.assertNotIn("folded text", payload)
        self.assertNotIn("---", payload)
        self.assertIn("# Heading", payload)

    def test_title_from_front_matter_lands_in_the_title_tag(self):
        # 7. a front-matter `title:` wins over the filename-derived one.
        self.write_md(FM_DOC)
        html = self.render_md()
        self.assertIn("<title>Real Title From Front Matter</title>", html)

    def test_without_a_title_key_the_filename_fallback_is_unchanged(self):
        self.write_md("---\nname: no title here\n---\n\n# Heading\n")
        html = self.render_md()
        self.assertIn("<title>note</title>", html, "filename minus extension")

    def test_an_empty_title_key_falls_back_to_the_filename(self):
        self.write_md("---\ntitle:\n---\n\n# Heading\n")
        html = self.render_md()
        self.assertIn("<title>note</title>", html)

    def test_a_plain_document_is_untouched_by_front_matter_handling(self):
        self.write_md("# Title\n\nJust a paragraph.\n")
        html = self.render_md()
        payload = self.boot_payload(html)
        self.assertEqual(payload, "# Title\n\nJust a paragraph.\n")
        self.assertIn("<title>note</title>", html)

    def test_hash_hex_still_hashes_the_whole_file_including_front_matter(self):
        # 10. notes are keyed to a byte-identical document. Two files that
        #     differ ONLY in their front matter must hash differently — and
        #     the recorded hash must be the sha256 of the raw bytes, not of
        #     the stripped body.
        self.write_md("---\ntitle: A\n---\n\n# Heading\n")
        html_a = self.render_md()
        hash_a = self._hash(html_a)
        with open(self.md_path, "rb") as fh:
            self.assertEqual(hash_a, hashlib.sha256(fh.read()).hexdigest()[:16])

        self.write_md("---\ntitle: B\n---\n\n# Heading\n")
        html_b = self.render_md()
        hash_b = self._hash(html_b)
        self.assertNotEqual(hash_a, hash_b)
        with open(self.md_path, "rb") as fh:
            self.assertEqual(hash_b, hashlib.sha256(fh.read()).hexdigest()[:16])

    def _hash(self, html):
        m = re.search(r'data-md-hash="([0-9a-f]+)"', html)
        self.assertIsNotNone(m, "no data-md-hash in the page")
        return m.group(1)

    def test_a_dangerous_unclosed_dash_block_still_renders_its_text(self):
        # The unclosed `---` is a horizontal rule: the paragraph after it must
        # reach the parser, not be swallowed as front matter.
        self.write_md("---\n\nA paragraph that must survive.\n")
        html = self.render_md()
        self.assertIn("A paragraph that must survive.", self.boot_payload(html))


class FrontMatterVisibleTests(unittest.TestCase):
    """The metadata is part of the document, so the page must SHOW it.

    The previous shape of this bug was the opposite one: the `---` block
    reached marked and rendered as setext text. These tests pin the middle
    path — parsed, stripped from the markdown payload, and rendered as a
    compact table that is a SIBLING before the article.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")

    def write_md(self, text):
        with open(self.md_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def render_md(self):
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path]
        )
        self.assertEqual(rc, 0, f"main() failed: {err}")
        self.assertEqual(err, "", "a metadata block is not a diagnostic")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def block(self, html):
        """The emitted metadata div, or None."""
        m = re.search(
            r'<div class="notabene-frontmatter">.*?</div>', html, re.DOTALL
        )
        return m.group(0) if m else None

    def test_the_block_is_emitted_escaped_and_in_file_order(self):
        # 12. values are HTML-escaped exactly once (a `&` in the file becomes
        #     `&amp;`, never `&amp;amp;`) and the rows follow the order the
        #     keys appear in the file, not an alphabetical or dict-sorted one.
        self.write_md(
            "---\n"
            "zeta: last alphabetically\n"
            "name: A & B <x> \"q\"\n"
            "license: MIT\n"
            "---\n"
            "\n# Heading\n"
        )
        html = self.render_md()
        block = self.block(html)
        self.assertIsNotNone(block, "no .notabene-frontmatter div in the page")
        self.assertIn(
            '<th scope="row">name</th><td>A &amp; B &lt;x&gt; &quot;q&quot;</td>',
            block,
        )
        self.assertNotIn("&amp;amp;", block, "the value must be escaped once")
        self.assertNotIn("<x>", block)
        self.assertLess(block.index(">zeta<"), block.index(">name<"))
        self.assertLess(block.index(">name<"), block.index(">license<"))

    def test_no_front_matter_emits_no_block_and_no_style(self):
        self.write_md("# Heading\n\nJust text.\n")
        html = self.render_md()
        self.assertNotIn("notabene-frontmatter", html)
        self.assertEqual(
            html.count("<style>"), 0, "no orphan style block without the block"
        )

    def test_a_nested_mapping_renders_an_empty_value(self):
        # 3 again, on the page: the key is real metadata, its expansion is not
        # built by the parser, so the cell must be empty — not `{}` and not a
        # crash.
        self.write_md(
            "---\ntitle: T\nmetadata:\n  author: x\n  year: 2026\n---\n\n# H\n"
        )
        html = self.render_md()
        block = self.block(html)
        self.assertIsNotNone(block)
        self.assertIn('<th scope="row">metadata</th><td></td>', block)
        self.assertNotIn("{}", block)
        self.assertNotIn("author", block)

    def test_the_block_is_a_sibling_immediately_before_the_article(self):
        # annotate.js anchors notes to nodes INSIDE .markdown-body, so the
        # metadata must not become one of them: it is outside the article, and
        # nothing but whitespace sits between the two.
        self.write_md(FM_DOC)
        html = self.render_md()
        article_at = html.index('<article class="markdown-body">')
        block_at = html.index('<div class="notabene-frontmatter">')
        self.assertLess(block_at, article_at, "block must precede the article")
        between = html[html.index("</div>", block_at) + len("</div>"):article_at]
        self.assertEqual(between.strip(), "", f"stray markup between: {between!r}")
        # ...and it is NOT inside the article.
        self.assertLess(article_at, html.index("<script", article_at))

    def test_the_block_css_is_inline_and_themed_by_custom_properties(self):
        # The page links styles.css from a pinned release tag, so a rule added
        # there would not reach a browser. The style must travel IN the page
        # and must not name a colour — every paint goes through a var().
        self.write_md(FM_DOC)
        html = self.render_md()
        block_at = html.index('<div class="notabene-frontmatter">')
        style = html[html.rindex("<style>", 0, block_at):block_at]
        self.assertIn(".notabene-frontmatter", style)
        for token in ("--block-bg", "--border", "--muted", "--fg", "--code-bg"):
            with self.subTest(token=token):
                self.assertIn(f"var({token})", style)
        self.assertNotIn("#", style, "no hardcoded hex in the themed block")
        self.assertIn("@media print", style)
        self.assertIn("overflow-x:auto", style)
        # and the tag-pinned stylesheet was deliberately left alone
        self.assertNotIn("notabene-frontmatter", asset_text("styles.css"))

    def test_the_title_still_comes_from_the_visible_block_s_own_source(self):
        # The block is display, not the title's input: a document whose title
        # key carries markup still gets that markup escaped in <title> too.
        self.write_md("---\ntitle: A <b> & C\n---\n\n# H\n")
        html = self.render_md()
        self.assertIn("<title>A &lt;b&gt; &amp; C</title>", html)


class SriTests(unittest.TestCase):
    """SRI on the eight remote references of a default markdown page.

    The four npm parser tags are immutable npm paths and always carry SRI; the
    tool's own four assets only carry it when the asset base is the pinned
    default, because an override may serve different bytes and a stale hash
    would BLOCK the script and drop the layer.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        with open(self.md_path, "w", encoding="utf-8") as fh:
            fh.write("# Title\n\nSome paragraph.\n")
        self.out_path = os.path.join(self.dir, "out.html")

    def render(self, module, *flags):
        argv = ["render.py", self.md_path, "--no-open", "--out", self.out_path, *flags]
        with captured() as (out, err):
            rc = module.main(argv)
        self.assertEqual(rc, 0, f"main() failed: {err.getvalue()}")
        self.assertEqual(err.getvalue(), "")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def test_default_page_has_sri_on_all_eight_remote_references(self):
        html = self.render(render)
        self.assertEqual(html.count('integrity="sha384-'), 8, "4 npm + 4 own")
        self.assertEqual(html.count('crossorigin="anonymous"'), 8)
        own = ("styles.css", "annotate.css", "annotate.js", "tinyasr-client.js")
        for name in own:
            with self.subTest(asset=name):
                tag = _tag(html, f"{DEFAULT_ASSET_BASE}{name}")
                self.assertIsNotNone(tag, f"no tag for {name}")
                self.assertIn(f'integrity="{own_sri(name)}"', tag)
                self.assertIn('crossorigin="anonymous"', tag)
        for key, url in render.CDN.items():
            with self.subTest(script=key):
                tag = _tag(html, url)
                self.assertIsNotNone(tag, f"no tag for {key}")
                self.assertIn(f'integrity="{render.INTEGRITY[key]}"', tag)
                self.assertIn('crossorigin="anonymous"', tag)
                self.assertRegex(render.INTEGRITY[key], r"^sha384-[A-Za-z0-9+/=]{64}$")

    def test_own_assets_are_hashed_from_the_pinned_tag_table_not_local_bytes(self):
        """The table, not the checkout, is what the emitted integrity is.

        The page links the pinned tag; jsDelivr is what serves the browser. So
        ASSET_INTEGRITY must hold the four digests of that tag, and the local
        file's digest must not be what any integrity attribute carries.
        """
        own = ("styles.css", "annotate.css", "annotate.js", "tinyasr-client.js")
        self.assertEqual(sorted(render.ASSET_INTEGRITY), sorted(own))
        for name in own:
            with self.subTest(asset=name):
                sri = render.ASSET_INTEGRITY[name]
                self.assertRegex(sri, r"^sha384-[A-Za-z0-9+/]{64}$")
                self.assertEqual(
                    render._sri(name),
                    sri,
                    "_sri() must be a pure lookup of the pinned-tag table",
                )
                self.assertIn(
                    f'integrity="{sri}"',
                    _tag(self.render(render), f"{DEFAULT_ASSET_BASE}{name}"),
                )

    def test_dirty_checkout_still_emits_the_tagged_digest(self):
        """A modified local asset must NOT change the emitted integrity.

        This is the regression the table exists for: hashing the checkout made
        every local edit (a comment line is enough) emit a digest the CDN never
        serves, so SRI blocked all four assets and the page rendered nothing.
        The checkout is simulated in a temp ASSET_DIR — the repo file is never
        touched.
        """
        own = ("styles.css", "annotate.css", "annotate.js", "tinyasr-client.js")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in own:
            with open(os.path.join(SKILL_DIR, "assets", name), "rb") as fh:
                buf = fh.read()
            if name == "annotate.js":
                buf += b"\n// a local edit the CDN will never serve\n"
            with open(os.path.join(tmp.name, name), "wb") as fh:
                fh.write(buf)
        with open(os.path.join(tmp.name, "annotate.js"), "rb") as fh:
            dirty = "sha384-" + base64.b64encode(
                hashlib.sha384(fh.read()).digest()
            ).decode("ascii")
        self.assertNotEqual(
            dirty,
            render.ASSET_INTEGRITY["annotate.js"],
            "fixture is useless unless the dirty file hashes differently",
        )

        saved_dir = render.ASSET_DIR
        render.ASSET_DIR = tmp.name
        try:
            html = self.render(render)
        finally:
            render.ASSET_DIR = saved_dir

        tag = _tag(html, f"{DEFAULT_ASSET_BASE}annotate.js")
        self.assertIsNotNone(tag)
        self.assertIn(f'integrity="{render.ASSET_INTEGRITY["annotate.js"]}"', tag)
        self.assertNotIn(f'integrity="{dirty}"', tag)
        self.assertEqual(html.count('integrity="sha384-'), 8, "4 npm + 4 own")

    def test_asset_base_override_drops_sri_for_the_four_assets_only(self):
        custom = "https://example.invalid/fork/assets/"
        mod = _load_render_with_env(custom)
        html = self.render(mod)
        own = ("styles.css", "annotate.css", "annotate.js", "tinyasr-client.js")
        for name in own:
            with self.subTest(asset=name):
                tag = _tag(html, f"{custom}{name}")
                self.assertIsNotNone(tag, f"no tag for {name} at the override base")
                self.assertNotIn("integrity=", tag)
                self.assertNotIn("crossorigin=", tag)
        for key, url in mod.CDN.items():
            with self.subTest(script=key):
                tag = _tag(html, url)
                self.assertIn(f'integrity="{mod.INTEGRITY[key]}"', tag)
                self.assertIn('crossorigin="anonymous"', tag)
        self.assertEqual(html.count('integrity="sha384-'), 4, "npm scripts only")
        self.assertEqual(html.count('crossorigin="anonymous"'), 4)


# Mermaid is a LAZY renderer: 2.5 MB that must never be fetched for a page
# with no diagram, which is why it lives outside CDN/INTEGRITY (every entry
# there is a blocking tag on EVERY page and SriTests counts exactly 8
# integrity attributes on a default page). These tests pin both halves: a
# diagram page gets the loader with its SRI, and an ordinary page does NOT.

MERMAID_FENCE = (
    "# Diagram\n\n"
    "```mermaid\n"
    "flowchart TD\n"
    "  A --> B\n"
    "```\n"
)


class HasMermaidTests(unittest.TestCase):
    def test_backtick_mermaid_fence_is_detected(self):
        self.assertTrue(render._has_mermaid(MERMAID_FENCE))

    def test_tilde_mermaid_fence_is_detected(self):
        self.assertTrue(render._has_mermaid("~~~mermaid\nflowchart TD\n~~~\n"))

    def test_longer_fence_runs_and_indent_are_accepted(self):
        self.assertTrue(render._has_mermaid("````mermaid\nx\n````\n"))
        self.assertTrue(render._has_mermaid("   ```mermaid\nx\n   ```\n"))

    def test_the_word_is_case_insensitive(self):
        self.assertTrue(render._has_mermaid("```MERMAID\nx\n```\n"))
        self.assertTrue(render._has_mermaid("```Mermaid\nx\n```\n"))

    def test_a_python_fence_is_not_mermaid(self):
        self.assertFalse(render._has_mermaid("```python\nprint(1)\n```\n"))

    def test_a_plain_document_is_not_mermaid(self):
        self.assertFalse(render._has_mermaid("# Heading\n\nJust text.\n"))
        self.assertFalse(render._has_mermaid(""))

    def test_mermaid_inside_another_fence_does_not_count(self):
        # A ```python block that happens to contain the word mermaid is code,
        # not a diagram — the loader must not be fetched for it.
        doc = "```python\ns = '```mermaid'\n```\n"
        self.assertFalse(render._has_mermaid(doc))
        # A longer outer fence keeps an inner ```mermaid line inside it, so
        # there is no diagram at top level.
        doc2 = "````markdown\n```mermaid\nflowchart TD\n````\n"
        self.assertFalse(render._has_mermaid(doc2))
        # The same shape with tildes.
        doc3 = "~~~~markdown\n~~~mermaid\nflowchart TD\n~~~~\n"
        self.assertFalse(render._has_mermaid(doc3))

    def test_a_mermaid_fence_after_an_ordinary_one_is_detected(self):
        doc = "```python\nprint(1)\n```\n\n```mermaid\nflowchart TD\n```\n"
        self.assertTrue(render._has_mermaid(doc))


class MermaidLabelEscapeTests(unittest.TestCase):
    """A mermaid label is painted by mermaid's OWN markdown renderer.

    mermaid@11 runs the label text through marked and then whitelists the
    token types it knows (text, strong, em, paragraph, space, html, escape).
    Anything else — list, codespan, link, del, heading, blockquote, hr, table,
    code — is NOT rendered: the label comes out as the literal string
    `Unsupported markdown: <type>`. The escape table below is what was
    verified against the pinned mermaid@11.4.1 bundle; these arms pin it so a
    later edit cannot quietly drop a rule.
    """

    def esc(self, text):
        return render._mermaid_escape_label(text)

    def test_an_ordered_list_marker_is_escaped(self):
        self.assertEqual(self.esc("1. Markdown file"), "1\\. Markdown file")
        self.assertEqual(self.esc("2) second"), "2\\) second")
        self.assertEqual(self.esc("10. a"), "10\\. a")

    def test_a_bullet_marker_is_escaped(self):
        self.assertEqual(self.esc("- bullet"), "\\- bullet")
        self.assertEqual(self.esc("* star"), "\\* star")
        self.assertEqual(self.esc("+ plus"), "\\+ plus")

    def test_a_heading_and_a_blockquote_are_escaped(self):
        self.assertEqual(self.esc("# heading"), "\\# heading")
        self.assertEqual(self.esc("## x"), "\\#\\# x")
        self.assertEqual(self.esc("> quote"), "\\> quote")

    def test_an_hr_and_a_setext_underline_are_escaped(self):
        # `---` alone is an hr; the same line under text is a setext heading.
        # Marked responds only to EVERY marker escaped.
        self.assertEqual(self.esc("---"), "\\-\\-\\-")
        self.assertEqual(self.esc("x\n---\ny"), "x\n\\-\\-\\-\ny")
        self.assertEqual(self.esc("x\n==="), "x\n\\=\\=\\=")

    def test_a_codespan_link_strike_and_image_are_neutralised(self):
        self.assertEqual(self.esc("label with `code`"),
                         "label with \\`code\\`")
        self.assertEqual(self.esc("~~strike~~"), "\\~\\~strike\\~\\~")
        self.assertEqual(self.esc("[link](https://x.y)"),
                         "\\[link\\](https\\://x.y)")
        self.assertEqual(self.esc("![]()"), "!\\[\\]()")

    def test_a_bare_url_and_an_email_are_not_autolinked(self):
        # marked's GFM autolinker promotes `www.x` and `a@b` to a link token,
        # and a link token is one the label whitelist rejects.
        self.assertEqual(self.esc("www.example.com"), "www\\.example.com")
        self.assertEqual(self.esc("a@b.com"), "a\\@b.com")
        self.assertEqual(self.esc("https://example.com/1.2"),
                         "https\\://example.com/1.2")

    def test_markup_the_whitelist_accepts_is_left_alone(self):
        # bold/em/html are on the whitelist, so the author's markup renders.
        for text in ("**bold** and *em*", "line1<br/>line2", "x != y", "= 5"):
            self.assertEqual(self.esc(text), text)

    def test_an_indented_code_block_keeps_its_gap_without_the_code_token(self):
        out = self.esc("    indented")
        self.assertNotIn("    ", out)
        self.assertTrue(out.startswith("&nbsp;&nbsp;&nbsp;&nbsp;"))

    def test_a_table_delimiter_row_stops_the_label_being_a_table(self):
        src = "| a | b |\n| --- | --- |\n| 1 | 2 |"
        out = self.esc(src)
        self.assertIn("\\| --- \\| --- \\|", out)

    def test_a_number_after_text_is_not_a_list_start(self):
        # Only a line START can open a list; `a 1. b` is ordinary text and
        # escaping it would put a visible backslash in the diagram.
        self.assertEqual(self.esc("a 1. b"), "a 1. b")
        self.assertEqual(self.esc("7 days"), "7 days")

    def test_both_markers_on_one_line_are_escaped(self):
        # `1. Read `config.yaml`` is a list AND a codespan: escaping one and
        # returning early leaves the label unrenderable.
        self.assertEqual(self.esc("1. Read `config.yaml`"),
                         "1\\. Read \\`config.yaml\\`")


class MermaidEscapeScanTests(unittest.TestCase):
    """Only label TEXT is rewritten; a diagram's structure never is."""

    def esc(self, src):
        return render._mermaid_escape_labels(src)

    def test_structure_is_copied_through_byte_for_byte(self):
        src = (
            "flowchart TD\n"
            "  A[\"1. Start\"] --> B[\"- end\"]\n"
            "  classdef red fill:#f00\n"
            "  class A red\n"
            "  style B stroke:#0f0\n"
            "  %% a comment mentioning 1. text\n"
            "  click A \"https://example.com\"\n"
        )
        out = self.esc(src)
        for line in ("flowchart TD", "  classdef red fill:#f00", "  class A red",
                     "  style B stroke:#0f0", "  %% a comment mentioning 1. text",
                     "  click A \"https://example.com\""):
            self.assertIn(line, out.split("\n"), f"structural line rewritten: {line}")
        # ...and the label markers themselves were escaped.
        self.assertIn('A["1\\. Start"]', out)
        self.assertIn('B["\\- end"]', out)

    def test_an_edge_label_and_a_subgraph_label_are_escaped(self):
        src = ('flowchart TD\n  subgraph G["~~g~~"]\n'
               '    A["# h"] -->|"2. edge"| B\n  end\n')
        out = self.esc(src)
        self.assertIn('subgraph G["\\~\\~g\\~\\~"]', out)
        self.assertIn('A["\\# h"]', out)
        self.assertIn('|"2\\. edge"|', out)

    def test_a_plain_diagram_is_unchanged(self):
        src = "flowchart TD\n  A --> B\n  B --> C\n"
        self.assertEqual(self.esc(src), src)

    def test_unquoted_shape_labels_are_escaped_too(self):
        src = "flowchart LR\n  A[1. one] --> B(who?)\n"
        out = self.esc(src)
        self.assertIn("A[1\\. one]", out)

    def test_an_authors_own_backslash_is_not_escaped_twice(self):
        src = 'flowchart TD\n  A["1\\. already escaped"] --> B\n'
        self.assertEqual(self.esc(src), src)

    def test_a_fence_body_is_rewritten_and_the_fence_is_not(self):
        md = ("before\n\n```mermaid\nflowchart TD\n"
              "  A[\"1. step\"] --> B\n```\n\nafter\n")
        out = render._mermaid_fences(md, "note.md")
        self.assertIn("```mermaid\n", out)
        self.assertIn("\n```\n", out)
        self.assertIn('A["1\\. step"]', out)
        # the prose either side is untouched, and the fence still counts
        self.assertTrue(out.startswith("before\n\n"))
        self.assertTrue(out.endswith("after\n"))
        self.assertTrue(render._has_mermaid(out))

    def test_other_fences_are_left_alone(self):
        md = "```python\nx = '1. not a label'\n```\n"
        self.assertEqual(render._mermaid_fences(md, "note.md"), md)

    def test_a_second_diagram_is_escaped_too(self):
        md = ("```mermaid\nflowchart TD\n  A[\"1. one\"] --> B\n```\n\n"
              "```mermaid\nflowchart TD\n  C[\"- two\"] --> D\n```\n")
        out = render._mermaid_fences(md, "note.md")
        self.assertIn('A["1\\. one"]', out)
        self.assertIn('C["\\- two"]', out)

    def test_a_hazard_that_is_left_as_written_names_the_diagram(self):
        # A raw <script> in a label is not something a backslash should
        # touch, so it is reported instead — with the file and the ordinal.
        md = ("```mermaid\nflowchart TD\n  A[\"<script>x</script>\"] --> B\n```\n"
              "\n```mermaid\nflowchart TD\n  C[\"<script>y</script>\"] --> D\n```\n")
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            out = render._mermaid_fences(md, "note.md")
        err = buf.getvalue()
        self.assertIn("nb: note.md diagram 1:", err)
        self.assertIn("nb: note.md diagram 2:", err)
        # and the render still produced a page-ready document
        self.assertIn("```mermaid", out)


class MermaidEscapeEmitTests(unittest.TestCase):
    """The escaped diagram is what the emitted page actually carries."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")

    def emit(self, text):
        with open(self.md_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path]
        )
        self.assertEqual(rc, 0, f"main() failed: {err}")
        with open(self.out_path, encoding="utf-8") as fh:
            html = fh.read()
        return html, err

    def test_a_numbered_label_reaches_the_page_escaped(self):
        html, err = self.emit(
            "```mermaid\nflowchart TD\n  A[\"1. Markdown file\"] --> B\n```\n"
        )
        self.assertEqual(err, "")
        # In the JS payload the backslash is JSON-escaped once more, so the
        # page carries a double backslash in the literal and mermaid receives
        # a single one.
        self.assertIn("1\\\\. Markdown file", html)
        self.assertIn("notabene-mermaid", html)

    def test_a_bulleted_label_reaches_the_page_escaped(self):
        html, err = self.emit(
            "```mermaid\nflowchart TD\n  A[\"- bullet\"] --> B\n```\n"
        )
        self.assertEqual(err, "")
        self.assertIn("\\\\- bullet", html)

    def test_the_page_hash_still_covers_the_unmodified_file(self):
        text = "```mermaid\nflowchart TD\n  A[\"1. Markdown file\"] --> B\n```\n"
        html, _ = self.emit(text)
        want = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        self.assertIn(f'data-md-hash="{want}"', html)


class MermaidEmitTests(unittest.TestCase):
    """The page: loader + style ONLY for a diagram document."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")

    def write_md(self, text):
        with open(self.md_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def render_md(self):
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path]
        )
        self.assertEqual(rc, 0, f"main() failed: {err}")
        self.assertEqual(err, "")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def test_a_mermaid_document_gets_the_loader_with_its_sri(self):
        self.write_md(MERMAID_FENCE)
        html = self.render_md()
        self.assertIn("notabene-mermaid", html)
        self.assertIn(render.MERMAID, html)
        self.assertIn(f'integrity="sha384-', html)
        # the SRI token of the lazy renderer, wherever it is spelled
        self.assertIn(render.MERMAID_INTEGRITY, html)

    def test_the_mermaid_loader_is_emitted_after_the_boot_script(self):
        # The divs the boot creates must exist before the loader looks for
        # them; a loader that ran first would find an empty article.
        self.write_md(MERMAID_FENCE)
        html = self.render_md()
        boot_at = html.index("window.__notabenePageBoot(")
        armed_at = html.index("__notabeneMermaidArmed")
        self.assertGreater(armed_at, boot_at, "loader must follow the boot call")

    def test_a_page_with_no_diagram_has_no_mermaid_and_still_eight_sri(self):
        # 8. the contract SriTests guards: mermaid must NOT add a 9th integrity
        #    attribute to an ordinary page.
        self.write_md("# Title\n\nSome paragraph.\n")
        html = self.render_md()
        # pageBoot.js is INLINED and so mentions the word mermaid on every
        # page; what must be absent is the LOADER: its URL, its SRI, its
        # arm flag and its style block.
        self.assertNotIn(render.MERMAID, html)
        self.assertNotIn(render.MERMAID_INTEGRITY, html)
        self.assertNotIn("__notabeneMermaidArmed", html)
        self.assertNotIn(".notabene-mermaid", html)
        self.assertEqual(html.count('integrity="sha384-'), 8, "4 npm + 4 own")

    def test_the_loader_degrades_gracefully(self):
        # A CDN failure must leave the raw fence text readable and the page
        # usable: the loader is wrapped and checks the DOM before fetching.
        self.write_md(MERMAID_FENCE)
        html = self.render_md()
        self.assertIn("s.onerror", html)
        self.assertIn("data-processed", html)
        # the block-scalar style rule is what keeps the raw text readable
        self.assertIn(".notabene-mermaid", html)

    def test_the_loader_rejects_a_second_arm(self):
        self.write_md(MERMAID_FENCE)
        html = self.render_md()
        self.assertIn("window.__notabeneMermaidArmed", html)


class MermaidThemeTests(unittest.TestCase):
    """The diagram must be painted in the PAGE's palette, not mermaid's light default.

    The page theme lives in `:root` custom properties (with a dark set under
    `prefers-color-scheme`), so the loader reads them back out of the live page
    instead of baking a lookalike palette into the emitted JS.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        self.out_path = os.path.join(self.dir, "out.html")

    def render_md(self, text):
        with open(self.md_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        rc, out, err = run_main(
            ["render.py", self.md_path, "--no-open", "--out", self.out_path]
        )
        self.assertEqual(rc, 0, f"main() failed: {err}")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def loader(self, html):
        """The emitted lazy-loader script, or "" when the page has none."""
        m = re.search(r"<script>(\(function\(\)\{try\{if\(window\.__notabeneMermaidArmed.*?)</script>", html, re.DOTALL)
        return m.group(1) if m else ""

    def test_the_loader_detects_the_scheme_and_maps_the_page_tokens(self):
        # 13. theme detection via prefers-color-scheme, and the variables read
        #     back from the live page — not hardcoded hex.
        js = self.loader(self.render_md(MERMAID_FENCE))
        self.assertIn("prefers-color-scheme: dark", js)
        self.assertIn("window.matchMedia", js)
        self.assertIn("getComputedStyle(document.documentElement)", js)
        self.assertIn("getPropertyValue", js)
        self.assertIn("themeVariables", js)
        # at least three of the mapped names, and the page tokens behind them
        for name in (
            "background",
            "primaryColor",
            "primaryTextColor",
            "primaryBorderColor",
            "secondaryColor",
            "tertiaryColor",
            "lineColor",
            "textColor",
            "fontFamily",
        ):
            with self.subTest(variable=name):
                self.assertRegex(js, r"\b" + name + r"\s*:")
        for token in (
            "--bg",
            "--fg",
            "--muted",
            "--block-bg",
            "--border-strong",
        ):
            with self.subTest(token=token):
                self.assertIn(f"'{token}'", js)
        # mermaid's own base theme lines up with the overrides in both schemes
        self.assertRegex(js, r"theme\s*:\s*dark\s*\?\s*'dark'\s*:\s*'default'")
        # initialize still runs once, before the first render() call
        self.assertLess(
            js.index("window.mermaid.initialize"),
            js.index("window.mermaid.render('notabene-mermaid-"),
        )

    def test_a_theme_variable_with_no_stylesheet_falls_back(self):
        # A page whose stylesheet did not load has empty custom properties. The
        # fallback argument is what keeps the diagram legible then — one per
        # token, not a global default.
        js = self.loader(self.render_md(MERMAID_FENCE))
        self.assertIn("return v||f;", js)
        self.assertRegex(js, r"cv\('--bg',dark\?'#[0-9a-f]{6}':'#[0-9a-f]{6}'\)")

    def test_the_v11_object_unwrap_still_precedes_the_typeof_check(self):
        # 14. the previously fixed bug: mermaid v11's render() resolves to an
        #     OBJECT whose .svg is the markup. Reversing these two statements
        #     makes the `typeof svg !== 'string'` guard bail on every diagram.
        js = self.loader(self.render_md(MERMAID_FENCE))
        unwrap = js.index("if(res&&typeof res==='object'){svg=res.svg;}")
        check = js.index("if(typeof svg!=='string'||!svg){return;}")
        self.assertLess(unwrap, check, "unwrap must run before the typeof guard")
        self.assertLess(check, js.index("el.innerHTML=svg"))
        self.assertLess(js.index("el.innerHTML=svg"), js.index("setAttribute('data-processed','1')"))
        self.assertIn("bindFunctions", js)

    def test_the_sri_count_contract_is_unchanged_by_the_theme(self):
        # 15. an ordinary page: 8 integrity attributes. A diagram page has one
        #     MORE because mermaid is fetched lazily; the theme must not add
        #     any tag of its own.
        plain = self.render_md("# Title\n\nSome paragraph.\n")
        self.assertEqual(plain.count('integrity="sha384-'), 8, "4 npm + 4 own")
        diagram = self.render_md(MERMAID_FENCE)
        self.assertEqual(diagram.count('integrity="sha384-'), 9, "8 + mermaid")
        # the lazy tag is built in JS (s.crossOrigin='anonymous'), so only the
        # 8 static tags carry the attribute
        self.assertEqual(diagram.count('crossorigin="anonymous"'), 8)

    def test_the_style_block_still_survives_in_both_schemes(self):
        # The raw-fence fallback must keep working in light AND dark: the
        # border is a translucent grey that reads on either background and the
        # text inherits the page colour rather than naming one.
        html = self.render_md(MERMAID_FENCE)
        self.assertIn("rgba(127,127,127,.28)", html)
        self.assertIn(".notabene-mermaid:not([data-processed])", html)
        style = html[html.index(".notabene-mermaid:not([data-processed])"):]
        style = style[: style.index("</style>")]
        self.assertNotIn("color:", style, "the raw fence text inherits the scheme")


class PageBootMermaidTests(unittest.TestCase):
    def test_page_boot_turns_a_mermaid_fence_into_a_div(self):
        # 11. text-level assertions, because the fence -> div decision lives
        #     in the browser asset and the only JS harness in this repo
        #     (tests/client.test.js) targets annotate.js, not pageBoot.js. The
        #     real behavioural check was run in node against the pinned CDN
        #     marked/markedHighlight: a mermaid fence yields the div and never
        #     reaches hljs.highlight, while a python fence still does.
        src = asset_text("pageBoot.js")
        self.assertIn('class="notabene-mermaid"', src)
        self.assertNotIn("language-mermaid", src.replace("mermaidLang", ""))
        # the guard that keeps a mermaid fence out of the highlighter
        self.assertIn("if (mermaidLang(lang)) return code;", src)
        # and the renderer override that emits the div
        self.assertIn("code: function (o)", src)

    def test_page_boot_still_has_the_image_renderer(self):
        src = asset_text("pageBoot.js")
        self.assertIn("image: function (o)", src)


class NoDictateTests(unittest.TestCase):
    """`--no-dictate` sets window.NOTABENE_STT_AUTOSTART before annotate.js.

    annotate.js (assets/annotate.js:897) presses the mic itself on composer
    open unless that global is exactly `false`. The page's only lever is to
    set it in an earlier script tag, so the test checks position, not just
    presence: a global set after the layer loads changes nothing.
    """

    SET = "window.NOTABENE_STT_AUTOSTART = false;"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.md_path = os.path.join(self.dir, "note.md")
        with open(self.md_path, "w", encoding="utf-8") as fh:
            fh.write("# Title\n\nSome paragraph.\n")
        self.html_path = os.path.join(self.dir, "page.html")
        with open(self.html_path, "w", encoding="utf-8") as fh:
            fh.write(
                "<!doctype html>\n<html>\n<head><title>p</title></head>\n"
                "<body><p>hello</p></body>\n</html>\n"
            )
        self.out_path = os.path.join(self.dir, "out.html")

    def render(self, source, *flags):
        argv = ["render.py", source, "--no-open", "--out", self.out_path, *flags]
        rc, _out, err = run_main(argv)
        self.assertEqual(rc, 0, f"main() failed: {err}")
        self.assertEqual(err, "")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def assert_armed_before_the_layer(self, html):
        self.assertIn(self.SET, html)
        self.assertLess(
            html.index(self.SET),
            html.index(f"{DEFAULT_ASSET_BASE}annotate.js"),
            "the global must be set BEFORE annotate.js runs",
        )

    def test_markdown_mode_sets_the_global(self):
        html = self.render(self.md_path, "--no-dictate")
        self.assert_armed_before_the_layer(html)
        # it must not leak into the default page
        self.assertNotIn(self.SET, self.render(self.md_path))

    def test_html_mode_sets_the_global(self):
        html = self.render(self.html_path, "--no-dictate")
        self.assert_armed_before_the_layer(html)
        self.assertNotIn(self.SET, self.render(self.html_path))

    def test_no_annotate_wins_over_no_dictate(self):
        # no layer, no dictation, no global: the flag must stay a no-op there.
        for source in (self.md_path, self.html_path):
            with self.subTest(source=os.path.basename(source)):
                html = self.render(source, "--no-annotate", "--no-dictate")
                self.assertNotIn(self.SET, html)
                self.assertNotIn("annotate.js", html)

    def test_the_global_is_a_bare_false_literal(self):
        # annotate.js compares `!== false`; anything truthy re-arms the mic.
        html = self.render(self.md_path, "--no-dictate")
        self.assertRegex(
            html, r"NOTABENE_STT_AUTOSTART\s*=\s*false\s*;"
        )
        self.assertNotIn("NOTABENE_STT_AUTOSTART = true", html)


class PinTableTests(unittest.TestCase):
    """pin.py owns ASSET_INTEGRITY: it must be well formed and rewritable."""

    PIN_PATH = os.path.join(SKILL_DIR, "scripts", "pin.py")

    def load_pin(self):
        spec = importlib.util.spec_from_file_location("notabene_pin", self.PIN_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    def test_asset_integrity_table_is_non_empty_well_formed_and_complete(self):
        own = ("styles.css", "annotate.css", "annotate.js", "tinyasr-client.js")
        self.assertEqual(sorted(render.ASSET_INTEGRITY), sorted(own))
        for name, sri in render.ASSET_INTEGRITY.items():
            with self.subTest(asset=name):
                self.assertRegex(sri, r"^sha384-[A-Za-z0-9+/]{64}$")

    def test_write_sri_replaces_the_table_in_place_and_keeps_the_file_valid(self):
        """The writer's textual patch must round-trip: rewrite, re-parse, same.

        Simulates a stale table (all four digests wrong), formats a fresh one,
        and asserts the file still parses and carries exactly the new values.
        """
        pin = self.load_pin()
        with open(RENDER_PATH, encoding="utf-8") as fh:
            src = fh.read()
        fresh = {
            name: "sha384-" + ("A" * 63) + str(i)
            for i, name in enumerate(pin.OWN_ASSETS)
        }
        patched = pin.apply_asset_table(src, fresh)
        self.assertNotEqual(patched, src)
        self.assertEqual(len(re.findall(r"^ASSET_INTEGRITY = \{", patched, re.M)), 1)
        table = pin._dict_literal(patched, "ASSET_INTEGRITY")
        self.assertEqual(table, fresh)
        # the rest of the file is byte-identical
        self.assertEqual(
            patched.replace(pin.format_asset_table(fresh), ""),
            src.replace(pin.format_asset_table(pin._dict_literal(src, "ASSET_INTEGRITY")), ""),
        )
        # and the result still compiles as Python
        compile(patched, RENDER_PATH, "exec")

    def test_write_sri_is_idempotent_when_the_table_is_current(self):
        pin = self.load_pin()
        with open(RENDER_PATH, encoding="utf-8") as fh:
            src = fh.read()
        current = pin._dict_literal(src, "ASSET_INTEGRITY")
        self.assertEqual(pin.apply_asset_table(src, current), src)

    def test_apply_asset_table_refuses_a_file_with_no_table(self):
        pin = self.load_pin()
        with open(RENDER_PATH, encoding="utf-8") as fh:
            src = fh.read()
        stripped = pin._ASSET_TABLE_RE.sub("", src, count=1)
        self.assertNotEqual(stripped, src)
        with self.assertRaises(RuntimeError):
            pin.apply_asset_table(stripped, pin._dict_literal(src, "ASSET_INTEGRITY"))

    def test_format_asset_table_refuses_a_partial_table(self):
        pin = self.load_pin()
        with self.assertRaises(RuntimeError):
            pin.format_asset_table({"styles.css": "sha384-x"})

    def test_read_render_tables_also_returns_the_mermaid_pair(self):
        # The 5-tuple: MERMAID and MERMAID_INTEGRITY are read alongside the
        # three dicts, so `pin.py --check` can verify them against the origin.
        pin = self.load_pin()
        cdn, integrity, own, base, mermaid = pin.read_render_tables()
        self.assertEqual(len(mermaid), 1)
        url, sri = mermaid["mermaid"]
        self.assertEqual(url, render.MERMAID)
        self.assertEqual(sri, render.MERMAID_INTEGRITY)
        self.assertRegex(sri, r"^sha384-[A-Za-z0-9+/]{64}$")
        # and mermaid is NOT one of the four blocking npm parser tags
        self.assertNotIn("mermaid", cdn)
        self.assertNotIn("mermaid", integrity)


class MainHtmlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.html_path = os.path.join(self.dir, "page.html")
        self.out_path = os.path.join(self.dir, "out.html")
        self.source = (
            "<!doctype html>\n<html>\n<head><title>p</title></head>\n"
            "<body><p>hello</p></body>\n</html>\n"
        )
        self.write_html(self.source)

    def write_html(self, text, path=None):
        with open(path or self.html_path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def render_html(self, *flags):
        argv = [
            "render.py",
            self.html_path,
            "--no-open",
            "--out",
            self.out_path,
            *flags,
        ]
        rc, out, err = run_main(argv)
        self.assertEqual(rc, 0, f"main() failed: {err}")
        self.assertEqual(err, "")
        with open(self.out_path, encoding="utf-8") as fh:
            return fh.read()

    def test_default_injects_cdn_layer_before_body_close(self):
        html = self.render_html()
        tag = (
            f'<script src="{DEFAULT_ASSET_BASE}annotate.js" '
            f'integrity="{own_sri("annotate.js")}" crossorigin="anonymous"></script>'
        )
        self.assertIn(tag, html)
        self.assertIn(
            f'<link rel="stylesheet" href="{DEFAULT_ASSET_BASE}annotate.css" '
            f'integrity="{own_sri("annotate.css")}" crossorigin="anonymous">',
            html,
        )
        self.assertNotIn(ANNOTATE_MARKER, html)
        self.assertNotIn(asset_text("annotate.js"), html)
        self.assertLess(html.rfind(tag), html.rfind("</body>"))
        self.assertIn("<p>hello</p>", html)

    def test_adds_charset_meta_and_base_when_missing(self):
        html = self.render_html()
        head = re.search(r"<head>(.*?)</head>", html, re.DOTALL)
        self.assertIsNotNone(head)
        head_inner = head.group(1)
        self.assertIn('<meta charset="utf-8">', head_inner)
        base = re.search(r'<base href="file://([^"]+)/">', head_inner)
        self.assertIsNotNone(base, f"no base href in head: {head_inner!r}")
        self.assertEqual(os.path.basename(base.group(1)), os.path.basename(self.dir))
        # charset meta precedes the base tag
        self.assertLess(
            head_inner.index('<meta charset="utf-8">'), head_inner.index("<base ")
        )

    def test_dataset_hash_matches_source_bytes(self):
        html = self.render_html()
        expected = hashlib.sha256(self.source.encode("utf-8")).hexdigest()[:16]
        self.assertIn(f'mdHash:"{expected}"', html)
        self.assertIn("Object.assign(document.body.dataset", html)

    def test_no_annotate_default_mode_leaves_the_page_untouched(self):
        html = self.render_html("--no-annotate")
        self.assertEqual(html, self.source)
        self.assertNotIn(ANNOTATE_MARKER, html)
        self.assertNotIn("annotate.js", html)

    def test_existing_charset_and_base_are_not_duplicated(self):
        src = (
            '<html><head><meta charset="utf-8">'
            '<base href="https://example.com/docs/"></head>'
            "<body><p>x</p></body></html>\n"
        )
        self.write_html(src)
        html = self.render_html()
        self.assertEqual(len(re.findall(r"<base\b", html)), 1)
        self.assertEqual(len(re.findall(r"<meta[^>]+charset", html)), 1)
        self.assertIn('<base href="https://example.com/docs/">', html)
        self.assertIn(f"{DEFAULT_ASSET_BASE}annotate.js", html)

    def test_page_without_body_close_tag_gets_the_layer_appended(self):
        src = "<html><head><title>bare</title></head><body><p>bare</p>\n"
        self.write_html(src)
        html = self.render_html()
        tag = (
            f'<script src="{DEFAULT_ASSET_BASE}annotate.js" '
            f'integrity="{own_sri("annotate.js")}" crossorigin="anonymous"></script>'
        )
        self.assertIn(tag, html)
        self.assertIn("<p>bare</p>", html)
        self.assertTrue(html.rstrip().endswith("</script>"), html[-120:])
        self.assertGreater(html.index(tag), html.index("<p>bare</p>"))

    def test_help_exits_zero_with_usage_on_stdout(self):
        for flag in ("--help", "-h"):
            rc, stdout, err = run_main(["render.py", flag])
            self.assertEqual(rc, 0, f"{flag} must not look like a failure")
            self.assertIn("usage: nb <file.md|file.html>", stdout)
            for opt in ("--no-open", "--no-annotate", "--no-dictate", "--out"):
                self.assertIn(opt, stdout, f"{opt} must be documented in --help")
            self.assertEqual(err, "")

    def test_no_file_argument_still_exits_one_on_stderr(self):
        rc, stdout, err = run_main(["render.py"])
        self.assertEqual(rc, 1)
        self.assertEqual(stdout, "")
        self.assertIn("usage: nb <file.md|file.html>", err)

    def test_out_followed_by_a_flag_does_not_swallow_the_flag(self):
        md = os.path.join(self.dir, "flag.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("# Title\n")
        cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            rc, stdout, err = run_main(["render.py", md, "--out", "--no-open"])
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "--no-open")))
        self.assertTrue(stdout.strip().endswith(".html"), stdout)

    def test_missing_input_file_returns_error(self):
        argv = [
            "render.py",
            os.path.join(self.dir, "nope.md"),
            "--no-open",
            "--out",
            self.out_path,
        ]
        rc, _, err = run_main(argv)
        self.assertEqual(rc, 1)
        self.assertIn("cannot read", err)


if __name__ == "__main__":
    unittest.main()
