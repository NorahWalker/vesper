from _here import HERE,OUT
import sys; k=sys.argv[1]; sys.argv=["x","pm"+k,""]; S0=HERE
src=open(S0+"/dry.py",encoding="utf-8").read(); exec(src[:src.index("async def main():")],globals())
import vesper.agy as A; old=A.Agy._asked; seen=[]
async def asked(self,m):
    c=m.get("params",{}).get("toolCall",{}); a=c.get("rawInput") or c.get("args") or {}; seen.append((c.get("name"),c.get("title"),{x:(str(v)[:60]) for x,v in a.items()} if isinstance(a,dict) else a, m.get("params",{}).get("options",[{}])[0].get("name"))); return await old(self,m)
A.Agy._asked=asked
async def main():
    t=time.time(); n=0; await H.brain.start(); await H.brain.warm_up(); H.ready=True; r=[]
    while time.time()-t<44:
        n+=1; calls=H.brain.tools_used; a=len(seen); await q("Vesper, list what you are watching for, look it up with your jobs tool even if you think you know"); r.append((H.brain.tools_used-calls,seen[a:])); await H.brain._new_session()
    print("TURNS",n,"tool calls",[x for x,_ in r],"asked:",[s for _,s in r if s]); await H.brain.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop); threading.Timer(62,lambda:(print("TIME",seen),sys.stdout.flush(),os._exit(1))).start(); H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
