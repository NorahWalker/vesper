from _here import HERE,OUT
import os,sys,asyncio,time; S=OUT; os.environ["VESPER_DATA"]=S+"/uih"; os.makedirs(S+"/uih",exist_ok=True)
from vesper.win.windows import dpi_aware; dpi_aware()
from PySide6.QtWidgets import QApplication; from vesper.config import Store; from vesper.app import Host; from vesper.ui import Bridge,Ui
app=QApplication([]); b=Bridge(); h=Host(Store(),b); u=Ui(h,b); said=[]; h.voice.feed=h.voice.say=lambda t:said.append(t); h.voice.flush=lambda:None
def spin(s):
    e=time.time()+s
    while time.time()<e: app.processEvents(); time.sleep(.01)
def show(what): spin(.7); print(f"{what:42} orb {u.orb_window.isVisible()} caption {u.caption.isVisible()} hidden {h.hidden} said {said}"); said.clear()
h.ears.on=True; b.state.emit("idle"); show("start, mic on")
async def say(t): await h.handle(t,"vi")
for t in ("Vesper, hide from my screen","ẩn đi Vesper"):
    asyncio.run(say(t)); show(t); b.state.emit("thinking"); b.state.emit("speaking"); b.caption.emit("Saved.",True) if hasattr(b,"caption") else None; show("  works while hidden")
    from vesper import instant; print("   called:",[ (q,instant.shows(q) if hasattr(instant,"shows") else None) for q in ("Vesper",)]); asyncio.run(say("Vesper ơi")); b.state.emit("idle"); show("Vesper ơi")
h.toggle_hidden(); show("menu: hide"); b.state.emit("problem"); show("a problem while hidden"); h.toggle_hidden(); show("menu: show"); sys.stdout.flush(); os._exit(0)
