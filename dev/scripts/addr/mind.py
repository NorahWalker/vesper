import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import sys; which,part,of=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); sys.argv=["x",f"addr{which}{part}",""]
S0=HERE
src=open(S0+"/dry.py",encoding="utf-8").read(); exec(src[:src.index("async def main():")],globals())
sys.path.insert(0,S0+"/addr"); import sets; from vesper import addressed
S=getattr(sets,which)[part::of]
async def main():
    await H.brain.start(); await H.brain.warm_up(); H.ready=True; res=[]
    H.spawn=lambda c:jobs.append(asyncio.ensure_future(c)); jobs=[]
    from vesper.voice.ears import Heard
    for t,me,q,last in S:
        steps.clear(); spoken.clear(); jobs.clear(); H.overheard.clear(); H.did=""; H.last_reply=last; H.last_said="…"; H.replied_at=time.perf_counter()-q if last or q<9000 else 0.0; n=len(H.brain.recent)
        H._look_early(); await asyncio.sleep(.3); t0=time.perf_counter(); H.heard(Heard(t,"vi",2.0,0.05,False,"",[],(time.monotonic()-2,time.monotonic())) if 1 else None)
        if jobs: await asyncio.wait_for(asyncio.gather(*jobs),40)
        e=time.perf_counter()-t0; took=bool(steps or spoken); said="".join(x[1] for x in spoken).strip()
        ok=took==bool(me); res.append((ok,me,e)); print(("ok   " if ok else "WRONG"),"for her" if me else "not   ",f"{e:4.1f}s",t,"->",(" | ".join(s for _,s in steps)[:70]+" "+repr(said[:90])) if took else "(quiet)",flush=True)
    print("RESULT",which,sum(r[0] for r in res),"of",len(res)); await H.brain.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop); threading.Timer(78,lambda:(print("TIME",flush=True),os._exit(1))).start(); H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
