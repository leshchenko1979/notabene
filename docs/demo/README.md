# demo.mp4 — how it is made

`docs/demo.mp4` is generated, not edited. Everything needed to change it is here.

    sh make.sh          # ~18 s -> writes ../demo.mp4 (byte-for-byte reproducible)

Needs `python3` + Pillow, `ffmpeg`, and the two DejaVu fonts under
`/usr/share/fonts/truetype/dejavu/`. No Node, no build step.

## Stages

| file | writes | what |
| --- | --- | --- |
| `panels.py` | `tui_ask*.png`, `typ_00..25.png`, `think_00..05.png`, `tui_wait.png`, `tui_after.png` | both terminals: the empty prompt, the command typed a glyph at a time, the agent's thinking after Enter, the closing empty prompt and the pasted block |
| `cold.py` | `cold/cold_000..165.png`, `cold_times.txt` | the 8.3 s opening: the same request typed by hand, the typo, the backspace, the vague answer, the give-up. `cold_times.txt` makes each keystroke audible |
| `captions.py` | `cap0..3.png` | the four caption bands, each a bare 720x46 transparent PNG — just the strip, no page area |
| `build.py` | `demo.mp4` | cuts the recording into segments, pads each frame to 720x496 and overlays its caption strip **under** the page (`pad`, then `overlay=0:450` — the band never covers the content), mixes the audio from the events it computes, muxes h264 + aac |

`make.sh` runs them in that order inside `work/`. Intermediates are not committed;
`../demo.mp4` is the only tracked artifact.

The output is **720x496**: a 720x450 page frame with the caption strip padded below it. The
band used to be overlaid at `0:0` and it covered the notes panel's Copy button — the panel is
`position: fixed; bottom: 0`, so the button sits in the last 46 px of the viewport, and the
`Copy` → `✓ Copied — paste into your agent` flip was invisible in the cut. The strip now sits at
`y=450`, under the page, and the flip is on screen (measured: the frames at 27.30 and 27.90 s differ
in 3919 px, at y 422-443).

## assets/

| file | why |
| --- | --- |
| `recording.webm` | the real capture — `record.py` driving a page in Chromium |
| `voice.ogg` | the microphone clip, as recorded |
| `mic-16k.wav` | the same clip at 16 kHz, padded with 8 s of silence **because Chromium's fake capture device loops its input** — without the pad the note text repeats five times |
| `click-soft.wav`, `click-btn.wav` | synthesized clicks (a soft tick and a button) |
| `architecture.md`, `architecture.html` | the document the recording annotates, and the page it rendered to |

`record.py` regenerates `recording.webm` from those inputs. It is the only stage
that needs Playwright, and only when the capture itself must change; editing the
cut does not. It writes the browser's video into `assets/rec/` (gitignored) and
moves the finished take over `assets/recording.webm` — it never wipes `assets/`,
so the voice clip, clicks and page source survive a re-record.

`record.py` also prints two logs that are the only honest way to time the cut.
`TL` lines are its own wall clock around each control action; `PAGE` lines come
from a MutationObserver inside the page (`window.__tl`) watching the composer, the
mic label and the download bar. Together they give the start of every beat —
composer opening, the label flipping to Stop, each download step, each transcript
chunk, Add note, Copy — so `build.py`'s offsets are measured, not guessed.

## Changing the cut

Timings live in `build.py` as one list of segments (`S`), each with a duration in
seconds and a caption. The measured source events are constants at the top of the
segment list, read off the recording frame by frame — the composer opening by
itself, the model download, the transcript chunks, save and copy — plus the voice
clip's speech onsets. The header comment of `build.py` keeps that beat table; it
is the first thing to re-measure when the recording is retaken. There is no
"pill" segment: the annotator opens the composer itself once text is selected,
so one `select` segment covers the drag and the auto-open. `build.py` asserts the
order it must preserve (model download before the voice, the 0.5 s armed pause,
the transcript trailing the voice by a second, Add note after the transcript
settles) and fails rather than shipping a drifted timeline. Add a segment, keep
the asserts green, re-run.

The audio is mixed in Python on absolute output times, not with an ffmpeg
`adelay` graph: `adelay` drifts against the concatenated timeline, which is how
earlier takes lost sync.
