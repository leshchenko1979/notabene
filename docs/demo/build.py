import glob, os, shutil, subprocess, wave, struct

WEBM = "../assets/recording.webm"
W, H, FPS, SR = 720, 450, 24, 48000
BAR, OH = 46, 450+46   # caption strip lives BELOW the frame, never over it
TMP = "seg13"; shutil.rmtree(TMP, ignore_errors=True); os.makedirs(TMP)

# ── what the recording actually shows ─────────────────────────────────
# Times below are read off assets/recording.webm (1280x800, 25 fps, 21.20 s,
# 530 frames) — a still at T, or OCR of one with tesseract. record.py prints the
# same beats on its own clock with a TL/PAGE line per event, so a re-record can
# be re-measured without guessing (this take: /tmp/record-new.log — TL/PAGE runs
# ~0.2 s ahead of the video's own timestamps, the cut uses the video clock):
#   0.04  page painted           1.08  the mermaid flowchart paints
#   2.52  scrolled to the Error rate table
#   3.84-4.60  the drag across "A failed batch leaves …"
#   4.64  the composer opens BY ITSELF (there is no pill and nothing is clicked)
#   4.72  the mic button reads "Stop" with the red dot, dictation already running
#   4.68  "Loading the speech engine…"   5.12-6.00  download 0 % -> 100 %
#   7.72  "Starting the model…"          9.92 first transcript chunk
#   11.84 / 15.08 / 16.80  the rest of the transcript
#   16.92 Stop pressed -> "Transcribing…" 17.72 label back to "Dictate"
#   18.72 Add note clicked                18.80 the notes panel slides in
#   19.84 Copy pressed                    19.88 "Copied — paste into your agent"
# The recording has no pill segment any more: "select" covers drag + auto-open.
# The page now carries front-matter metadata and a mermaid diagram above the
# prose, so the page-painted -> scroll gap (2.5 s) is longer than it was at
# 1.0.1 (1.7 s): the diagram renders from a CDN and the scroll happens after it.

# ── voice is the clock ────────────────────────────────────────────────
# voice48.wav: speech1 0.342-3.356 | pause | speech2 4.181-5.210 | end 5.66
VTRIM = 0.30                                  # drop the clip's lead-in silence
V1_ON, V1_END = 0.342-VTRIM, 3.356-VTRIM      # 0.042 .. 3.056
V2_ON, V2_END = 4.181-VTRIM, 5.210-VTRIM      # 3.881 .. 4.910
V_END         = 5.660-VTRIM                   # 5.360
LAG           = 1.04                          # text trails the voice by a full second
ARMED         = 0.50              # mic armed, box empty, after the model lands
COLD_N, COLD_RATE = 166, 20          # the struggle, before the tool exists
COLD_D        = COLD_N / COLD_RATE

# ── clean source stills ───────────────────────────────────────────────
def still(t, out):
    subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error","-ss","%.3f"%t,
                    "-i",WEBM,"-frames:v","1","-update","1",out], check=True)
still(8.60,  "composer_open.png")   # composer open by itself, "Starting the model…", box empty
still(18.16, "hold7.png")           # transcript settled, label back to Dictate, nothing clicked

S = [
 dict(n="cold",    k="seq", src="cold/cold_%03d.png", d=COLD_D, rate=COLD_RATE, cap="cap0.png"),
 dict(n="ask",     k="img", src="tui_ask.png",    d=0.34, cap="cap1.png"),
 dict(n="blink",   k="img", src="tui_ask_off.png",d=0.30, cap="cap1.png"),
 dict(n="type",    k="seq", src="typ_%02d.png",   d=1.63, rate=16, cap="cap1.png"),
 dict(n="typed",   k="img", src="typ_25.png",     d=0.40, cap="cap1.png"),
 dict(n="think",   k="seq", src="think_%02d.png", d=1.50, rate=4, cap="cap1.png"),
 dict(n="page",    k="webm", st=0.30, d=2.60, sp=1.00, sd=2.60, cap="cap2.png"),
 dict(n="select",  k="webm", st=3.40, d=1.70, sp=1.00, sd=1.70, cap="cap2.png"),
 dict(n="load",    k="webm", st=5.10, d=1.30, sp=1.00, sd=1.30, cap="cap2.png"),
 dict(n="armed",   k="img", src="composer_open.png", d=ARMED, cap="cap2.png"),
 dict(n="listen",  k="img", src="composer_open.png", d=LAG,   cap="cap2.png"),
 dict(n="sen1",    k="webm", st=11.70, d=3.60, sp=1.00, sd=3.60, cap="cap2.png"),
 dict(n="hold1",   k="img", src=None,  d=0.0,  cap="cap2.png"),
 dict(n="sen2",    k="webm", st=16.40, d=1.60, sp=1.00, sd=1.60, cap="cap2.png"),
 dict(n="hold",    k="img", src="hold7.png",  d=0.90, cap="cap2.png"),
 dict(n="save",    k="webm", st=18.26, d=0.7917, sp=1.00, sd=0.80, cap="cap2.png"),
 dict(n="note",    k="webm", st=19.11, d=0.2917, sp=1.00, sd=0.32, cap="cap3.png"),
 dict(n="copy",    k="webm", st=19.40, d=1.00, sp=1.00, sd=1.00, cap="cap3.png"),
 dict(n="wait",    k="img", src="tui_wait.png",  d=1.10, cap="cap3.png"),
 dict(n="after",   k="img", src="tui_after.png", d=2.60, cap="cap3.png"),
]

