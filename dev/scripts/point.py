from _here import HERE,OUT
import sys; sys.argv=["x","point",""]
src=open(HERE+"/dry.py",encoding="utf-8").read()
exec(src[:src.index("async def main():")].replace('H.voice.feed=lambda t:spoken.append((time.perf_counter(),t)); H.voice.say=H.voice.feed; H.voice.flush=lambda:None','pass'),globals())
import numpy as np, soxr
from vesper.voice.tts import RATE
spot=[(400,300)]; pt.cursor=lambda:spot[0]; inp.cursor=lambda:spot[0]
names={(90,720):"Glow.png",(1400,755):"V2 track",(1220,45):"Export",(1835,45):"Quick Export"}
pt.windows.at=lambda x,y:11; pt.windows.describe=lambda hw:pw
import vesper.win.screen as sc
H.eyes.piece=lambda x,y,w,h:(lambda b:(premiere().crop(b),(x-b[0],y-b[1])))((min(max(x-w//2,0),1920-w),min(max(y-h//2,0),1080-h),min(max(x-w//2,0),1920-w)+w,min(max(y-h//2,0),1080-h)+h))
H.eyes.uia.at=lambda x,y,wait=0:N(kind="image" if x<800 else "pane",name=names.get((x,y),""),rect=(x-20,y-20,x+20,y+20)) if (x,y) in names else None
TESTS=[("Copy this icon and paste it into this timeline.",[(0,(90,720)),(.62,(1400,755))]),("Vesper, look at this icon. Can you see it?",[(0,(90,720))]),
 ("Click on this.",[(0,(1835,45))]),("Drag this one over to here.",[(0,(90,720)),(.6,(1400,755))]),("I think this is going to be a great video.",[(0,(500,500))])]
def feed(a,moves,t_done):
    x=np.concatenate([np.zeros(8000,np.float32),a,np.zeros(16000*2,np.float32)])+np.random.default_rng(0).normal(0,4e-4,40000+len(a)).astype(np.float32); t=time.perf_counter(); mv=list(moves)
    for i in range(0,len(x)-320,320):
        while mv and i>=8000+mv[0][0]*len(a)-3000: spot[0]=mv.pop(0)[1]
        H.ears.on_audio(x[i:i+320]); d=t+(i+320)/16000-time.perf_counter()
        if d>0: time.sleep(d)
        if "e" not in t_done and i>8000+len(a): t_done["e"]=time.perf_counter()
async def main():
    global t0
    await asyncio.gather(H.brain.start(),asyncio.to_thread(H.hearing.load),asyncio.to_thread(H.voice.warm_up)); await H.brain.warm_up(); H.ears.open=H.ears.close=lambda:None
    A={}
    for s,_ in TESTS: A[s]=soxr.resample(np.concatenate(await asyncio.to_thread(lambda:list(H.voice.synth(s)))),RATE,16000).astype(np.float32)*.6
    print("free",__import__("vesper.voice.engine",fromlist=["x"]).free_mb()); H.voice.feed=lambda t:spoken.append((time.perf_counter(),t)); H.voice.say=H.voice.feed; H.voice.flush=lambda:None
    H.ready=True; H.pointer.start(); H.ears.on=True; got=[]; real=H.handle
    async def handle(text,lang,other="",marks=None,*more): got.append((text,other,marks)); await real(text,lang,other,marks,*more)
    H.handle=handle
    for s,mv in TESTS:
        steps.clear(); spoken.clear(); got.clear(); td={}; await asyncio.to_thread(feed,A[s],mv,td); e=time.time()+9
        while time.time()<e and (H.occupied or not got): await asyncio.sleep(.05)
        g=got[0] if got else ("NOT HEARD","",[]); act=min([x[0] for x in steps+spoken] or [0])
        print(f">> {s}\n   heard {g[0]!r}; marks {[(m.name,m.words,m.what) for m in g[2] or []]}\n   first thing {act-td['e']:.2f}s | steps {' | '.join(x for _,x in steps) or '-'} | says {''.join(x[1] for x in spoken).strip()!r}",flush=True)
    H.pointer.stop(); await H.brain.close(); H.hearing.close(); H.voice.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop); threading.Timer(80,lambda:(print("TIME"),os._exit(1))).start(); H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
