from _here import HERE,OUT
import sys; k=sys.argv[1]; sys.argv=["x","wt"+k,""]; S0=HERE
src=open(S0+"/dry.py",encoding="utf-8").read(); exec(src[:src.index("async def main():")],globals())
def one(s,v,said): steps.append((time.perf_counter(),s.line)); return ""
H.actor._one=one; at=[]
async def main():
    await H.brain.start(); await H.brain.warm_up(); H.ready=True; H.ears.on=True; state["dialog"]="x"
    await H.handle("khi nào cửa sổ Export Settings biến mất thì bấm phím cách ngay lập tức nhé" if k!="c" else "as soon as the Export Settings window is gone, press space","vi","",[])
    print("jobs",[(j["title"],j["status"],j.get("acts")) for j in H.jobs.items.values()],"says",repr("".join(x[1] for x in spoken))); await asyncio.sleep(3.3 if k=="a" else 2.6); print("steps before",[s for _,s in steps]); steps.clear()
    if k=="b": H.stop_all(); await asyncio.sleep(.3)
    state["dialog"]=""; t=time.perf_counter(); 
    while not steps and time.perf_counter()-t<14: await asyncio.sleep(.02)
    print("after it vanished:",[(round(a-t,2),s) for a,s in steps],"jobs",[j["status"] for j in H.jobs.items.values()]); await asyncio.sleep(5 if steps else 0); print("says",repr("".join(x[1] for x in spoken))[-160:]); await H.brain.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop); threading.Timer(60,lambda:(print("TIME"),sys.stdout.flush(),os._exit(1))).start(); H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
