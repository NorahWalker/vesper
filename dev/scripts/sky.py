from _here import HERE,OUT
import sys; which=sys.argv[1]; sys.argv=["x","sky"+which,""]; S0=HERE
src=open(S0+"/dry.py",encoding="utf-8").read(); exec(src[:src.index("async def main():")].replace("elem","elem"),globals())
from vesper.acts import BadStep; from vesper.ink import BadInk
def one(s,v,said):
    steps.append((time.perf_counter(),s.line)); H.actor.hit="button"
    if s.verb=="ink":
        try: H.ink.do(s.text,lambda x,y,n: H.actor._screen(v,(x,y,n) if n else (x,y)),v.scale if v else 1)
        except BadInk as e: print("   BAD INK",e); raise BadStep(str(e))
    return ""
H.actor._one=one; games=[]; H.game_play=lambda spec: games.append(spec); H.ears.on=True
f0=H.follow
async def said(t,called=False):
    from vesper.voice.ears import Heard
    jobs=[]; H.spawn=lambda c: jobs.append(asyncio.ensure_future(c)); steps.clear(); spoken.clear(); t0=time.perf_counter()
    H.heard(Heard(t,"vi",2.0,0.05,False,"",[],(time.monotonic()-2,time.monotonic())))
    if jobs: await asyncio.wait_for(asyncio.gather(*jobs),45)
    print(f">> {t}\n   {time.perf_counter()-t0:.2f}s steps: {' | '.join(s for _,s in steps) or '-'}\n   says: {''.join(x[1] for x in spoken).strip()!r}",flush=True)
async def main():
    await H.brain.start(); await H.brain.warm_up(); H.ready=True
    J={"1":["Vesper, write hello on my screen","write that in red","way bigger","get rid of that","ghi nhãn tên từng clip lên trên hình của nó trong khung project cho tôi xem"],
       "2":["Vesper play 2048 as fast as you can","bấm phím mũi tên phải mỗi giây một lần, năm lần","khi nào cửa sổ export biến mất thì bấm phím cách ngay lập tức nhé"],
       "3":["Vesper, nghe tụi tôi nói chuyện rồi vẽ sơ đồ những gì tụi tôi nói lên màn hình nhé","ừ thì khách vào web trước, rồi họ bấm nút mua","xong rồi thì nó gửi qua cổng thanh toán, ê mà trưa ăn gì mày","thanh toán xong thì gửi mail cho khách","Vesper, dừng theo dõi đi"],
       "4":["Vesper, đưa ra ba ý để làm cái sequence này gọn hơn, ghi lên màn hình bên phải thôi, chưa cần làm","làm ý đầu tiên đi rồi đánh dấu xong","go ten seconds further","I don't like that, go back"]}[which]
    for t in J:
        await said(t)
        if which=="3" and H.following: await asyncio.sleep(.2)
    print("INK:",H.ink.told(lambda x,y:f"{x},{y}")); print("GAMES",games,"JOBS",[(j["title"],j["status"]) for j in H.jobs.items.values()]); await H.brain.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop); threading.Timer(80,lambda:(print("TIME"),sys.stdout.flush(),os._exit(1))).start(); H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