# pass 1: offsets up to listen, then derive hold1 from the voice
off = 0.0
for s in S:
    if s["n"] == "hold1":
        s["d"] = max(0.0, (vcue + V2_ON + LAG) - off)
    s["n_f"] = max(1, round(s["d"]*FPS)); s["d"] = s["n_f"]/FPS
    s["o"] = off
    if s["n"] == "listen": vcue = off          # the voice starts with the listening beat
    off += s["d"]
DUR = off
BY = {s["n"]: s for s in S}
def at(n, wt=0.0): return BY[n]["o"] + wt

VCUE = at("listen")
# Cues are the click/voice instants, each given as an offset into its segment.
# There is no pill click any more and the composer opens itself, so the old
# "pill" / "composer" pair is gone with the button that produced them.
C = dict([("voice", VCUE), ("add note", at("save", 18.72-18.26)),
          ("copy", at("copy", 19.84-19.40)), ("paste", at("after", 0.02))])
# copy: the Click lands 19.84 on the recording's own clock, 0.44 into the
# segment that starts at 19.40.

v1_on, v2_on = VCUE+V1_ON, VCUE+V2_ON
v1_end, v2_end, v_end = VCUE+V1_END, VCUE+V2_END, VCUE+V_END
text1_on, text1_end = at("sen1"), at("sen1")+BY["sen1"]["d"]
text2_on, text2_end = at("sen2"), at("sen2")+BY["sen2"]["d"]
load_end = BY["load"]["o"]+BY["load"]["d"]

print("=== beats ===")
for s in S:
    print("  %6.2f -> %6.2f  %-6s %-6s %3d fr  %s" % (s["o"], s["o"]+s["d"], s["k"], s["n"], s["n_f"], s["cap"][3:4]))
print("  total %.2f s, %d frames" % (DUR, sum(s["n_f"] for s in S)))
print("=== dictation order ===")
print("  model download ends %6.2f" % load_end)
print("  mic armed (silent)  %6.2f -> %6.2f   (%.2f s pause)" % (BY["armed"]["o"], BY["armed"]["o"]+BY["armed"]["d"], BY["armed"]["d"]))
print("  voice starts        %6.2f" % VCUE)
print("  text starts         %6.2f   (lag %.2f s)" % (text1_on, text1_on-v1_on))
print("  speech1 %6.2f -> %6.2f | text1 %6.2f -> %6.2f" % (v1_on, v1_end, text1_on, text1_end))
print("  speech2 %6.2f -> %6.2f | text2 %6.2f -> %6.2f  (lag %.2f)" % (v2_on, v2_end, text2_on, text2_end, text2_on-v2_on))
print("  voice ends %6.2f | add note %6.2f | gap %.2f" % (v_end, C["add note"], C["add note"]-v_end))

assert v_end > load_end + ARMED, "voice interrupts the armed pause"
assert 0.45 <= BY["armed"]["d"] <= 0.55, "armed pause is %.2f s, not 0.5" % BY["armed"]["d"]
assert abs((text1_on-v1_on) - LAG) <= 0.10, "text/voice lag %.2f != 1.0" % (text1_on-v1_on)
assert abs((text2_on-v2_on) - LAG) <= 0.10, "sentence 2 lag %.2f != 1.0" % (text2_on-v2_on)
assert text1_on >= v1_on, "text before the voice"
assert C["add note"] >= text2_end + 0.3, "Add note before the transcript settled"
assert C["add note"] - v_end >= 0.30, "Add note only %.2f s after the voice" % (C["add note"]-v_end)
assert C["copy"] > C["add note"]+0.4, "Copy before the note is added"
assert BY["armed"]["o"] >= load_end - 1e-6, "armed pause starts before the download ends"

