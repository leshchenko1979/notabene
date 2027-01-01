import os, shutil, sys, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")          # committed inputs AND the recording
REC = os.path.join(OUT, "rec")              # throwaway dir for this capture only
# Never wipe OUT: it holds the committed inputs this script reads (mic-16k.wav
# for the fake capture device, voice.ogg, the clicks, architecture.md/html).
# Playwright writes the video into REC; only the resulting recording.webm is
# moved up to OUT at the end.
shutil.rmtree(REC, ignore_errors=True)
os.makedirs(REC, exist_ok=True)

# ── timeline ──────────────────────────────────────────────────────────────
# The capture is wall-clock: Playwright records from context creation until
# ctx.close(). The cut's timestamps are read off this log, not guessed. T0 is
# taken right after the context exists, a few ms before the first frame.
T0 = [None]
def mark(what):
    t = time.time() - T0[0]
    print("TL %6.2f  %s" % (t, what))
    return t

def main():
    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path="/root/.cache/ms-playwright/chromium-1217/chrome-linux64/chrome",
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--single-process",
                "--no-zygote",
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                "--use-file-for-fake-audio-capture=" + os.path.join(HERE, "assets", "mic-16k.wav"),
                "--autoplay-policy=no-user-gesture-required",
                "--disable-gpu",
            ],
        )
        ctx = b.new_context(
            viewport={"width": 1280, "height": 800},
            device_scale_factor=1,
            record_video_dir=REC,
            record_video_size={"width": 1280, "height": 800},
            accept_downloads=True,
            base_url=None,
        )
        T0[0] = time.time()
        ctx.grant_permissions(["microphone"])
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)
        page.goto("file://" + os.path.join(HERE, "assets", "architecture.html"))
        page.wait_for_selector("h1")
        page.wait_for_selector(".anno-fab", timeout=30000)
        mark("page ready, .anno-fab present")
        # The page carries a ```mermaid diagram that renders asynchronously:
        # render.py emits a lazy loader, so the SVG arrives from the CDN AFTER
        # the boot script and REPLACES the <pre>-like source text, which changes
        # the document height. Dragging while that is still in flight puts the
        # mouse on text that is no longer there — the drag lands on nothing and
        # the composer never opens. Wait for the diagram to settle (or for it to
        # never arrive) before the page is scrolled and measured.
        try:
            page.wait_for_function(
                "() => { const m = document.querySelector('.notabene-mermaid');"
                " return !m || m.hasAttribute('data-processed'); }",
                timeout=30000,
            )
            mark("mermaid diagram painted (or absent)")
        except Exception as e:
            print("MERMAID-WAIT TIMEOUT:", type(e).__name__)
        time.sleep(1.2)

        # ── in-page timeline recorder ────────────────────────────────────
        # A MutationObserver stamps, on the page's own clock, every beat the
        # cut keys on: the composer opening by itself, the download indicator
        # and its percentage, the mic label flipping to "Stop" and back to
        # "Dictate", each transcript growth, the saved note, the copied text.
        # It only reads DOM state, so it does not pace the capture — the
        # control flow below is the plain record-then-stop one.
        page.evaluate(r"""() => {
            const ev = [], t0 = performance.now();
            window.__tl = ev;
            const txt = (n) => n ? (n.textContent || '').replace(/\s+/g, ' ').trim() : '';
            const snap = () => {
                const c = document.querySelector('.anno-composer');
                const d = document.querySelector('[data-dl]');
                const ta = c && c.querySelector('textarea');
                return {
                    composer: !!c,
                    dl: !!d && !d.hidden,
                    dlTxt: txt(d).slice(0, 46),
                    mic: txt(document.querySelector('[data-mic-label]')),
                    val: ta ? ta.value : '',
                    pill: !!document.querySelector('.anno-pill'),
                    note: txt(document.querySelector('.anno-text')).length,
                };
            };
            let prev = snap();
            ev.push({t: 0, k: 'init', v: prev});
            new MutationObserver(() => {
                const s = snap(), t = (performance.now() - t0) / 1000;
                for (const k of ['composer', 'dl', 'mic', 'pill', 'note'])
                    if (s[k] !== prev[k]) ev.push({t: t, k: k, v: s[k]});
                if (s.dl && s.dlTxt !== prev.dlTxt) ev.push({t: t, k: 'dlTxt', v: s.dlTxt});
                if (s.val !== prev.val) ev.push({t: t, k: 'val', v: [s.val.length, s.val.slice(-38)]});
                prev = s;
            }).observe(document.documentElement, {
                subtree: true, childList: true, attributes: true, characterData: true,
                attributeFilter: ['hidden', 'class', 'data-state', 'value'],
            });
        }""")
        TL_INSTALLED = time.time() - T0[0]
        print("TL %6.2f  page timeline recorder installed" % TL_INSTALLED)

        # scroll to the error-rate table
        page.evaluate("""() => {
            const h = [...document.querySelectorAll('h2')].find(x => /Error rate/i.test(x.textContent));
            h.scrollIntoView({block: 'center'});
        }""")
        time.sleep(0.9)

        # drag-select the sentence under the table
        rects = page.evaluate("""() => {
            const p = [...document.querySelectorAll('p')].find(x => x.textContent.includes('A failed batch leaves'));
            const r = document.createRange();
            r.selectNodeContents(p);
            const rs = [...r.getClientRects()].filter(x => x.width > 1);
            const a = rs[0], b = rs[rs.length - 1];
            return {x1: a.left, y1: a.top + a.height/2, x2: b.right, y2: b.top + b.height/2};
        }""")
        page.mouse.move(rects["x1"], rects["y1"])
        page.mouse.down()
        page.mouse.move((rects["x1"] + rects["x2"]) / 2, (rects["y1"] + rects["y2"]) / 2, steps=18)
        page.mouse.move(rects["x2"], rects["y2"], steps=18)
        page.mouse.up()
        mark("drag-select released")
        # the composer opens itself when the selection finishes; dictation
        # starts with it, so no pill to click and no mic click to start
        page.wait_for_selector(".anno-composer", timeout=10000)
        mark("composer opened by itself (no pill clicked)")
        time.sleep(1.0)

        # dictate: real mic, real tinyasr. The fake capture device LOOPS
        # note.wav, so stop the mic once the sentence lands.
        page.wait_for_function(
            "() => /error rate/i.test((document.querySelector('.anno-composer textarea')||{}).value||'')",
            timeout=180000,
        )
        mark("transcript holds 'error rate' -> click [data-mic] to stop")
        page.click("[data-mic]")  # the same button; it reads "Stop" while recording
        try:
            page.wait_for_function(
                "() => { const m = document.querySelector('[data-mic-label]'); return m && m.textContent.trim() === 'Dictate'; }",
                timeout=60000,
            )
            mark("mic stopped, label back to Dictate")
        except Exception as e:
            print("MIC-WAIT TIMEOUT:", type(e).__name__)
        print("STATE:", page.evaluate("() => ({label: (document.querySelector('[data-mic-label]')||{}).textContent, val: (document.querySelector('.anno-composer textarea')||{}).value, dl: (document.querySelector('[data-dl]')||{}).hidden})"))
        time.sleep(0.9)
        mark("click [data-save] (Add note)")
        page.click("[data-save]")
        time.sleep(1.0)
        mark("composer closed, note saved")

        # copy for agent
        if not page.query_selector(".anno-panel"):
            page.click(".anno-fab")
            time.sleep(0.6)
            mark("opened the notes panel via .anno-fab")
        mark("click .anno-copy")
        page.click(".anno-copy")
        time.sleep(1.4)
        mark("done")

        note = page.evaluate("() => (document.querySelector('.anno-text')||{}).textContent || ''")
        quote = page.evaluate("() => (document.querySelector('.anno-quote')||{}).textContent || ''")
        print("NOTE:", note)
        print("QUOTE:", quote)
        print("ERRORS:", errs)
        for e in page.evaluate("() => window.__tl || []"):
            # page clock -> capture clock: the observer was installed at
            # TL_INSTALLED, so wall = TL_INSTALLED + (t - t_at_install),
            # where t_at_install is the observer's own first stamp offset.
            print("PAGE %7.2f  %-8s %s" % (TL_INSTALLED + e["t"], e["k"], e["v"]))
        ctx.close()
        b.close()
        vids = [f for f in os.listdir(REC) if f.endswith(".webm")]
        assert vids, "no .webm written to " + REC
        dst = os.path.join(OUT, "recording.webm")
        os.replace(os.path.join(REC, vids[0]), dst)
        shutil.rmtree(REC, ignore_errors=True)
        print("VIDEO:", dst, os.path.getsize(dst))

main()
