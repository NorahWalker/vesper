import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import time,random,sys,numpy as np,glob,os,hashlib; from PIL import Image,ImageDraw,ImageFont; from vesper.games import sight as S
R=random.Random(5); med=lambda r:sorted(r)[len(r)//2]; held=lambda n:int(hashlib.md5(n.lower().encode()).hexdigest(),16)%3==0
S._digits(); t=time.perf_counter(); own={f.lower() for f in S._FONTS}; base=S._digits()
# fonts a person can read as digits: judged by the base examples alone
other=[p for f in S._folders() if f.is_dir() for p in f.glob("*.[to]tf") if p.stem.lower() not in own and held(p.stem)]
def readable(p):
    a=S._drawn(p); return a is not None and (base[1][(a@base[0].T).argmax(1)]==np.arange(10)).sum()>=8
other=[p for p in other if readable(p)]
if sys.argv[1]=="learn": t=time.perf_counter(); n=S.learn_fonts(held); print("fonts known",n,"in %.1f s"%(time.perf_counter()-t))
print(len(other),"fonts kept aside for the test")
for name,fonts in (("known",[S._folders()[0]/("%s.ttf"%f) for f in ("arialbd","segoeui","verdana","calibrib")]),("kept aside",other)):
    for n,sz in ((9,44),(25,40),(25,18),(9,90)):
        good=whole=0; ts=[]; N=14; extra=0; miss={}
        for k in range(N):
            fp=R.choice(fonts); f=ImageFont.truetype(str(fp),sz); bg=R.choice([(43,135,209),(250,248,239),(30,30,34)]); ink=(255,)*3 if sum(bg)<600 else (60,58,50)
            i=Image.new("RGB",(900,700),bg); d=ImageDraw.Draw(i); c=[(x,y) for x in range(7) for y in range(5)]; R.shuffle(c); want={}
            for j,(x,y) in enumerate(c[:n],1): d.rounded_rectangle((30+x*120,30+y*130,130+x*120,130+y*130),8,outline=ink,width=4); d.text((80+x*120,80+y*130),str(j),fill=ink,font=f,anchor="mm"); want[j]=(80+x*120,80+y*130)
            t=time.perf_counter(); got=S.numbers(np.asarray(i)); ts.append((time.perf_counter()-t)*1000)
            bad=[w for w,p in want.items() if not any(g.value==w and abs(g.centre[0]-p[0])<30 and abs(g.centre[1]-p[1])<30 for g in got)]; good+=n-len(bad); whole+=not bad; extra+=max(0,len(got)-n)
            if bad: miss[fp.stem]=[(w,[g.value for g in got if abs(g.centre[0]-want[w][0])<45 and abs(g.centre[1]-want[w][1])<45]) for w in bad[:3]]
        print(f"{name}, {n} x {sz} px: right {good}/{n*N}, whole {whole}/{N}, extra {extra}, {med(ts):.0f} ms",dict(list(miss.items())[:3]))