def enc(name, args, n, pre, cap):
    out = os.path.join(TMP, name)
     # The caption PNG is a 720x46 strip. Overlaid at y=0 on the 720x450 frame it
     # covered the page — including the notes panel's Copy button, which sits at
     # the very bottom of the fixed panel, so the "Copied" flip was invisible.
     # Pad the frame to OH and overlay at y=H: the strip lands under the content.
    vf = ((pre+",") if pre else "") + "scale=%d:%d:flags=lanczos,pad=%d:%d:0:0:color=0x0b0d11,fps=%d,setsar=1" % (W,H,W,OH,FPS)
    fc = "[0:v]%s[v0];[v0][1:v]overlay=0:%d:format=auto,format=yuv420p[v]" % (vf, H)
    subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error"]+args+[
        "-loop","1","-i",cap,"-filter_complex",fc,"-map","[v]",
        "-frames:v",str(n),"-c:v","libx264","-crf","23","-preset","slow",
        "-pix_fmt","yuv420p",out], check=True)
    return out

files = []
for i, s in enumerate(S):
    nm = "s%02d.mp4" % i
    if s["k"] == "img":
        if s["src"] is None:   # freeze the last frame of the previous segment
            subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error","-sseof","-0.05",
                            "-i",files[-1],"-frames:v","1","-update","1","hold1.png"], check=True)
            s["src"] = "hold1.png"
        files.append(enc(nm, ["-loop","1","-i",s["src"]], s["n_f"], None, s["cap"]))
    elif s["k"] == "seq":
        files.append(enc(nm, ["-framerate",str(s["rate"]),"-start_number","0","-i",s["src"]], s["n_f"], None, s["cap"]))
    else:
        pre = None if s["sp"] == 1.0 else "setpts=(PTS-STARTPTS)*%.4f" % s["sp"]
        files.append(enc(nm, ["-ss","%.4f"%s["st"],"-t","%.4f"%(s["sd"]+0.4),"-i",WEBM], s["n_f"], pre, s["cap"]))
with open(os.path.join(TMP,"list.txt"),"w") as f:
    for p in files: f.write("file '%s'\n" % os.path.abspath(p))
subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error","-f","concat","-safe","0",
                "-i",os.path.join(TMP,"list.txt"),"-c","copy","video13.mp4"], check=True)

def read_wav(p):
    with wave.open(p) as w:
        return list(struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes())))
subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error","-i","../assets/voice.ogg",
                "-ac","1","-ar",str(SR),"-c:a","pcm_s16le","voice48.wav"], check=True)
voice, soft, btn = read_wav("voice48.wav"), read_wav("../assets/click-soft.wav"), read_wav("../assets/click-btn.wav")
voice = voice[int(round(VTRIM*SR)):]                      # clip the lead-in off
N = int(round(DUR*SR)); bed = [0]*N
def mix(clip, t, g):
    i0 = int(round(t*SR))
    for i, s in enumerate(clip):
        j = i0+i
        if 0 <= j < N: bed[j] = max(-32768, min(32767, bed[j] + int(s*g)))

mix(voice, C["voice"], 0.95)
dt = BY["type"]["d"]/26
for i in range(26): mix(soft, BY["type"]["o"]+(i+0.5)*dt, 0.13)
mix(btn, BY["type"]["o"]+26*dt+0.03, 0.28)
mix(soft, BY["page"]["o"], 0.30)
mix(btn, C["add note"], 0.55); mix(soft, C["copy"], 0.5); mix(soft, C["paste"], 0.42)
for ln in open("cold_times.txt"):
    t, kind = ln.split()
    mix(soft if kind == "soft" else btn, BY["cold"]["o"] + float(t), 0.11 if kind == "soft" else 0.16)
with wave.open("mix13.wav","w") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(struct.pack("<%dh" % N, *bed))
subprocess.run(["ffmpeg","-y","-hide_banner","-loglevel","error","-i","video13.mp4","-i","mix13.wav",
                "-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-b:a","80k",
                "-movflags","+faststart","-shortest","demo.mp4"], check=True)
print("\ndemo.mp4", os.path.getsize("demo.mp4"), "bytes,", round(DUR,2), "s")

print("demo.mp4", os.path.getsize("demo.mp4"), "bytes")
