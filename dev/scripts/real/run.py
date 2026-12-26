import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
"""Vesper, whole, with real eyes and hands, in the test window only. No microphone; no sound. The mind sees only the test window."""
import os,sys,time,json,threading,subprocess,ctypes,logging,queue
S=os.path.dirname(os.path.abspath(__file__)); os.environ["VESPER_DATA"]=OUT+"/real"; os.environ.setdefault("HF_HUB_OFFLINE","1"); os.makedirs(OUT+"/real",exist_ok=True)
from vesper.win.windows import dpi_aware; dpi_aware()
logging.basicConfig(level=20,format="%(relativeCreated)6d %(name)s %(message)s",handlers=[logging.FileHandler(OUT+"/real.log","w","utf-8")])
for n in("httpx","httpx2","faster_whisper","comtypes"): logging.getLogger(n).setLevel(30)
from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QTimer; from PIL import Image
from vesper.config import Store; from vesper.app import Host; from vesper.ui import Bridge,Ui; from vesper.win import windows,inputs
ONLY=sys.argv[1].split(",") if len(sys.argv)>1 else ["2048","keys","still","moving","sequence","numbers","button","dictate","ink"]
P=lambda *a:print(*a,flush=True); t00=time.time()
def idle():
    class L(ctypes.Structure): _fields_=[("s",ctypes.c_uint),("t",ctypes.c_uint)]
    l=L(8,0); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(l)); return (ctypes.windll.kernel32.GetTickCount()-l.t)/1000
app=QApplication([]); app.setQuitOnLastWindowClosed(False); st=Store(); st.update({"voice_volume":0.0,"chimes":False},by_user=True)
b=Bridge(); h=Host(st,b); ui=Ui(h,b); h.ears.open=h.ears.close=lambda:None
win=None; hwnd=0
def cmd(c): win.stdin.write(c+"\n"); win.stdin.flush()
def rep(): cmd("report"); return json.loads(win.stdout.readline())
look0=h.eyes.look
def look(*a,**k):  # nothing but the test window leaves this PC
    v=look0(*a,**k); r=v.window.rect if v.window else None
    if not v.window or v.window.hwnd!=hwnd:
        v.image=Image.new("RGB",v.image.size); v.full=Image.new("RGB",v.full.size) if v.full else None; v.others=[]; v.elements=[]; v.words=None; return v
    im=Image.new("RGB",v.image.size); s=v.scale; box=[max(0,round((r[0]-v.origin[0])/s)),max(0,round((r[1]-v.origin[1])/s)),round((r[2]-v.origin[0])/s),round((r[3]-v.origin[1])/s)]
    im.paste(v.image.crop(box),box[:2]); v.image=im; v.others=[]; v.words=None
    if getattr(v,"full",None) is not None: f=Image.new("RGB",v.full.size); q=(r[0]-v.origin[0],r[1]-v.origin[1],r[2]-v.origin[0],r[3]-v.origin[1]); f.paste(v.full.crop(q),q[:2]); v.full=f
    return v
h.eyes.look=look
class Off(Exception): pass
def ok():
    if h.gamer.taken or h.last_reply=="Okay, it's all yours.": raise Off("the user moved the mouse: stopped")
    f=windows.foreground()
    if not f or f.hwnd!=hwnd:
        windows.focus(hwnd); time.sleep(.25); f=windows.foreground()
        if not f or f.hwnd!=hwnd: raise Off(f"the test window is not in front ({f.exe if f else None})")
def quiet(limit):
    e=time.time()+limit; time.sleep(.12)
    while time.time()<e and h.occupied: time.sleep(.02)
    return time.time()<e
