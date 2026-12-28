#!/usr/bin/env node
// notabene — render a Markdown file to a styled HTML page in the temp dir and
// open it in the default browser.
//
// The markdown is parsed in the page, from a CDN, so this CLI has no package
// dependencies: Node only reads the file, hashes it and inlines local images.
//
// Usage: node render.mjs <file.md> [--no-open] [--no-annotate] [--out <path>]
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, basename, dirname, resolve, relative } from "node:path";
import { pathToFileURL } from "node:url";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { CSS } from "./styles.mjs";
import { ANNOTATE_CSS, ANNOTATE_JS } from "./annotate.mjs";
// Dictation: tinyasr inlined as source text, because the page is a single
// file in a temp dir — a sibling module would not load there.
// Converted from ESM to a classic script by stripping its export keywords.
const DICTATE_SRC = (() => {
  try {
    const src = readFileSync(new URL("./tinyasr-client.mjs", import.meta.url), "utf8");
    return (
      "\n" +
      src
        .replace(/^export\s+(async\s+)?function\s/gm, "$1function ")
        .replace(/^export\s+const\s+dictate\s*=/gm, "const dictate =") +
      "\nwindow.__notabeneDictate = dictate;\n"
    );
  } catch (e) {
    console.error(`md: dictation unavailable — cannot read tinyasr-client.mjs (${e.code || e.message})`);
    return ""; // dictation simply does not appear
  }
})();

const args = process.argv.slice(2);
const noOpen = args.includes("--no-open");
const noAnnotate = args.includes("--no-annotate");
const outIdx = args.indexOf("--out");
const outPath = outIdx !== -1 ? args[outIdx + 1] : null;
const file = args.find((a, i) => !a.startsWith("--") && args[i - 1] !== "--out");

if (!file) {
  console.error("usage: md <file.md|file.html> [--no-open] [--no-annotate] [--out <path>]");
  process.exit(1);
}

const isHtml = /\.html?$/i.test(file);

let src;
try {
  src = readFileSync(resolve(file), "utf8");
} catch (e) {
  console.error(`md: cannot read ${file}: ${e.code || e.message}`);
  process.exit(1);
}

const esc = (s) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

// --- local images -------------------------------------------------------------
// The HTML lands in a temp dir, so relative image paths in the markdown would
// dangle, and the page cannot read files — so each local image is inlined here
// as a data: URI and handed to the page as a lookup map.
const MIME = {
  png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif",
  webp: "image/webp", svg: "image/svg+xml", avif: "image/avif", bmp: "image/bmp",
};
const mdDir = dirname(resolve(file));

