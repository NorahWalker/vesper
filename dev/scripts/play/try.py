import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import sys,time,threading; import arcade as A
from vesper import demo; from vesper.games import play as P
class L:
    def __init__(s,*a): pass
    start=stop=lambda s: None
demo.Listener=L
def run(w,**k):
    g=P.Gamer(w,lambda:None,lambda:0,w.grabber); s=P.Spec(box=(0,0,A.W,A.H),**k)
    try: r=g.play(s); return r,g
    except P.GameError as e: return "ERR "+str(e),g
for what in sys.argv[1:]:
    t=time.perf_counter()
    if what=="2048": w=A.Game2048(); r,g=run(w,game="2048",seconds=20); print(what,r,"max",max(w.tiles),"keys",len(w.keys))
    if what=="2048fast": w=A.Game2048(2,0,0); r,g=run(w,game="2048",seconds=30); print(what,r,"max",max(w.tiles),"keys",len(w.keys))
    if what=="mid": w=A.Game2048(4,tiles=[2,4,8,16,1024,512,256,128,0,0,64,32,0,0,0,2]); r,g=run(w,game="2048",seconds=8); print(what,r,"max",max(w.tiles),"keys",len(w.keys))
    if what=="aim": w=A.Range(); r,g=run(w,game="targets",colour="red",seconds=6); print(what,r,"hits",w.hits,"miss",w.misses)
    if what=="aimauto": w=A.Range(live=3); r,g=run(w,game="targets",seconds=6); print(what,r,"hits",w.hits,"miss",w.misses)
    if what=="moving": w=A.Range(live=3,speed=300,decoys=2); r,g=run(w,game="targets",colour="red",seconds=6); print(what,r,"hits",w.hits,"miss",w.misses,"wrong",w.wrong)
    if what=="fastmoving": w=A.Range(live=2,speed=700,life=1.0); r,g=run(w,game="targets",colour="red",seconds=6); print(what,r,"hits",w.hits,"miss",w.misses,"gone",w.gone)
    if what=="seq": w=A.Sequence(); r,g=run(w,game="sequence",count=8); print(what,r,"round",w.round,"lost",w.lost)
    if what=="seqfast": w=A.Sequence(0.12,0.06,9,10); r,g=run(w,game="sequence",count=10); print(what,r,"round",w.round,"lost",w.lost)
    if what=="num": w=A.Numbers(); r,g=run(w,game="numbers"); print(what,r,"next",w.next,"wrong",w.wrong,"clicks took %.2f"%(w.taps[-1][0]-w.taps[0][0]) if w.taps else "")
    if what=="numrounds": w=A.Numbers(5,True,6,8,"segoeui"); r,g=run(w,game="numbers"); print(what,r,"round",w.round,"wrong",w.wrong)
    if what=="numstay": w=A.Numbers(25,False,1,9,"verdana"); r,g=run(w,game="numbers"); print(what,r,"next",w.next,"wrong",w.wrong)
