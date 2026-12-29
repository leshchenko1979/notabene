from PIL import Image, ImageDraw, ImageFont
W,H = 720,450
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONOB = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
F  = ImageFont.truetype(MONO, 15)
FB = ImageFont.truetype(MONOB, 15)
FT = ImageFont.truetype(MONOB, 13)
BG=(17,19,25); BAR=(29,32,41); FG=(226,231,238); DIM=(128,136,150)
GRN=(126,214,142); BLU=(120,160,255); YEL=(230,200,120)

def frame(title, lines, out):
    img = Image.new("RGB",(W,H),BG); d = ImageDraw.Draw(img)
    d.rectangle([0,0,W,30], fill=BAR)
    for i,c in enumerate([(255,95,86),(255,189,46),(39,201,63)]):
        d.ellipse([14+i*18,11,20+i*18,17], fill=c)
    d.text((W/2,15), title, font=FT, fill=DIM, anchor="mm")
    y = 50
    for item in lines:
        txt, col = item if isinstance(item, tuple) else (item, FG)
        font = FB if col is BLU else F
        if txt:
            d.text((26,y), txt, font=font, fill=col)
        y += 23
    img.save(out)

CMD = "/notabene architecture.md"
PROMPT = [("terminal — you", YEL), ("", FG)]

# opening: empty prompt, blinking cursor, then the command typed a glyph at a time
frame("you@host — 80x24", PROMPT + [("$ █", FG)], "tui_ask.png")
frame("you@host — 80x24", PROMPT + [("$", FG)], "tui_ask_off.png")
for i in range(len(CMD)+1):
    shown = CMD[:i]
    cur = "█" if i < len(CMD) else ""
    frame("you@host — 80x24", PROMPT + [("$ " + shown + cur, GRN)], "typ_%02d.png" % i)

# the agent thinking after Enter: the skill read, the render, the page opening
STEPS = [
  [("  - thinking", DIM)],
  [("  - reading skills/notabene/SKILL.md", DIM)],
  [("  - reading skills/notabene/SKILL.md", DIM),
   ("  - rendering architecture.md", DIM)],
  [("  - reading skills/notabene/SKILL.md", DIM),
   ("  - rendering architecture.md", FG)],
  [("  - reading skills/notabene/SKILL.md", DIM),
   ("  - rendering architecture.md -> /tmp/annotate/architecture.html", DIM)],
  [("  - reading skills/notabene/SKILL.md", DIM),
   ("  - rendering architecture.md -> /tmp/annotate/architecture.html", DIM),
   ("  - opening the page", FG)],
]
for i, st in enumerate(STEPS):
    frame("you@host — 80x24",
          PROMPT + [("$ /notabene architecture.md", GRN), ("", FG)] + st,
          "think_%02d.png" % i)

# closing: an EMPTY command line, then the copied block landing in it
frame("opencrabs — 80x24",
      [("terminal — you", YEL), ("", FG), ("$ █", FG)], "tui_wait.png")

frame("opencrabs — 80x24",
      [("terminal — you", YEL), ("", FG),
       ("$ Feedback on architecture.md (1 note)", FG), ("", FG),
       ("  1. § Error rate", FG),
       ('     > "A failed batch leaves the cursor', DIM),
       ('       uncommitted and is retried by the client."', DIM),
       ("     This table contradicts the API section", GRN),
       ("     above. Fix the error rate. █", GRN)], "tui_after.png")
print("panels: ask/blink, %d typing states, %d thinking states, wait, after" % (len(CMD)+1, len(STEPS)))
