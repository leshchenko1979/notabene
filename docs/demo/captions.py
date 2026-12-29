from PIL import Image, ImageDraw, ImageFont
W,H = 720,450
SANSB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
F  = ImageFont.truetype(SANSB, 16)
FN = ImageFont.truetype(SANSB, 15)
BG = (11,13,17,232); ACC = (120,160,255); FG = (231,236,243)
CAPS = [("?", "Struggling to give feedback on agent generated docs?"),
        ("1", "Ask the skill to prepare the annotation page"),
        ("2", "Select text and dictate your annotation"),
        ("3", "Copy the result and paste it to the agent")]
BAR = 46
for i, (badge, txt) in enumerate(CAPS):
    img = Image.new("RGBA", (W,H), (0,0,0,0)); d = ImageDraw.Draw(img)
    top = H-BAR
    d.rectangle([0, top, W, H], fill=BG)
    d.rectangle([0, top, W, top+3], fill=ACC+(255,))
    bw = d.textlength(badge, font=FN)+16
    d.rounded_rectangle([20, top+14, 20+bw, top+34], radius=9, fill=ACC+(255,))
    d.text((20+bw/2, top+24), badge, font=FN, fill=(10,12,16,255), anchor="mm")
    d.text((20+bw+12, top+23), txt, font=F, fill=FG+(255,), anchor="lm")
    img.save("cap%d.png" % i)
    assert d.textlength(txt, font=F) + 20 + bw + 12 < W-16, "caption %d overflows" % i
for i,(b,t) in enumerate(CAPS):
    print("cap%d [%s] %s" % (i,b,t))