def play(spec,limit): h.loop.call_soon_threadsafe(lambda:(h.game_play(spec),h.spawn(h._work()))); return quiet(limit)
def box(r): x,y=r["at"]; return (x,y,x+800,y+600)
def stage(k):
    global hwnd
    ok(); t=time.perf_counter()
    if k=="2048":
        cmd("2048"); time.sleep(.3); h.typed("chơi 2048 nhanh đi"); time.sleep(8); n1=len(rep()["keys"]); h.typed("dừng"); quiet(3); r=rep(); time.sleep(.6); r2=rep(); P(f"2048: {len(r['keys'])} moves in 8 s, biggest {max(r['tiles'])}; after 'dừng' {len(r2['keys'])-n1} more moves")
    elif k=="keys":
        cmd("2048"); time.sleep(.3); a=len(rep()["keys"]); h.typed("left, down, left"); quiet(4); time.sleep(.1); r=rep(); P("called-out keys:",r["keys"][a:],"%.2fs"%(time.perf_counter()-t-.3))
    elif k in ("still","moving"):
        cmd(k); time.sleep(.3); r=rep(); fine=play(dict(game="targets",box=box(r),colour="red",avoid="green",seconds=4),8); r=rep(); P(f"{k} targets: {r['hits']} hits, {r['misses']} misses, {r['wrong']} on the wrong colour, in 4 s; window saw {r['clicks']} clicks")
    elif k=="sequence":
        cmd(k); time.sleep(.15); r=rep(); play(dict(game="sequence",box=box(r),count=5),25); r=rep(); P(f"sequence: {r['round']} of 5 rounds, lost {bool(r['lost'])}, {time.perf_counter()-t:.1f}s")
    elif k=="numbers":
        cmd(k); time.sleep(.3); r=rep(); play(dict(game="numbers",box=box(r)),12); r=rep(); P(f"numbers: {r['next']-1} of 25, {r['wrong']} wrong, {time.perf_counter()-t:.1f}s")
    elif k=="button":
        cmd("note"); time.sleep(.4); t=time.perf_counter(); h.typed("click Save note"); e=time.time()+8
        while time.time()<e and not rep()["saved"]: time.sleep(.02)
        P(f"button: pressed {rep()['saved']} time(s) after {time.perf_counter()-t:.2f}s"); quiet(5)
    elif k=="dictate":
        cmd("note"); time.sleep(.3); h.typed("gõ theo lời tôi nhé"); quiet(4)
        for s in ("Good morning everyone.","Chào cả nhà, hôm nay mình thử Vesper."): h.typed(s); quiet(4); time.sleep(.15)
        h.typed("that's it"); quiet(4); P("dictation:",repr(rep()["text"]),"still on:",h.dictating)
    elif k=="ink":
        cmd("note"); time.sleep(.3); h.typed("Vesper, write hello on my screen, right above the Save note button"); quiet(15); a=time.perf_counter()-t; time.sleep(.5)
        pan=[(p.isVisible(),p.rect_,len(p.items)) for p in ui.glass.panes]; P(f"ink after {a:.1f}s:",h.ink.told(lambda x,y:f"{x},{y}"),"| windows",pan,"| says",repr(h.last_reply))
        for s in ("make it red","way bigger"): u=time.perf_counter(); h.typed(s); quiet(5); time.sleep(.9); i=list(h.ink.items.values()); P("  ",s,"->",[(x.colour,x.size) for x in i])
        h.typed("get rid of that"); quiet(5); time.sleep(.3); P("   gone:",not h.ink.items,[p.isVisible() for p in ui.glass.panes])
def main():
    global win,hwnd
    try:
        e=time.time()+60
        while not h.ready and time.time()<e: time.sleep(.1)
        P("Vesper ready after %.0fs"%(time.time()-t00)); b.caption.emit("Hands off for a minute, please. I'm testing myself.",True); e=time.time()+30
        while idle()<2.5:
            if time.time()>e: raise Off("the mouse or keyboard was in use for 30 s: nothing was touched")
            time.sleep(.1)
        win=subprocess.Popen([sys.executable,S+"/win.py"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); time.sleep(1.5); hwnd=rep()["hwnd"]; t0=time.time()
        for k in ONLY:
            try: stage(k)
            except Off: raise
            except Exception as x: import traceback; P(k,"FAILED",traceback.format_exc()[-500:])
        ok(); P("hands were used for %.0fs"%(time.time()-t0))
    except Off as x: P("ENDED:",x)
    finally:
        h.stop_all(); h.hands.release_all()
        if win:
            try: cmd("quit"); win.wait(3)
            except Exception: win.kill()
        h.quit(); time.sleep(.6); sys.stdout.flush(); os._exit(0)
h.start(); threading.Thread(target=main,daemon=True).start(); QTimer.singleShot(112000,lambda:(P("TIMEOUT"),h.stop_all(),h.hands.release_all(),win and win.kill(),h.quit(),os._exit(1))); app.exec()
