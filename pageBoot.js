// Page-side parser boot. Phase 1 runs after the four blocking CDN <script>
// tags and sets window.__notabenePageBoot(md, images); render.py then inlines
// the raw markdown and image map as JSON literals in a second script tag.
// It must never throw: when the CDN is unavailable the raw markdown is put in
// a <pre class="notabene-raw"> so the page stays readable and annotatable.
// Never write a literal closing script tag in any asset: it ends the tag.
(function () {
  function esc(s) {
    return String(s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  window.__notabenePageBoot = function (md, images) {
    var article = document.querySelector(".markdown-body");
    if (!article) return;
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
  };
})();
