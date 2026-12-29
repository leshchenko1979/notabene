from PIL import Image, ImageDraw, ImageFont
import os, shutil
W,H = 720,450
MONO  = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONOB = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
F  = ImageFont.truetype(MONO, 15)
FB = ImageFont.truetype(MONOB, 15)
FT = ImageFont.truetype(MONOB, 13)
BG=(17,19,25); BAR=(29,32,41); FG=(226,231,238); DIM=(128,136,150)
GRN=(126,214,142); BLU=(120,160,255)
RATE = 20

states = []   # (agent_shown, buf)
ticks  = []   # (frame_index, "soft"|"btn")
agent = False
buf = ""
def emit(n=1):
    for _ in range(n):
        states.append((agent, buf))
def typechars(s):
    global buf
    for ch in s:
        buf += ch; ticks.append((len(states), "soft")); emit()
def backspace(n):
    global buf
    for _ in range(n):
        buf = buf[:-1]; ticks.append((len(states), "btn")); emit()
def pause(n=1):
    emit(n)

def wrap(s, n=60):
    words, lines, cur = s.split(" "), [], ""
    for w in words:
        if not cur: cur = w
        elif len(cur)+1+len(w) <= n: cur += " "+w
        else: lines.append(cur); cur = w
    if cur: lines.append(cur)
    return lines

# ---- the struggle -------------------------------------------------
pause(6)                                             # empty prompt, cursor waiting
typechars("fix the error rate in the architecure")    # the typo: no 't' before 'u'
pause(4)                                             # notices it
backspace(3)                                         # wipes "ure"
typechars("ture")                                    # retypes it right
typechars(" doc")
agent = True; pause(8)                               # the agent asks WHICH part
typechars(" near the retry bit?")                    # vague, useless answer
pause(10)                                            # hesitates
while buf:                                           # gives up: backspace-hold
    backspace(min(3, len(buf)))
pause(8)                                             # back to an empty prompt

shutil.rmtree("cold", ignore_errors=True); os.makedirs("cold")
def draw(agent, text, out):
    img = Image.new("RGB",(W,H),BG); d = ImageDraw.Draw(img)
    d.rectangle([0,0,W,30], fill=BAR)
    for i,c in enumerate([(255,95,86),(255,189,46),(39,201,63)]):
        d.ellipse([14+i*18,11,20+i*18,17], fill=c)
    d.text((W/2,15), "you@host - agent session", font=FT, fill=DIM, anchor="mm")
    y = 52
    if agent:
        d.text((26,y), "agent > which part of architecture.md?", font=F, fill=DIM)
        y += 26
    else:
        y += 26
    lines = wrap(text)
    if not lines:
        d.text((26,y), "> " + chr(0x2588), font=F, fill=GRN)
    else:
        lx, ly = 26, y
        for i, ln in enumerate(lines):
            pre = "> " if i == 0 else "  "
            d.text((26,y), pre+ln, font=F, fill=FG)
            lx = 26 + d.textlength(pre+ln, font=F); ly = y
            y += 23
        d.text((lx,ly), chr(0x2588), font=FB, fill=GRN)
    img.save(out)

for i,(ag,txt) in enumerate(states):
    draw(ag, txt, "cold/cold_%03d.png" % i)
with open("cold_times.txt","w") as f:
    for fi, kind in ticks:
        f.write("%.4f %s\n" % (fi/RATE, kind))
with open("cold_frames.txt","w") as f:
    f.write("%d %d\n" % (len(states), RATE))
print("cold open: %d frames at %d fps = %.2f s, %d keystroke ticks"
      % (len(states), RATE, len(states)/RATE, len(ticks)))
