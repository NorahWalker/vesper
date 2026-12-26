import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import sys,time,numpy as np; from cdp import Page; from PIL import Image; from vesper import demo; from vesper.games import play as P
class L:
    def __init__(s,*a): pass
    start=stop=lambda s: None
demo.Listener=L; k=sys.argv[1]
p=Page("https://humanbenchmark.com/tests/"+k,int(sys.argv[2])); time.sleep(5)
def at(text):
    r=p.js("(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.innerText.trim().toLowerCase().startsWith(%r)); if(!b) return null; const r=b.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2]})()"%text.lower()); return tuple(map(int,r)) if r else None
g=P.Gamer(p,lambda:None,lambda:0,p.grabber,find_text=lambda a,t: (lambda q: q and (q[0],q[1]-50))(at(t)))
box=(0,50,880,585)
try:
    if k=="aim": r=g.play(P.Spec("targets",box,start=(504,318) if 0 else (505,318),seconds=30,count=30))
    if k=="sequence": r=g.play(P.Spec("sequence",box,start=at("Start"),count=5))
    if k=="chimp": r=g.play(P.Spec("numbers",box,start=at("Start"),button="Continue",count=8))
    print(k,r)
except P.GameError as e: print("ERR",e)
time.sleep(.6); print(p.js("document.querySelector('main,#root')?.innerText.slice(0,260)")); Image.fromarray(p.shot()).save(OUT+"/hb_"+k+".png"); p.close()
