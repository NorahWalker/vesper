from _here import HERE,OUT
import sys,os,time,threading,subprocess,ctypes
S,part=OUT,sys.argv[1]; os.environ["VESPER_DATA"]=f"{S}/e2e_{part}"; os.environ.setdefault("HF_HUB_OFFLINE","1")
from pathlib import Path
from vesper.win.windows import dpi_aware; dpi_aware()
import logging; Path(os.environ["VESPER_DATA"]).mkdir(exist_ok=True)
logging.basicConfig(level=20,format="%(relativeCreated)6d %(name)s %(message)s",handlers=[logging.FileHandler(f"{S}/e2e_{part}.log","w","utf-8")])
for n in("httpx","httpx2","vieneu","Vieneu","faster_whisper","comtypes"): logging.getLogger(n).setLevel(30)
from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QTimer
from vesper.config import Store; from vesper.app import Host; from vesper.ui import Bridge,Ui; from vesper.win import windows,inputs; import vesper.acts as acts
import numpy as np, soxr
def idle():
    class L(ctypes.Structure): _fields_=[("s",ctypes.c_uint),("t",ctypes.c_uint)]
    l=L(8,0); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(l)); return (ctypes.windll.kernel32.GetTickCount()-l.t)/1000
P=lambda *a:(print(*a,flush=True))
app=QApplication([]); app.setQuitOnLastWindowClosed(False); st=Store(); st.update({"voice_volume":0.0,"chimes":False},by_user=True)
b=Bridge(); h=Host(st,b); states=[]; b.state.connect(lambda s:states.append((time.perf_counter(),s))); ui=None if part in ('quiet','local','sky') else Ui(h,b); h.ears.open=h.ears.close=lambda:None
def say(text):
    from vesper.voice import tts
    a=np.concatenate(list(h.voice.synth(text))) if False else None
def audio(text):
    v=st.settings.voice_volume; h.store.settings.voice_volume=1.0; x=np.concatenate(list(h.voice.synth(text))); h.store.settings.voice_volume=v
    from vesper.voice.tts import RATE; return soxr.resample(x,RATE,16000).astype(np.float32)*.6
def speak(text):
    x=np.concatenate([np.zeros(8000,np.float32),A[text],np.zeros(16000*2,np.float32)])+np.random.default_rng(0).normal(0,4e-4,40000+len(A[text])).astype(np.float32)
    end=0
    t=time.perf_counter()
    for i in range(0,len(x)-320,320):
        h.ears.on_audio(x[i:i+320]); d=t+(i+320)/16000-time.perf_counter()
        if d>0: time.sleep(d)
        if not end and i>8000+len(A[text]): end=time.perf_counter()
    return end
def settle(limit):
    e=time.time()+limit; time.sleep(.5)
    while time.time()<e and (h.brain.busy or h.voice.busy): time.sleep(.1)
def tap(vk,*extra):
    k=ctypes.windll.user32.keybd_event
    k(vk,0,1,0); [k(x,0,0,0) for x in extra]; time.sleep(.08); [k(x,0,2,0) for x in extra]; k(vk,0,3,0); time.sleep(.15)
def window(kind):
    if idle()<6: P("BUSY USER: stopped before touching anything"); h.quit(); time.sleep(.3); os._exit(3)
    p=subprocess.Popen([sys.executable,HERE+"/win.py",kind,f"{S}/win_{kind}.txt"]); time.sleep(1.6)
    w=next((w for w in windows.list_windows() if w.pid==p.pid or ("Reader" in w.title or "cart.py" in w.title)),None); windows.focus(w.hwnd); time.sleep(.3); return p,w
def ask(text,limit=45,voice=True):
    h.voice.first_audio_at=None; n=len(states)
    if voice: t=speak(text)
    else: t=time.perf_counter(); h.typed(text)
    settle(limit); f=h.voice.first_audio_at
    P(f">> {text}\n<< {h.last_reply!r}\n   first sound {f-t:.2f}s after the last word, done {time.perf_counter()-t:.1f}s; states {[s for _,s in states[n:]]}" if f else f">> {text}\n<< {h.last_reply!r} no sound {[s for _,s in states[n:]]}")
