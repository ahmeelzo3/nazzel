"""Draws src/logo.png and src/nazzel.ico (needs: pip install pillow)."""
from pathlib import Path

OUT = Path(__file__).resolve().parent / "src"
from PIL import Image, ImageDraw
S=16; im=Image.new('RGBA',(64*S,64*S),(0,0,0,0)); d=ImageDraw.Draw(im)
A='#A78BFA'; K='#1B1038'
def P(*v): return [x*S for x in v]
d.rounded_rectangle(P(0,0,64,64),10*S,fill=A)
d.rounded_rectangle(P(9.5,9.5,54.5,42.5),8*S,outline=K,width=5*S)
d.polygon([tuple(P(28,19)),tuple(P(39,26)),tuple(P(28,33))],fill=K)
for x0,x1,y in ((14,50,49),(22,42,56)):
    d.line(P(x0,y,x1,y),fill=K,width=4*S)
    for x in (x0,x1): d.ellipse(P(x-2,y-2,x+2,y+2),fill=K)
im.resize((256,256),Image.LANCZOS).save(OUT / 'logo.png')
im.resize((256,256),Image.LANCZOS).save(OUT / 'nazzel.ico',sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