function inlineSrc(href, warn = true) {
  if (/^[a-z][a-z0-9+.-]*:|^\/\//i.test(href)) return href; // http:, data:, //cdn
  const clean = href.replace(/[?#].*$/, "");
  const mime = MIME[clean.slice(clean.lastIndexOf(".") + 1).toLowerCase()];
  if (!mime) return href;
  let buf;
  try {
    buf = readFileSync(resolve(mdDir, decodeURIComponent(clean)));
  } catch (e) {
    if (warn) console.error(`md: image not found, leaving path as-is: ${clean}`);
    return href;
  }
  if (buf.length > 20 * 1024 * 1024) {
    if (warn) console.error(`md: image too large to inline (>20MB): ${clean}`);
    return href;
  }
  return `data:${mime};base64,${buf.toString("base64")}`;
}

// The map is keyed by the href exactly as marked reports it to the renderer:
// trimmed, `<...>` stripped, backslash-escaped punctuation unescaped.
const unescapeMd = (s) => s.replace(/\\([!-/:-@[-`{-~])/g, "$1");
const normHref = (raw) => {
  let h = (raw || "").trim();
  if (h.length > 1 && h.startsWith("<") && h.endsWith(">")) h = h.slice(1, -1);
  return unescapeMd(h);
};

// Blank out fenced blocks and code spans — keeping each string's length and its
// newlines, so offsets (and thus line indentation) still line up. A code sample
// can *look* like an image and must not reach the scan.
function maskCode(md) {
  const lines = md.split("\n");
  let fence = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const open = /^ {0,3}(`{3,}|~{3,})/.exec(line);
    if (fence) {
      if (open && open[1][0] === fence[0] && open[1].length >= fence.length) fence = null;
      else { lines[i] = " ".repeat(line.length); continue; }
    } else if (open) { fence = open[1]; continue; }
    lines[i] = line.replace(/`+[^`]*`+/g, (m) => " ".repeat(m.length));
  }
  return lines.join("\n");
}

// Every href the markdown could hand to the image renderer, each with a
// `confident` flag saying whether a miss deserves a stderr note. Inlining is
// permissive (any href that resolves is inlined); warnings are conservative —
// a 4-space-indented line is more likely a list continuation or the tail of an
// indented code block than an image, and the old Node renderer only ever warned
// about images marked actually produced.
function scanImageHrefs(md) {
  const found = [];
  const add = (raw, at) => {
    const href = normHref(raw);
    if (!href) return;
    const lineStart = md.lastIndexOf("\n", at - 1) + 1;
    const indent = /^[ \t]*/.exec(md.slice(lineStart))[0];
    found.push({ href, confident: indent.length < 4 && !indent.includes("\t") });
  };
  const n = md.length;
  // inline: ![alt](dest "title") — dest may be <angled>, may carry balanced
  // parens, and may even start on the next line.
  for (let i = 0; i < n - 1; i++) {
    if (md[i] !== "!" || md[i + 1] !== "[") continue;
    let j = i + 2;
    for (; j < n; j++) {
      if (md[j] === "\\") { j++; continue; }
      if (md[j] === "]") break;
    }
    if (j >= n || md[j] !== "]" || md[j + 1] !== "(") continue;
    let k = j + 2;
    while (k < n && /\s/.test(md[k])) k++;
    if (md[k] === "<") {
      let e = k + 1;
      while (e < n && md[e] !== ">" && md[e] !== "\n") { if (md[e] === "\\") e++; e++; }
      if (md[e] !== ">") continue;
      add(md.slice(k + 1, e), i);
      continue;
    }
    const start = k;
    let depth = 0;
    for (; k < n; k++) {
      const c = md[k];
      // marked's href pattern excludes whitespace outright, so a backslash only
      // escapes punctuation — `a\ b.png` is not a link at all, and skipping the
      // space here would invent a href nothing will ever ask for.
      if (c === "\\" && /[!-/:-@[-`{-~]/.test(md[k + 1] || "")) { k++; continue; }
      if (c === "(") { depth++; continue; }
      if (c === ")") { if (!depth) break; depth--; continue; }
      if (/\s/.test(c)) break;
    }
    if (k > start) add(md.slice(start, k), i);
  }
  // `[id]: href` definitions, then the reference forms that consume them:
  // `![alt][id]`, `![id][]` and the shortcut `![id]`.
  const defs = new Map();
  for (const m of md.matchAll(/^ {0,3}\[([^\]\n]+)\]:[ \t]*(<[^>\n]*>|\S+)/gm)) {
    const key = m[1].trim().toLowerCase().replace(/\s+/g, " ");
    if (!defs.has(key)) defs.set(key, { raw: m[2], at: m.index });
  }
  const hit = (key, at) => {
    const def = defs.get((key || "").trim().toLowerCase().replace(/\s+/g, " "));
    if (def) add(def.raw, at);
  };
  for (const m of md.matchAll(/!\[([^\]\n]*)\]\[([^\]\n]*)\]/g)) hit(m[2] || m[1], m.index);
  for (const m of md.matchAll(/!\[([^\]\n]+)\](?!\[|\()/g)) hit(m[1], m.index);
  return found;
}

function imageMap(md) {
  const seen = new Set();
  const map = {};
  for (const { href, confident } of scanImageHrefs(maskCode(md))) {
    const key = (confident ? "" : "\u0000") + href;
    if (seen.has(key)) continue;
    seen.add(key);
    const inlined = inlineSrc(href, confident);
    if (inlined !== href) map[href] = inlined;
  }
  return map;
}

