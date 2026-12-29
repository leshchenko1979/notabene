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
| `captions.py` | `cap0..3.png` | the four burned-in caption bands |
| `build.py` | `demo.mp4` | cuts the recording into segments, overlays captions, mixes the audio from the events it computes, muxes h264 + aac |

`make.sh` runs them in that order inside `work/`. Intermediates are not committed;
`../demo.mp4` is the only tracked artifact.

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
cut does not.

## Changing the cut

Timings live in `build.py` as one list of segments (`S`), each with a duration in
seconds and a caption. The measured source events are constants at the top of the
segment list — the recording's composer, save and copy moments, and the voice
clip's speech onsets. `build.py` asserts the order it must preserve (model
download before the voice, the 0.5 s armed pause, the transcript trailing the
voice by a second, Add note after the transcript settles) and fails rather than
shipping a drifted timeline. Add a segment, keep the asserts green, re-run.

The audio is mixed in Python on absolute output times, not with an ffmpeg
`adelay` graph: `adelay` drifts against the concatenated timeline, which is how
earlier takes lost sync.