def main():
    t=time.time()
    while not h.ready and time.time()-t<60: time.sleep(.1)
    P("ready %.1fs"%(time.time()-t),"problem" if any(s=="problem" for _,s in states) else "fine","user idle %.0fs"%idle())
    try: exec(PARTS[part],globals())
    except Exception as e: import traceback; P(traceback.format_exc())
    h.quit(); time.sleep(.5); sys.stdout.flush(); os._exit(0)
A={}
def blind():
    from PIL import Image
    from vesper.win.screen import View
    look=h.eyes.look
    def fake(*a,**k):
        v=look(*a,**k); v.image=Image.open(HERE+"/u_panel1.png").convert("RGB").resize(v.image.size); v.elements=[]; v.window=None; v.others=[]; v.words=None; return v
    h.eyes.look=fake
def local():
    from vesper.win.screen import Element; from types import SimpleNamespace as N; import vesper.app as M
    look=h.eyes.look
    def fake(*a,**k):
        v=look(*a,**k); v.elements=[Element(i+1,"button",n,(100+i*60,50,150+i*60,70)) for i,n in enumerate(("File","Edit","Import","Export","Cancel"))]; v.window=N(hwnd=1,pid=1,exe="x.exe",title="X",rect=(0,0,1920,1080)); return v
    h.eyes.look=fake; did=[]; h.actor._open=lambda p:did.append((time.perf_counter(),"OPEN "+p)) or "ok"; h.actor._one=lambda s,v,said:did.append((time.perf_counter(),"DID "+s.line+" "+str(s.element or ""))) or ""
    h.hands.begin=lambda:None; h.hands.press=lambda k,n=1:did.append((time.perf_counter(),f"PRESS {k} x{n}")); h.hands.scroll=lambda *a,**k:did.append((time.perf_counter(),f"SCROLL {a}")); h.actor._front=lambda:N(hwnd=1,pid=1,exe="x.exe",title="X")
    M.windows.focus=lambda hw:False; return did
