import os, shutil, sys, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)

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
            record_video_dir=OUT,
            record_video_size={"width": 1280, "height": 800},
            accept_downloads=True,
            base_url=None,
        )
        ctx.grant_permissions(["microphone"])
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)
        page.goto("file://" + os.path.join(HERE, "assets", "architecture.html"))
        page.wait_for_selector("h1")
        page.wait_for_selector(".anno-fab", timeout=30000)
        time.sleep(1.2)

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
        # the composer opens itself when the selection finishes; dictation
        # starts with it, so no pill to click and no mic click to start
        page.wait_for_selector(".anno-composer", timeout=10000)
        time.sleep(1.0)

        # dictate: real mic, real tinyasr. The fake capture device LOOPS
        # note.wav, so stop the mic once the sentence lands.
        page.wait_for_function(
            "() => /error rate/i.test((document.querySelector('.anno-composer textarea')||{}).value||'')",
            timeout=180000,
        )
        page.click("[data-mic]")  # the same button; it reads "Stop" while recording
        try:
            page.wait_for_function(
                "() => { const m = document.querySelector('[data-mic-label]'); return m && m.textContent.trim() === 'Dictate'; }",
                timeout=60000,
            )
        except Exception as e:
            print("MIC-WAIT TIMEOUT:", type(e).__name__)
        print("STATE:", page.evaluate("() => ({label: (document.querySelector('[data-mic-label]')||{}).textContent, val: (document.querySelector('.anno-composer textarea')||{}).value, dl: (document.querySelector('[data-dl]')||{}).hidden})"))
        time.sleep(0.9)
        page.click("[data-save]")
        time.sleep(1.0)

        # copy for agent
        if not page.query_selector(".anno-panel"):
            page.click(".anno-fab")
            time.sleep(0.6)
        page.click(".anno-copy")
        time.sleep(1.4)

        note = page.evaluate("() => (document.querySelector('.anno-text')||{}).textContent || ''")
        quote = page.evaluate("() => (document.querySelector('.anno-quote')||{}).textContent || ''")
        print("NOTE:", note)
        print("QUOTE:", quote)
        print("ERRORS:", errs)
        ctx.close()
        b.close()
        for f in os.listdir(OUT):
            print("VIDEO:", os.path.join(OUT, f), os.path.getsize(os.path.join(OUT, f)))

main()
