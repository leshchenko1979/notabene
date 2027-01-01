(function () {
  // tests/client.test.js evaluates this file in node to pin the strings the
  // layer builds, where there is no document at all. Only the DOM-free
  // helpers are exported there and nothing else in the layer runs; in a
  // browser `document` is always present and this guard never fires.
  if (typeof document === "undefined") {
    window.__notabeneAnnotate = {
      cellDesc: cellDesc, locationLine: locationLine, clip: clip, trim: trim,
    };
    return;
  }

  const notes = [];
  const isMac = navigator.platform.indexOf("Mac") === 0;
  const mod = isMac ? "⌘" : "Ctrl-";
  const BUBBLE =
    '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'stroke-linejoin="round"><path d="M14 9.5a2 2 0 0 1-2 2H6l-3.5 3v-3h-.5a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>';

  let seq = 0;
  let active = null;
  let composer = null;
  let pill = null;
  let pending = [];
  let liveDict = null; // the utterance being dictated: { stop() }

  const body = document.body;
  const file = body.dataset.mdFile || "document";
  // Rendered markdown wraps content in .markdown-body; an arbitrary HTML page
  // (html mode) has no such wrapper, so the whole body is the article. The UI
  // is appended to body too — everything that reads text must skip it (inUI).
  const article = document.querySelector(".markdown-body") || body;
  // Storage prefix renamed with the project: notes saved under the old key are
  // dropped by design.
  const PREFIX = "notabene:v1:";
  const KEY = PREFIX + (body.dataset.mdHash || "nohash");
  const MAX_AGE = 30 * 864e5;
  const MAX_DOCS = 40;

  // Safari and some embedded webviews throw on storage access rather than
  // returning null, so probe once and degrade to in-memory notes if absent.
  const store = (function () {
    try {
      localStorage.setItem(PREFIX + "probe", "1");
      localStorage.removeItem(PREFIX + "probe");
      return localStorage;
    } catch (e) {
      return null;
    }
  })();

  const panel = document.createElement("aside");
  panel.className = "anno-panel";
  panel.innerHTML =
    '<div class="anno-head"><span class="anno-title">Notes <span data-count></span></span>' +
    '<button class="anno-icon" data-close title="Hide panel">›</button></div>' +
    '<div class="anno-list"></div>' +
    '<div class="anno-foot"><button class="anno-copy" disabled>Copy for agent</button></div>';
  const list = panel.querySelector(".anno-list");
  const copyBtn = panel.querySelector(".anno-copy");
  const countEl = panel.querySelector("[data-count]");

  const fab = document.createElement("button");
  fab.className = "anno-fab";
  fab.title = "Show notes";

  const toast = document.createElement("div");
  toast.className = "anno-toast";

  document.body.append(panel, fab, toast);

  function flash(msg) {
    toast.textContent = msg;
    toast.classList.add("anno-show");
    clearTimeout(flash.t);
    flash.t = setTimeout(function () {
      toast.classList.remove("anno-show");
    }, 1700);
  }

  function inUI(node) {
    if (!node) return false;
    const el = node.nodeType === 1 ? node : node.parentElement;
    return !!el && !!el.closest(".anno-panel, .anno-composer, .anno-pill, .anno-fab, .anno-toast");
  }

  // --- anchoring -----------------------------------------------------------

  // Split the boundary text nodes so the range lands exactly on node edges;
  // every node it then covers can be wrapped whole.
  function splitBoundaries(range) {
    const sc = range.startContainer;
    if (sc.nodeType === 3 && range.startOffset > 0 && range.startOffset < sc.nodeValue.length) {
      const sameNode = range.endContainer === sc;
      const endOff = range.endOffset;
      const cut = range.startOffset;
      const tail = sc.splitText(cut);
      range.setStart(tail, 0);
      if (sameNode) range.setEnd(tail, endOff - cut);
    }
    const ec = range.endContainer;
    if (ec.nodeType === 3 && range.endOffset > 0 && range.endOffset < ec.nodeValue.length) {
      ec.splitText(range.endOffset);
      range.setEnd(ec, ec.nodeValue.length);
    }
  }

  function textNodesIn(range) {
    const root = range.commonAncestorContainer;
    const walker = document.createTreeWalker(
      root.nodeType === 3 ? root.parentNode : root,
      NodeFilter.SHOW_TEXT
    );
    const out = [];
    let n;
    while ((n = walker.nextNode())) {
      if (!n.nodeValue.trim()) continue;
      if (range.comparePoint(n, 0) >= 0 && range.comparePoint(n, n.nodeValue.length) <= 0) {
        out.push(n);
      }
    }
    return out;
  }

  function wrapRange(range, cls, id) {
    splitBoundaries(range);
    return textNodesIn(range).map(function (n) {
      const m = document.createElement("mark");
      m.className = cls;
      if (id) m.dataset.anno = id;
      n.parentNode.insertBefore(m, n);
      m.appendChild(n);
      return m;
    });
  }

  function unwrap(marks) {
    marks.forEach(function (m) {
      const parent = m.parentNode;
      if (!parent) return;
      while (m.firstChild) parent.insertBefore(m.firstChild, m);
      parent.removeChild(m);
      parent.normalize();
    });
  }

  // --- character offsets --------------------------------------------------
  //
  // Wrapping text in <mark> splits text nodes but never changes the characters
  // themselves, so an offset into the article's text stays valid no matter how
  // many highlights already exist — which makes it a stable anchor to store.

  function charOffset(container, offset) {
    const r = document.createRange();
    r.setStart(article, 0);
    r.setEnd(container, offset);
    return r.toString().length;
  }

  function textIndex() {
    const walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT);
    const idx = [];
    let total = 0;
    let n;
    while ((n = walker.nextNode())) {
      if (inUI(n)) continue; // when article === body, the panel's text is inside it
      idx.push({ node: n, start: total });
      total += n.nodeValue.length;
    }
    return idx;
  }

  function pointAt(idx, target, isEnd) {
    for (let i = 0; i < idx.length; i++) {
      const e = idx[i];
      const end = e.start + e.node.nodeValue.length;
      const hit = isEnd ? target > e.start && target <= end : target >= e.start && target < end;
      if (hit) return { node: e.node, off: target - e.start };
    }
    return null;
  }

  // Rebuilt per note: each wrapRange re-splits nodes and invalidates the index.
  function rangeFromOffsets(start, end) {
    const idx = textIndex();
    const s = pointAt(idx, start, false);
    const e = pointAt(idx, end, true);
    if (!s || !e) return null;
    const r = document.createRange();
    r.setStart(s.node, s.off);
    r.setEnd(e.node, e.off);
    return r;
  }

  // Nearest heading at or above the anchor, in document order.
  function sectionOf(el) {
    const own = el.closest("h1,h2,h3,h4,h5,h6");
    if (own) return own.textContent.trim();
    let n = el;
    while (n && n !== document.body) {
      let p = n.previousElementSibling;
      while (p) {
        if (/^H[1-6]$/.test(p.tagName)) return p.textContent.trim();
        const nested = p.querySelectorAll("h1,h2,h3,h4,h5,h6");
        if (nested.length) return nested[nested.length - 1].textContent.trim();
        p = p.previousElementSibling;
      }
      n = n.parentElement;
    }
    return null;
  }

  // The annotated tree is `.markdown-body` (or the whole body on an HTML page).
  // Everything outside it — the metadata block above the article, the page
  // chrome — has no character offsets, because an offset is a position in the
  // ARTICLE's text. Writing one for a selection outside it would be a fiction
  // that restores onto the wrong passage, so such a note stores no anchor at
  // all and is addressed by a DOM-derived locator instead.
  function inArticle(node) {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    return !!el && (article === el || article.contains(el));
  }

  // Name a place in the DOM, in the same `container › key` shape the metadata
  // block already reads as. A row of the metadata table is addressed by its
  // first cell's text (`front matter › title`), which is the key the document
  // itself uses; anything else falls back to its element name.
  function outsideLocator(node) {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    if (!el) return "outside the document body";
    const fm = el.closest && el.closest(".notabene-frontmatter");
    if (fm) {
      const row = el.closest("tr");
      const key = row && row.cells && row.cells.length ? clip(row.cells[0].textContent) : "";
      return key ? "front matter › " + key : "front matter";
    }
    const tag = el.tagName ? el.tagName.toLowerCase() : "";
    return tag ? "outside the document body › " + tag : "outside the document body";
  }

  // A quote from inside a table cell is often just a number — meaningless
  // without coordinates. Name the cell the way the table itself does: row
  // label (first cell of its row) and column header (same index in the
  // table's first row). Recomputed from the DOM on restore, like sections.
  function clip(s) {
    s = s.replace(/\s+/g, " ").trim();
    return s.length > 40 ? s.slice(0, 37).trim() + "…" : s;
  }

  // Which table this is, counted in document order among the article's tables,
  // plus the two things that identify it to a human: its <caption>, if it has
  // one, and the heading above it. The ordinal alone says nothing when the
  // reader is looking at the rendered page rather than the DOM.
  function tableId(table) {
    const all = article.querySelectorAll("table");
    let ord = 0;
    for (let i = 0; i < all.length; i++) {
      if (all[i] === table) { ord = i + 1; break; }
    }
    return {
      ord: ord || 1,
      caption: table.caption ? clip(table.caption.textContent) : null,
      section: sectionOf(table),
    };
  }

  function cellOf(el) {
    // A cell in the metadata block is not a cell of the DOCUMENT: it has no
    // row of the prose around it, so naming it would misplace the note.
    if (!inArticle(el)) return null;
    const cell = el.closest("td, th");
    const table = cell && cell.closest("table");
    if (!table) return null;
    const row = cell.parentElement;
    const ci = cell.cellIndex;
    const head = (table.tHead && table.tHead.rows[0]) || table.rows[0];
    const id = tableId(table);
    if (row === head) {
      return { header: true, col: clip(cell.textContent), ri: 1, ci: ci + 1,
               table: id.ord, caption: id.caption, section: id.section };
    }
    const col = head && head.cells[ci] ? clip(head.cells[ci].textContent) : null;
    // The row label is the row's first cell — including when the selection IS
    // in that cell, where the label is the quote's own row. A bare quote with
    // no row named is exactly the ambiguity the row label exists to remove.
    const rowLabel = row.cells[0] ? clip(row.cells[0].textContent) : null;
    return {
      col: col,
      row: rowLabel,
      ri: row.rowIndex + 1, // 1-based over the table's rows, header included
      ci: ci + 1,
      table: id.ord,
      caption: id.caption,
      section: id.section,
    };
  }

  // `\u2014 table 2 ("Comparison", after \u00a7 "3. Cost") row "claude-opus-4.5",
  // column "IQ" (row 3 \u00d7 column 2)`. The names let a human find the cell; the
  // 1-based row and column let an agent index it without counting. `ownSection`
  // is the section the note's own line already names: when the table sits
  // under it, repeating it would say the same thing twice.
  function cellDesc(c, ownSection) {
    if (!c) return "";
    let table = "table " + (c.table || 1);
    const id = [];
    if (c.caption) id.push('"' + c.caption + '"');
    if (c.section && c.section !== ownSection) id.push('after \u00a7 "' + c.section + '"');
    if (id.length) table += " (" + id.join(", ") + ")";
    const col = c.col ? 'column "' + c.col + '"' : "column " + c.ci;
    if (c.header) {
      return " \u2014 " + table + " header row, " + col +
        " (row " + c.ri + " \u00d7 column " + c.ci + ")";
    }
    const row = c.row ? 'row "' + c.row + '"' : "row " + c.ri;
    return " \u2014 " + table + " " + row + ", " + col +
      " (row " + c.ri + " \u00d7 column " + c.ci + ")";
  }

  // The one line that says where a note is — the panel card and the exported
  // markdown read the same words because they read the same function. A note
  // outside the article carries a locator and NO section: the location is a
  // fact about the DOM, while a section would be a guess at which heading the
  // reader meant.
  function locationLine(note) {
    if (note.locator) return note.locator;
    if (!note.quote) return "General";
    return note.section ? "\u00a7 " + note.section : "(no section)";
  }

  // --- notes ---------------------------------------------------------------

  // Takes the marks the composer already placed rather than a Range: by save
  // time the range has been invalidated by wrapping and normalize().
  function addNote(marks, quote, anchor, text, silent, locator) {
    const id = "n" + ++seq;
    marks.forEach(function (m) {
      m.className = "anno";
      m.dataset.anno = id;
    });
    const note = {
      id: id, text: text, marks: marks, fresh: !silent,
      // A note outside the article keeps its quote but has no anchor and no
      // section: the locator IS its address, and a section would be a guess at
      // which heading the reader meant.
      quote: quote || null,
      anchor: locator ? null : (marks.length ? anchor : null),
      locator: locator || null,
      section: locator || !marks.length ? null : sectionOf(marks[0]),
      cell: marks.length ? cellOf(marks[0]) : null,
    };
    notes.push(note);
    body.classList.add("anno-open");
    render();
    note.fresh = false;
    if (!silent) {
      setActive(id, false);
      persist();
    }
  }

  // Swap the card's text for a textarea in place. Blur commits (so clicking
  // anywhere else just saves); Esc reverts. Empty text keeps the old note
  // rather than silently deleting it — delete is its own button.
  function startEdit(note) {
    const card = list.querySelector('[data-anno="' + note.id + '"]');
    if (!card || card.querySelector("textarea")) return;
    const t = card.querySelector(".anno-text");
    const ta = document.createElement("textarea");
    ta.className = "anno-edit-ta";
    ta.value = note.text;
    t.replaceWith(ta);
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
    ta.onclick = function (e) { e.stopPropagation(); };
    let done = false;
    function finish(saveIt) {
      if (done) return;
      done = true;
      const v = ta.value.trim();
      if (saveIt && v && v !== note.text) {
        note.text = v;
        persist();
      }
      render();
    }
    ta.onblur = function () { finish(true); };
    ta.onkeydown = function (e) {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        finish(true);
      } else if (e.key === "Escape") {
        e.stopPropagation();
        finish(false);
      }
    };
  }

  function removeNote(id) {
    const i = notes.findIndex(function (n) { return n.id === id; });
    if (i === -1) return;
    unwrap(notes[i].marks);
    notes.splice(i, 1);
    if (active === id) active = null;
    render();
    persist();
  }

  // --- persistence ---------------------------------------------------------

  function persist() {
    if (!store) return;
    try {
      if (!notes.length) return store.removeItem(KEY);
      store.setItem(KEY, JSON.stringify({
        file: file,
        at: Date.now(),
        notes: notes.map(function (n) {
          return { text: n.text, quote: n.quote, anchor: n.anchor, locator: n.locator };
        }),
      }));
    } catch (e) {
      flash("Couldn't save notes — storage is full");
    }
  }

  // Drop stale docs so a year of annotating can't fill the origin's quota.
  function prune() {
    if (!store) return;
    const mine = [];
    for (let i = 0; i < store.length; i++) {
      const k = store.key(i);
      if (!k || k.indexOf(PREFIX) !== 0) continue;
      let at = 0;
      try { at = (JSON.parse(store.getItem(k)) || {}).at || 0; } catch (e) { at = 0; }
      mine.push({ key: k, at: at });
    }
    const dead = mine.filter(function (e) { return Date.now() - e.at > MAX_AGE; });
    const live = mine.filter(function (e) { return Date.now() - e.at <= MAX_AGE; });
    live.sort(function (a, b) { return b.at - a.at; });
    dead.concat(live.slice(MAX_DOCS)).forEach(function (e) {
      if (e.key !== KEY) store.removeItem(e.key);
    });
  }

  function restore() {
    if (!store) return;
    let saved;
    try { saved = JSON.parse(store.getItem(KEY) || "null"); } catch (e) { return; }
    if (!saved || !saved.notes || !saved.notes.length) return;
    let n = 0;
    saved.notes.forEach(function (s) {
      let marks = [];
      if (s.anchor) {
        const r = rangeFromOffsets(s.anchor.start, s.anchor.end);
        // The hash guarantees identical text, so this should always match;
        // if it somehow doesn't, drop the note rather than mis-anchor it.
        if (!r || r.toString().replace(/\s+/g, " ").trim() !== s.quote) return;
        marks = wrapRange(r, "anno", null);
      }
      addNote(marks, s.quote, s.anchor, s.text, true, s.locator);
      n++;
    });
    if (n) flash("Restored " + n + " note" + (n > 1 ? "s" : ""));
  }

  function ordered() {
    const anchored = notes.filter(function (n) { return n.marks.length; });
    const general = notes.filter(function (n) { return !n.marks.length; });
    anchored.sort(function (a, b) {
      const rel = a.marks[0].compareDocumentPosition(b.marks[0]);
      return rel & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
    return anchored.concat(general);
  }

  function setActive(id, scrollDoc) {
    active = id;
    document.querySelectorAll("mark.anno").forEach(function (m) {
      m.classList.toggle("anno-active", m.dataset.anno === id);
    });
    list.querySelectorAll(".anno-card").forEach(function (c) {
      c.classList.toggle("anno-active", c.dataset.anno === id);
    });
    const note = notes.find(function (n) { return n.id === id; });
    if (scrollDoc && note && note.marks.length) {
      note.marks[0].scrollIntoView({ behavior: "smooth", block: "center" });
    }
    const card = list.querySelector('[data-anno="' + id + '"]');
    if (card) card.scrollIntoView({ block: "nearest" });
  }

  function render() {
    const n = notes.length;
    countEl.textContent = n || "";
    fab.innerHTML = BUBBLE + "<span>Notes</span>" +
      (n ? '<span class="anno-count">' + n + "</span>" : "");
    copyBtn.disabled = !n;
    copyBtn.classList.remove("anno-done");
    copyBtn.textContent = n
      ? "Copy " + n + " note" + (n > 1 ? "s" : "") + " for your agent"
      : "Copy for agent";
    list.textContent = "";
    if (!n) {
      const empty = document.createElement("div");
      empty.className = "anno-empty";
      empty.innerHTML =
        "Select any text to leave a note on it — or press <kbd>" + mod + "K</kbd>.<br><br>" +
        "With nothing selected, <kbd>" + mod + "K</kbd> leaves a general note on the whole document.<br><br>" +
        "When you're done, copy everything as markdown and paste it straight into your agent.";
      list.append(empty);
      return;
    }
    ordered().forEach(function (note) {
      const card = document.createElement("div");
      card.className = "anno-card" + (note.id === active ? " anno-active" : "") +
        (note.fresh ? " anno-new" : "");
      card.dataset.anno = note.id;
      const del = document.createElement("button");
      del.className = "anno-del";
      del.textContent = "×";
      del.title = "Delete note";
      del.onclick = function (e) {
        e.stopPropagation();
        removeNote(note.id);
      };
      const edit = document.createElement("button");
      edit.className = "anno-edit";
      edit.textContent = "✎";
      edit.title = "Edit note";
      edit.onclick = function (e) {
        e.stopPropagation();
        setActive(note.id, false);
        startEdit(note);
      };
      card.append(edit, del);
      const sec = document.createElement("div");
      sec.className = "anno-sec";
      // The card and the exported markdown read the same line, so what the
      // panel shows is what the agent gets.
      let secText = locationLine(note);
      if (note.cell) secText += " · " + cellDesc(note.cell, note.section).replace(/^ — /, "");
      sec.textContent = secText;
      card.append(sec);
      if (note.quote) {
        const q = document.createElement("div");
        q.className = "anno-quote";
        q.textContent = note.quote;
        card.append(q);
      }
      const t = document.createElement("div");
      t.className = "anno-text";
      t.textContent = note.text;
      card.append(t);
      card.onclick = function () { setActive(note.id, true); };
      list.append(card);
    });
  }

  // --- copy ----------------------------------------------------------------

  // Elide the middle of long quotes: enough head and tail for the agent to locate
  // the passage without pasting three paragraphs back at it.
  function trim(q) {
    if (q.length <= 240) return q;
    return q.slice(0, 150).trim() + " … " + q.slice(-70).trim();
  }

  function build() {
    const items = ordered();
    const lines = [
      "Feedback on " + file + " (" + items.length + " note" + (items.length > 1 ? "s" : "") + ")",
      "",
    ];
    items.forEach(function (note, i) {
      const head = i + 1 + ".";
      if (note.quote) {
        lines.push(head + " " + locationLine(note));
        lines.push('   > "' + trim(note.quote) + '"' + cellDesc(note.cell, note.section));
      } else {
        lines.push(head + " General");
      }
      note.text.split("\n").forEach(function (l) { lines.push("   " + l); });
      lines.push("");
    });
    return lines.join("\n").trim() + "\n";
  }

  function copied() {
    copyBtn.classList.add("anno-done");
    copyBtn.textContent = "✓ Copied — paste into your agent";
    clearTimeout(copied.t);
    copied.t = setTimeout(render, 2200);
  }

  function copy() {
    const text = build();
    function fallback() {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.append(ta);
      ta.select();
      try { document.execCommand("copy"); copied(); }
      catch (e) { flash("Copy failed — check clipboard permissions"); }
      ta.remove();
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(copied, fallback);
    } else fallback();
  }

  // --- selection → composer ------------------------------------------------
  //
  // A finished selection opens the composer on its own: no pill to click. The
  // pill helper below is kept intact as the fallback, restored verbatim by the
  // kill switch `window.NOTABENE_AUTO_OPEN = false` — read once here, so it
  // has to be set before this script runs.
  const AUTO_OPEN = !(window.NOTABENE_AUTO_OPEN === false);
  // A touch selection is built by dragging native handles, and Android fires
  // touchend when the gesture STARTS (or never), so the range is only final
  // once it has stopped changing. Long enough to outlast the gap between two
  // handle drags, short enough not to feel like a wait.
  const TOUCH_SETTLE = 700;

  function hidePill() {
    if (pill) pill.remove();
    pill = null;
  }

  function showPill(range) {
    hidePill();
    const el = document.createElement("button");
    el.className = "anno-pill";
    const coarse = matchMedia("(pointer: coarse)").matches;
    el.innerHTML = BUBBLE + "<span>Comment</span>" +
      (coarse ? "" : "<span class=\"anno-kbd\">" + mod + "K</span>");
    const r = range.getBoundingClientRect();
    document.body.append(el);
    const w = el.offsetWidth;
    const top = r.top + scrollY - el.offsetHeight - 8;
    el.style.top = (top < scrollY + 4 ? r.bottom + scrollY + 8 : top) + "px";
    el.style.left = clampLeft(r.left + r.width / 2 + scrollX - w / 2, w) + "px";
    el.onmousedown = function (e) { e.preventDefault(); };
    // Without this the click reaches the document handler, which reads the
    // just-opened composer as an outside click and closes it.
    el.onclick = function (e) {
      e.stopPropagation();
      openComposer(range.cloneRange());
    };
    pill = el;
  }

  function clampLeft(x, w) {
    const gutter = body.classList.contains("anno-open") && innerWidth >= 1060 ? 340 : 0;
    return Math.max(12, Math.min(x, document.documentElement.clientWidth - w - gutter - 12));
  }

  function liveRange() {
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed || !sel.toString().trim()) return null;
    if (inUI(sel.anchorNode) || inUI(sel.focusNode)) return null;
    return sel.getRangeAt(0);
  }

  // A finished mouse selection reports mouseup. A touch selection does not:
  // the range is built by dragging native handles over several seconds, and
  // Android fires touchend when the gesture STARTS (or not at all), so
  // selectionchange is what actually says the range changed. Debounced so it
  // does not fire while the handles are still moving; a collapsed range
  // (a tap that clears the selection) hides the pill.
  let pillTimer = null;
  function checkSelection(delay) {
    // Unreachable in the auto-open flow: that path owns the selection, and the
    // pill is only the fallback the kill switch restores.
    if (AUTO_OPEN) return;
    clearTimeout(pillTimer);
    pillTimer = setTimeout(function () {
      if (composer) return;
      const r = liveRange();
      if (r) showPill(r);
      else hidePill();
    }, delay || 0);
  }

  // --- auto-open ------------------------------------------------------------

  function coarse() { return matchMedia("(pointer: coarse)").matches; }

  // A range built without a mouse drag (shift+arrows, Ctrl+A) never reports a
  // mouseup here, so it settles on the touch timer instead — the debounce that
  // used to put the pill up. While the button is held the range is still being
  // dragged and must not open anything.
  let pointerDown = false;
  document.addEventListener("mousedown", function () { pointerDown = true; }, true);
  document.addEventListener("mouseup", function () { pointerDown = false; }, true);

  // The click a drag-select leaves behind (Chromium fires one on the release
  // target right after mouseup). By then the composer is already open, so that
  // click would reach the outside-click handler below and close the composer
  // the instant it appeared. Armed by auto-open, consumed by the next click.
  let swallowClick = 0;

  function autoOpen() {
    const r = liveRange();
    if (!r) { hidePill(); return; } // collapsed or UI selection: nothing opens
    // Armed before the composer check on purpose: if a composer is ALREADY up,
    // the click this gesture trails must not dismiss it either — selecting a
    // second passage is not a way to cancel the first note.
    swallowClick = Date.now() + 400;
    if (composer) return; // one composer at a time
    openComposer(r.cloneRange());
  }

  // Touch only, and its own timer: a range still being dragged must not open
  // the composer, and the 250 ms pill debounce is neither reused nor shared —
  // the two paths cannot cancel each other.
  let settleTimer = null;
  function settleAutoOpen() {
    clearTimeout(settleTimer);
    settleTimer = setTimeout(autoOpen, TOUCH_SETTLE);
  }

  document.addEventListener("mouseup", function () {
    if (!AUTO_OPEN) return checkSelection(0);
    // A coarse pointer's mouseup is a tap or the start of a handle drag, never
    // the end of a selection: there, selectionchange decides.
    if (coarse()) return;
    autoOpen();
  });
  document.addEventListener("touchend", function () {
    // Deliberately inert in the auto-open flow: touchend marks the START of an
    // Android selection gesture, not its end.
    if (!AUTO_OPEN) checkSelection(120);
  });
  document.addEventListener("selectionchange", function () {
    const sel = getSelection();
    // The textarea owns a range while it is focused — not a document selection.
    if (sel.rangeCount && (inUI(sel.anchorNode) || inUI(sel.focusNode))) return;
    if (AUTO_OPEN) {
      // A mouse-drag selection is final at mouseup and opens at once; a touch
      // or keyboard-built range has no such moment, so it waits until it stops
      // changing. A collapsed range opens nothing either way.
      if (coarse() || !pointerDown) settleAutoOpen();
      return;
    }
    checkSelection(250);
  });
  document.addEventListener("mousedown", function (e) {
    if (!pill || !pill.contains(e.target)) hidePill();
  });
  // The pill is anchored to coordinates captured when it was shown; scrolling
  // under it would leave it pointing at nothing.
  window.addEventListener("scroll", hidePill, { passive: true, capture: true });

  // --- composer ------------------------------------------------------------

  function closeComposer(keepSelection) {
    // A dictation left running would keep pushing audio into a session whose
    // text has nowhere to land: end it (the mic stream itself stays cached).
    if (liveDict) { liveDict.stop().catch(function () {}); liveDict = null; }
    if (composer) composer.remove();
    composer = null;
    unwrap(pending);
    pending = [];
    if (!keepSelection) getSelection().removeAllRanges();
  }

  function openComposer(range) {
    hidePill();
    closeComposer(true);
    // Read the quote, geometry and anchor before wrapping — wrapping splits the
    // very text nodes the range's boundaries point at.
    const quote = range ? range.toString().replace(/\s+/g, " ").trim() : null;
    const rect = range ? range.getBoundingClientRect() : null;
    // A selection outside the annotated tree has no character offset — an
    // offset is a position in the ARTICLE's text, and the metadata block above
    // it is not in that text. Store no anchor at all and name the place from
    // the DOM instead: a wrong offset would restore onto an unrelated passage.
    let anchor = null;
    let locator = null;
    if (range && !inArticle(range.startContainer)) {
      locator = outsideLocator(range.startContainer);
    } else if (range) {
      const start = charOffset(range.startContainer, range.startOffset);
      anchor = { start: start, end: start + range.toString().length };
    }

    // Keep the passage visibly highlighted while the note is being written —
    // the selection itself is lost as soon as the textarea takes focus. These
    // same marks get promoted to the real highlight on save. A selection
    // outside the article gets no marks: the highlight would have to wrap text
    // the note cannot anchor to.
    if (range && !locator) pending = wrapRange(range, "anno-pending", null);
    getSelection().removeAllRanges();

    const el = document.createElement("div");
    el.className = "anno-composer";
    el.innerHTML =
      (quote ? '<p class="anno-composer-quote"></p>' : "") +
      '<textarea rows="3" placeholder="' +
      (quote ? "Add a note…" : "A note about the whole document…") +
      '"></textarea>' +
      '<div class="anno-dl" data-dl hidden>' +
      '<span class="anno-dl-text" data-dl-text></span>' +
      '<span class="anno-dl-track"><span class="anno-dl-fill" data-dl-fill></span></span>' +
      '</div><div class="anno-composer-foot">' +
      // Two rows: the actions on top, the hint under them. The DOM order is the
      // visual order, so Cancel sits left of Dictate/Stop and Add note right —
      // no flex `order` juggling to keep in sync with the CSS.
      '<div class="anno-foot-acts">' +
      '<button class="anno-btn" data-cancel>Cancel</button>' +
      '<span class="anno-mic-wrap">' +
      '<button class="anno-btn anno-mic" data-mic type="button" data-state="idle"' +
      ' title="Dictate this note (recognised on this device)">' +
      '<span class="anno-mic-dot"></span><span data-mic-label>Dictate</span></button></span>' +
      '<button class="anno-btn anno-btn-primary" data-save disabled>Add note</button>' +
      '</div>' +
      '<div class="anno-hint">' + mod + "↵ to save · Esc to cancel</div>" +
      '</div>';
    if (quote) el.querySelector(".anno-composer-quote").textContent = quote;

    document.body.append(el);
    const w = el.offsetWidth;
    const below = rect ? rect.bottom + scrollY + 8 : scrollY + innerHeight / 3;
    const fits = !rect || rect.bottom + el.offsetHeight + 16 < innerHeight;
    el.style.top = (fits ? below : Math.max(scrollY + 12, rect.top + scrollY - el.offsetHeight - 8)) + "px";
    el.style.left = clampLeft(rect ? rect.left + scrollX : innerWidth / 2 - w / 2, w) + "px";
    composer = el;

    const ta = el.querySelector("textarea");
    const saveBtn = el.querySelector("[data-save]");
    ta.focus();
    ta.addEventListener("input", function () {
      saveBtn.disabled = !ta.value.trim();
    });

    function save() {
      const text = ta.value.trim();
      if (!text) return ta.focus();
      const marks = pending;
      pending = []; // hand the marks off so closeComposer leaves them in place
      closeComposer();
      addNote(marks, quote, anchor, text, false, locator);
    }
    saveBtn.onclick = save;
    el.querySelector("[data-cancel]").onclick = function () { closeComposer(); };

    // --- dictation (tinyasr, on-device) ------------------------------------
    // Inserted at the caret rather than replacing the box: a note is often
    // typed, then corrected by voice, then typed again.
    const micBtn = el.querySelector("[data-mic]");
    const micLabel = el.querySelector("[data-mic-label]");
    const dlBox = el.querySelector("[data-dl]");
    const dlText = el.querySelector("[data-dl-text]");
    const dlFill = el.querySelector("[data-dl-fill]");
    const dlTrack = el.querySelector(".anno-dl-track");
    let dict = null; // the utterance in progress: { stop, cancelled }
    let dictSlot = null; // where its text lands, captured when it opened
    let dictLive = false; // still listening: a late chunk must not relabel Stop

    function dlShow(s) {
      if (!s || !s.text) return;
      dlBox.hidden = false;
      const known = s.total > 0;
      dlTrack.style.visibility = known ? "visible" : "hidden";
      const pct = known ? Math.max(0, Math.min(1, s.done / s.total)) : 0;
      dlFill.style.width = (pct * 100).toFixed(1) + "%";
      dlText.textContent = known
        ? s.text + " — " + Math.round(pct * 100) + "% · " +
          (s.done / 1e6).toFixed(1) + " / " + (s.total / 1e6).toFixed(1) + " MB"
        : s.text;
    }
    function dlHide() { dlBox.hidden = true; }

    function micState(state, label) {
      micBtn.dataset.state = state;
      if (label) micLabel.textContent = label;
    }
    // The dictation writes into a span at the caret that grows as words
    // arrive; Stop settles that span and drops the spacing if it stayed empty.
    function dictStart() {
      const at = ta.selectionStart == null ? ta.value.length : ta.selectionStart;
      const end = ta.selectionEnd == null ? at : ta.selectionEnd;
      const pre = ta.value.slice(0, at), post = ta.value.slice(end);
      const pad = pre && !/[\s]$/.test(pre) ? " " : "";
      return {
        text: "",
        show: function (text) {
          this.text = text || "";
          ta.value = pre + (this.text ? pad + this.text : "") + post;
          const pos = (pre + (this.text ? pad + this.text : "")).length;
          ta.setSelectionRange(pos, pos);
          saveBtn.disabled = !ta.value.trim();
        },
      };
    }

    // Ends the utterance in progress. Safe while the mic is still opening (no
    // stop() to call yet — the flag ends it on arrival). Shared by the Stop
    // button, a click in the textarea and typing: taking the box back by hand
    // is the other way to finish a dictation.
    // `takeover` = the user clicked or typed into the box: the text already
    // there (and whatever they wrote) wins over a late final transcript, which
    // would otherwise be written over a stale pre/post snapshot.
    function dictStop(takeover) {
      if (!dict) return;
      const d = dict;
      dict = null;
      dictLive = false;
      if (liveDict === d) liveDict = null; // closeComposer must not stop it twice
      if (!d.stop) { d.cancelled = true; micState("idle", "Dictate"); return; }
      micState("busy", "Transcribing…");
      d.stop().then(function (text) {
        // A takeover keeps the box as the user left it: writing the final
        // transcript back would clobber both the live text and anything typed
        // since (dictSlot.show replays a pre/post snapshot taken before them).
        if (!takeover) dictSlot.show(text);
        else saveBtn.disabled = !ta.value.trim();
        dlHide();
        micState("idle", (text || ta.value.trim()) ? "Dictate" : "Heard nothing");
        ta.focus();
      }, function (err) {
        dlHide();
        micState("idle", "Failed");
        flash("Dictation failed: " + (err && err.message ? err.message : err));
      });
    }

    micBtn.onclick = async function () {
      // One button for the whole life of an utterance: it reads "Dictate",
      // then "Stop" while it is recording. A press while the mic is merely
      // opening is still a no-op; a press once it is recording stops it.
      if (dict) {
        if (dict.stop) dictStop(false);
        return;
      }
      const D = window.__notabeneDictate;
      if (!D || !D.listen) { micState("idle", "No dictation"); return; }
      const d = { stop: null, cancelled: false };
      dict = d;
      dictSlot = dictStart();
      dictLive = true;
      micState("armed", "Allow mic…");
      D.onState(dlShow);
      let h;
      try {
        h = await D.listen(null, function (text) {
          if (dictLive) dictSlot.show(text);
          // only while it is still listening: a late chunk must not relabel
          // the Stop press back to "Listening".
          if (text && dictLive) micState("rec", "Stop");
        });
      } catch (err) {
        if (dict === d) dict = null;
        dictLive = false;
        dlHide();
        const msg = String((err && err.message) || err);
        // Only a permission/device failure is the microphone's fault; a missing
        // AudioWorklet or a failed fetch is the dictation engine's.
        const blocked =
          !/AudioWorklet|fetch|network|HTTP/i.test(msg) &&
          /NotAllowed|Permission|denied|NotFound|microphone|device/i.test(
            (err && err.name ? err.name + " " : "") + msg);
        micState("idle", blocked ? "Mic blocked" : "Dictation failed");
        flash(blocked ? "Microphone unavailable: " + msg : "Dictation failed: " + msg);
        return;
      }
      // The composer can be closed while the mic is still opening (Esc, or a
      // click outside), or the user can take the box back by hand: the
      // utterance then has nowhere to write, so end it.
      if (composer !== el || d.cancelled) {
        dictLive = false;
        dlHide();
        micState("idle", "Dictate");
        h.stop().catch(function () {});
        return;
      }
      d.stop = h.stop;
      liveDict = d;
      micState("rec", "Stop");
    };
    // Clicking into the box takes over from the mic: a note is often finished
    // by hand, and a running dictation would overwrite what gets typed.
    ta.addEventListener("click", function () { dictStop(true); });
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); return; }
      // typing ends dictation for the same reason a click does
      if ((e.key.length === 1 || e.key === "Backspace" || e.key === "Enter") && dict) dictStop(true);
    });

    // Dictation starts on its own: the note is usually spoken straight away,
    // so the box opens with the mic already listening (the permission prompt,
    // once per page, is the only gate). Stop, a click in the box or typing
    // ends it; so does closing the composer.
    //
    // That also spends the model download and opens the microphone on nothing
    // but a selection, which is not what every reader wants: set
    // `window.NOTABENE_STT_AUTOSTART = false` (before this script runs) and the
    // mic waits for the button instead. Auto-open is unaffected.
    if (window.NOTABENE_STT_AUTOSTART !== false &&
        window.__notabeneDictate && window.__notabeneDictate.listen) micBtn.click();
  }

  // --- wiring --------------------------------------------------------------

  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      const r = liveRange();
      openComposer(r ? r.cloneRange() : null);
    } else if (e.key === "Escape") {
      if (composer) closeComposer();
      else if (pill) hidePill();
      else if (body.classList.contains("anno-open")) body.classList.remove("anno-open");
    }
  });

  document.addEventListener("click", function (e) {
    // The click a drag-select leaves behind arrives after the composer is up,
    // and so does the dictation button's own click from openComposer — only a
    // click OUTSIDE the composer would dismiss it, so only that one is eaten.
    if (swallowClick) {
      if (Date.now() > swallowClick) swallowClick = 0;
      else if (!(composer && composer.contains(e.target))) { swallowClick = 0; return; }
    }
    const m = e.target.closest("mark.anno");
    if (m) {
      body.classList.add("anno-open");
      return setActive(m.dataset.anno, false);
    }
    if (composer && !composer.contains(e.target)) closeComposer();
  });

  // html mode injects a <base> so the page's relative assets keep resolving
  // against its original directory — which also silently retargets same-page
  // #links there. Restore in-page anchor behavior when a base is present.
  if (document.querySelector("base")) {
    document.addEventListener("click", function (e) {
      const a = e.target.closest && e.target.closest('a[href^="#"]');
      if (!a) return;
      e.preventDefault();
      const id = a.getAttribute("href").slice(1);
      const t = id && (document.getElementById(id) || document.getElementsByName(id)[0]);
      if (t) t.scrollIntoView();
    });
  }

  fab.onclick = function () { body.classList.add("anno-open"); };
  panel.querySelector("[data-close]").onclick = function () { body.classList.remove("anno-open"); };
  copyBtn.onclick = copy;

  // Only worth nagging about when notes can't be recovered on reload.
  if (!store) {
    addEventListener("beforeunload", function (e) {
      if (notes.length) { e.preventDefault(); e.returnValue = ""; }
    });
  }

  render();
  prune();
  restore();
})();
