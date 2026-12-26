import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import sys,time; from cdp import Page; from PIL import Image; from vesper import demo; from vesper.games import play as P
class L:
    def __init__(s,*a): pass
    start=stop=lambda s: None
demo.Listener=L
p=Page(sys.argv[1],int(sys.argv[2])); time.sleep(5); g=P.Gamer(p,lambda:None,lambda:0,p.grabber); g.stop_at=time.perf_counter()+int(sys.argv[4])
t=time.perf_counter(); [p.shot() for _ in range(5)]; print("shot %.0f ms"%((time.perf_counter()-t)*200))
try: r=g.play(P.Spec("2048",(0,0,p.w,p.h),seconds=int(sys.argv[4]))); print(r,"%.0f ms a move"%(1000*r.seconds/max(1,r.moves)))
except P.GameError as e: print("ERR",e)
Image.fromarray(p.shot()).save(OUT+"/"+sys.argv[3]+".png"); p.close()