PARTS={"sky":r"""
blind(); real_begin=h.hands.begin; did=local(); h.hands.begin=real_begin; games=[]; h.game_play=lambda spec: games.append(spec); P("ears:",bool(h.hearing.wide),bool(h.hearing.viet),"natural voice",bool(h.voice.natural),"MB free",__import__("vesper.voice.engine",fromlist=["x"]).free_mb())
from types import SimpleNamespace as N; import vesper.app as M; title=["Inbox"]; M.windows.foreground=lambda:N(hwnd=1,pid=1,exe="chrome.exe",title=title[0],rect=(0,0,1920,1080),minimized=False)
h.actor._one=(lambda old:lambda s,v,said:(h.ink.do(s.text,lambda x,y,n=None:(int(x),int(y)),1),did.append((time.perf_counter(),"INK "+s.text)))[0] or "" if s.verb=="ink" else old(s,v,said))(h.actor._one)
Q=(("2048","Left, down, left."),("Inbox","Vesper, write hello on my screen."),("Inbox","Make it red."),("Inbox","Way bigger."),("Inbox","Vesper, take dictation."),("Inbox","Good morning everyone."),("Inbox","That's it."),("Inbox","Play 2048 as fast as you can."))
G=("Vesper, write a short thank you note","to Lan, for the birthday cake.")
for _,q in Q: A[q]=audio(q)
A["split"]=np.concatenate([audio(G[0]),np.zeros(int(16000*.55),np.float32),audio(G[1])])
h.mic(True); heard=[]; real=h.heard; h.ears.on_heard=lambda x:(heard.append(x),real(x))
for w,q in Q:
    title[0]=w; did.clear(); heard.clear(); h.voice.first_audio_at=None; n=len(h.brain.recent); speak(q); e=time.time()+10
    while time.time()<e and (h.occupied or h.voice.busy or not heard): time.sleep(.03)
    x=heard[-1] if heard else None; end=(x.span[1]-time.monotonic()+time.perf_counter()) if x else 0
    P(f">> [{w}] {q}\n   heard {[y.text for y in heard]}"); P("   "+(" | ".join(f"{v} at {a-end:.2f}s" for a,v in did[:8]) or "no step"),"| first sound",round(h.voice.first_audio_at-end,2) if h.voice.first_audio_at else None,"| to the mind",[r[0][:90] for r in list(h.brain.recent)[n:]],"| says",repr(h.last_reply[:80]),"| ink",[(i.texts,i.colour) for i in h.ink.items.values()])
h.mic(False)
""","local":r'''
blind(); did=local(); P("ears:",bool(h.hearing.wide),bool(h.hearing.viet),"natural voice",bool(h.voice.natural),"MB free",__import__("vesper.voice.engine",fromlist=["x"]).free_mb())
Q=("Open the another create project.","Click on Export.","Press control S.","Scroll down.","Vesper, hide from my screen.","Can you open up Chrome for me?","Vesper, what is seventeen times six?","Write a short thank you note to Lan.")
for q in Q: A[q]=audio(q)
h.mic(True); heard=[]; real=h.heard; h.ears.on_heard=lambda x:(heard.append(x),real(x))
for q in Q:
    did.clear(); heard.clear(); h.voice.first_audio_at=None; t0=speak(q)-0; e=time.time()+9
    while time.time()<e and (h.occupied or h.voice.busy or not heard): time.sleep(.03)
    x=heard[0] if heard else None; end=(x.span[1]-time.monotonic()+time.perf_counter()) if x else 0
    P(f">> {q}\n   heard {x.text!r} other {x.other!r}; text {time.perf_counter()*0+x.took:.2f}s after the sentence was closed" if x else f">> {q} NOT HEARD")
    P("   "+(" | ".join(f"{w} at {a-end:.2f}s" for a,w in did[:8]) or "no step"),"| first sound",round(h.voice.first_audio_at-end,2) if h.voice.first_audio_at else None,"| says",repr(h.last_reply[:80]),"| hidden",h.hidden)
h.mic(False)
''',"demo":'''
blind()
from vesper import demo as D
from vesper.win import windows as W, inputs as I
I._send=lambda i:P('   (blocked an input)')
W.foreground=lambda:W.Win(0,'Minecraft','minecraft.exe',1,(0,0,800,600),False) if False else type('X',(),dict(hwnd=0,title='Minecraft',exe='minecraft.exe',pid=1,rect=(0,0,800,600),minimized=False))()
class R:
    on=False
    def start(s): s.on=True
    def stop(s):
        s.on=False; return D.Demo([[0.1,"down","left",0,150,150,0],[0.2,"up","left",0,150,150,0],[0.5,"key",87,17,0,0,0],[2.5,"key",87,17|1<<16,0,0,0]],[{"hwnd":0,"exe":"minecraft.exe","title":"Minecraft","rect":[100,100,500,400]}],{"0":"tree"})
class Pl:
    def play(s,d,times,speed,on_round,more): P("   PLAY",repr(d.name),"times",times,"speed",speed); on_round(1); time.sleep(.6); return times
h.recorder,h.player=R(),Pl()
def ty(q):
    n=len(states); h.typed(q); settle(25); time.sleep(.2); P(">>",q,"|",repr(h.last_reply),"| watching",h.recorder.on,"|",[s for _,s in states[n:]])
ty("nhìn tôi thao tác rồi lát nữa thực hiện theo"); ty("xong rồi"); ty("lưu lại là farm gỗ"); ty("làm farm gỗ 3 lần, nhanh gấp đôi"); ty("làm lại 5 lần"); ty("watch me, then do it twice"); ty("that's it"); ty("nãy tôi làm gì vậy?")
''',"quiet":'''
blind()
Q=("What is seventeen times six?","Tell me a story about the sea, around ten sentences.","And after that, what is the capital of Australia?","Stop.")
for q in Q: A[q]=audio(q)
h.mic(True); P("mic on",h.ears.on,"natural voice",bool(h.voice.natural))
ask(Q[0],15)
speak(Q[1]); e=time.time()+15
while time.time()<e and not h.voice.player.playing: time.sleep(.02)
P("telling a story, speaking:",h.voice.player.playing); th=threading.Thread(target=speak,args=(Q[2],)); th.start(); th.join(); time.sleep(.3)
P("after the second request: still speaking",h.voice.busy,"working",h.working,"waiting",[a.text for a in h.todo]); 
e=time.time()+45
while time.time()<e and (h.occupied or h.voice.busy): time.sleep(.1)
P("asked the mind:",[r[0][:60] for r in h.brain.recent],"last reply",repr(h.last_reply))
speak(Q[1]); e=time.time()+15
while time.time()<e and not h.voice.player.playing: time.sleep(.02)
time.sleep(1); h.voice.lately+=" stop"; t=speak(Q[3]); P("after Stop over her: speaking",h.voice.busy,"thinking",h.brain.busy)
h.mic(False)
''',"words":'''
blind()
for q in ("Thủ đô của Úc là thành phố nào?","hôm nay mệt quá, edit từ sáng tới giờ","thôi kệ, làm tiếp vậy","nói tiếng Việt đi","render xong rồi mà bị lệch tiếng, chán ghê","cảm ơn nhé","who made you?","bạn thấy tôi nên ngủ hay làm nốt?"): ask(q,20,False)
''',"voice":'''
for q in ("Hạn chót của em là thứ mấy tuần này nếu hôm nay là thứ sáu và còn ba ngày nữa?","Kể chị nghe một câu chuyện dài về biển đi","Dừng lại"): t=time.perf_counter(); A[q]=audio(q); P("synth %.1fs for %.1fs of speech"%(time.perf_counter()-t,len(A[q])/16000))
P("idle %.0f held"%idle(),[v for v in [1,2,4,*range(8,0xDF)] if inputs.key_down(v)]); tap(0xA3); P("tap on ->",h.ears.on); tap(0xA3,0x87); P("RCtrl+F24 ->",h.ears.on,"(must stay True)")
q=list(A); ask(q[0])
th=threading.Thread(target=speak,args=(q[1],)); th.start(); th.join(); e=time.time()+12
while time.time()<e and not h.voice.player.playing: time.sleep(.02)
P("telling a story, speaking:",h.voice.player.playing); time.sleep(1); t=speak(q[2]); time.sleep(.6); P("after 'Dừng lại' over her: speaking",h.voice.busy,"thinking",h.brain.busy)
tap(0xA3); P("tap off ->",h.ears.on); speak(q[0]); time.sleep(.5); P("mic off, spoke: busy",h.brain.busy)
''',"doc":'''
q="Trong tài liệu đang mở, giao trễ thì bị phạt bao nhiêu?"; A[q]=audio(q); h.ears.on=True
p,w=window("doc"); ask(q)
shots,end=h.actor.scroll_through(4); P("scroll_through",len(shots),[s.size for s in shots],"end",end); windows.focus(w.hwnd)
h.typed("cuộn xuống"); time.sleep(.6); P("scroll now",open(f"{S}/win_doc.txt",encoding="utf-8").read()[-12:]); p.kill()
''',"code":'''
p,w=window("code"); ask("Sửa lỗi code trong file đang mở giúp em, không cần chạy thử",75,False); s=open(f"{S}/win_code.txt",encoding="utf-8").read(); P(s); p.kill()
'''}
h.start(); threading.Thread(target=main,daemon=True).start(); QTimer.singleShot(115000,lambda:(P("TIMEOUT"),os._exit(1))); app.exec()
