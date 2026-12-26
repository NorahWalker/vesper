from _here import HERE,OUT
import sys,time,ctypes; from vesper.win.windows import dpi_aware; from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QTimer; from ctypes import wintypes as w
app=QApplication([]); from vesper import glass; from vesper.ink import Ink; g=glass.Glass(); k=Ink(g.put); u=ctypes.windll.user32; import mss
mons=[(m["left"],m["top"],m["width"],m["height"]) for m in mss.mss().monitors[1:]]; print("screens",mons,"front before",u.GetForegroundWindow())
k.do('t label 60 60 "·" size 10',lambda x,y,s=None:(mons[0][0]+int(x),mons[0][1]+int(y))); k.do('u label 60 60 "·" size 10',lambda x,y,s=None:(mons[-1][0]+int(x),mons[-1][1]+int(y)))
def look():
    for p in g.panes:
        r=w.RECT(); u.GetWindowRect(ctypes.c_void_p(int(p.winId())),ctypes.byref(r)); a=w.DWORD(); u.GetWindowDisplayAffinity(ctypes.c_void_p(int(p.winId())),ctypes.byref(a)); ex=u.GetWindowLongW(ctypes.c_void_p(int(p.winId())),-20)
        t=time.perf_counter(); im=p.grab().toImage(); print(p.isVisible(),(r.left,r.top,r.right-r.left,r.bottom-r.top),"wanted",p.rect_,"hidden from capture",a.value==0x11,"click-through",bool(ex&0x20),"topmost",bool(ex&8),"paint %.0f ms"%((time.perf_counter()-t)*1000))
    print("front after",u.GetForegroundWindow()); k.clear(); print("gone",[p.isVisible() for p in g.panes]); app.quit()
QTimer.singleShot(350,look); app.exec()