// --- the page-side parser -----------------------------------------------------
// Stringified into the page and called with the raw markdown and the image map.
// It runs after four blocking CDN <script> tags, so `window.marked` & co. are
// defined unless the fetch failed — in which case it must not throw: the raw
// markdown goes into a <pre> so the page is still readable and annotatable.
// Never write a literal `</script>` in here (see CLAUDE.md).
function pageBoot(md, images) {
  var article = document.querySelector(".markdown-body");
  if (!article) return;
  function esc(s) {
    return String(s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  var marked = window.marked;
  var hljs = window.hljs;
  try {
    if (!marked || !marked.Marked || !hljs || !hljs.highlight || !hljs.getLanguage) throw new Error("parser unavailable");
    var mh = window.markedHighlight && window.markedHighlight.markedHighlight;
    var gh = window.markedGfmHeadingId && window.markedGfmHeadingId.gfmHeadingId;
    if (!mh || !gh) throw new Error("parser plugins unavailable");
    var m = new marked.Marked(
      gh(),
      mh({
        emptyLangClass: "hljs",
        langPrefix: "hljs language-",
        highlight: function (code, lang) {
          var language = hljs.getLanguage(lang) ? lang : "plaintext";
          return hljs.highlight(code, { language: language }).value;
        },
      })
    );
    m.setOptions({ gfm: true, breaks: false });
    m.use({
      renderer: {
        image: function (o) {
          var href = o.href || "";
          var src = Object.prototype.hasOwnProperty.call(images, href) ? images[href] : href;
          return '<img src="' + esc(src) + '" alt="' + esc(o.text || "") + '"' +
            (o.title ? ' title="' + esc(o.title) + '"' : "") + ">";
        },
      },
    });
    article.innerHTML = m.parse(md);
    return;
  } catch (e) {
    // fall through: offline, blocked CDN, or the parser threw
  }
  while (article.firstChild) article.removeChild(article.firstChild);
  var pre = document.createElement("pre");
  pre.className = "notabene-raw";
  pre.textContent = md;
  article.appendChild(pre);
}

// Pinned to the versions the page was written against (see package.json history):
// highlight.js comes from @highlightjs/cdn-assets because `highlight.js/lib/
// common.min.js` on a CDN is a broken build that calls require("./core").
const CDN = {
  marked: "https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js",
  hljs: "https://cdn.jsdelivr.net/npm/@highlightjs/cdn-assets@11.13.0/highlight.min.js",
  markedHighlight: "https://cdn.jsdelivr.net/npm/marked-highlight@2.2.4/lib/index.umd.js",
  headingId: "https://cdn.jsdelivr.net/npm/marked-gfm-heading-id@4.1.5/lib/index.umd.js",
};

const name = basename(file);
const title = name.replace(/\.[^.]+$/, "");

// The copy output opens with this path, so make it one the agent can act on:
// relative to the invocation cwd when the file is under it, absolute otherwise.
const rel = relative(process.cwd(), resolve(file));
const displayPath = rel && !rel.startsWith("..") ? rel : resolve(file);

// Notes are restored only against a byte-identical document, so the source hash
// is the storage key: edit the doc and the old notes are stale by definition and
// simply don't come back.
const hash = createHash("sha256").update(src).digest("hex").slice(0, 16);

let html;
if (isHtml) {
  // Open the page as-is, with the annotation layer injected via plain string
  // surgery — no HTML parser, so nothing else about the document changes.
  html = src;
  if (!noAnnotate) {
    // The copy lives in a temp dir, so keep the page's relative assets
    // resolving against its original directory. (The client compensates for
    // the side effect on same-page #links.) The source was read as utf-8, so
    // pages that never declare a charset get one — otherwise the browser
    // falls back to Latin-1 and mangles the injected layer's §/⌘/✓ glyphs.
    let head = /<base\b/i.test(html) ? "" : `<base href="${esc(pathToFileURL(mdDir).href + "/")}">`;
    if (!/<meta[^>]+charset/i.test(html)) head = `<meta charset="utf-8">` + head;
    if (head) {
      html = /<head\b[^>]*>/i.test(html)
        ? html.replace(/<head\b[^>]*>/i, (m) => m + head)
        : head + html;
    }
    // <-escape so a hostile path can't smuggle a </script> in.
    const fileJs = JSON.stringify(displayPath).replace(/</g, "\\u003c");
    const inject =
      `\n<style>${ANNOTATE_CSS}</style>\n` +
      `<script>Object.assign(document.body.dataset,{mdFile:${fileJs},mdHash:"${hash}"});</script>\n` +
      (DICTATE_SRC ? `<script>${DICTATE_SRC}</script>\n` : "") +
      `<script>${ANNOTATE_JS}</script>\n`;
    const i = html.toLowerCase().lastIndexOf("</body>");
    html = i === -1 ? html + inject : html.slice(0, i) + inject + html.slice(i);
  }
} else {
  // Both payloads are JS string/object literals in the page: `<-escaped` so a
  // `</script>` (or `<!--`) in the document or a path cannot end the script.
  const mdJs = JSON.stringify(src).replace(/</g, "\\u003c");
  const imgJs = JSON.stringify(imageMap(src)).replace(/</g, "\\u003c");
  const boot = `(${pageBoot})(${mdJs},${imgJs});`;
  html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<style>${CSS}${noAnnotate ? "" : ANNOTATE_CSS}</style>
</head>
<body data-md-file="${esc(displayPath)}" data-md-hash="${hash}">
<article class="markdown-body"></article>
<script src="${CDN.marked}"></script>
<script src="${CDN.hljs}"></script>
<script src="${CDN.markedHighlight}"></script>
<script src="${CDN.headingId}"></script>
<script>${boot}</script>
${noAnnotate ? "" : `${DICTATE_SRC ? `<script>${DICTATE_SRC}</script>` : ""}
<script>${ANNOTATE_JS}</script>`}
</body>
</html>`;
}

let dest;
if (isHtml && noAnnotate && !outPath) {
  dest = resolve(file); // nothing to inject — open the original in place
} else {
  dest =
    outPath ||
    join(mkdtempSync(join(tmpdir(), "md-")), `${title || "preview"}.html`);
  writeFileSync(dest, html, "utf8");
}

if (noOpen) {
  console.log(dest);
} else {
  const opener =
    process.platform === "darwin"
      ? "open"
      : process.platform === "win32"
      ? "cmd"
      : "xdg-open";
  const openArgs = process.platform === "win32" ? ["/c", "start", "", dest] : [dest];
  execFile(opener, openArgs, (err) => {
    if (err) {
      console.error(`md: could not open browser: ${err.message}`);
      console.log(dest);
    }
  });
}
