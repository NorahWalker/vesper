import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
"""A test window of its own: pretend games that take real clicks and keys, a text box and a button. Commands on stdin, answers on stdout."""
import os,sys,json,threading,time
os.environ["QT_ENABLE_HIGHDPI_SCALING"]="0"
from vesper.win.windows import dpi_aware; dpi_aware()
from PySide6.QtWidgets import *; from PySide6.QtGui import *; from PySide6.QtCore import *
import arcade as A
app=QApplication([]); K={Qt.Key_Left:"left",Qt.Key_Right:"right",Qt.Key_Up:"up",Qt.Key_Down:"down"}
class Board(QWidget):
    world=None; clicks=0; img=None
    def __init__(s): super().__init__(); s.setFixedSize(A.W,A.H); s.setFocusPolicy(Qt.StrongFocus)
    def paintEvent(s,e):
        p=QPainter(s)
        if s.world: im=s.world.draw(time.perf_counter()); d=im.tobytes(); p.drawImage(0,0,QImage(d,im.width,im.height,im.width*3,QImage.Format_RGB888))
    def mousePressEvent(s,e):
        if s.world: s.clicks+=1; s.world.clicked(int(e.position().x()),int(e.position().y()),time.perf_counter())
    mouseDoubleClickEvent=mousePressEvent
    def keyPressEvent(s,e):
        if s.world and e.key() in K: s.world.keys.append(K[e.key()]); s.world.pressed(K[e.key()],time.perf_counter())
w=QWidget(); w.setWindowTitle("Vesper test - 2048"); lay=QVBoxLayout(w); lay.setContentsMargins(0,0,0,0); st=QStackedWidget(); lay.addWidget(st); b=Board(); st.addWidget(b)
pg=QWidget(); l=QVBoxLayout(pg); ed=QPlainTextEdit(); ed.setFont(QFont("Segoe UI",14)); btn=QPushButton("Save note"); btn.pressed_n=0; btn.setFixedHeight(44); l.addWidget(ed); l.addWidget(btn); st.addWidget(pg)
btn.clicked.connect(lambda:setattr(btn,"pressed_n",btn.pressed_n+1))
def make(k):
    return {"2048":lambda:A.Game2048(11,.1,.2),"still":lambda:A.Range(1,seed=4),"moving":lambda:A.Range(3,300,seed=5,decoys=2),"sequence":lambda:A.Sequence(.35,.12,5,5),"numbers":lambda:A.Numbers(25)}[k]()
def report():
    o=b.world; q=b.mapToGlobal(QPoint(0,0)); d={"at":[q.x(),q.y()],"clicks":b.clicks,"text":ed.toPlainText(),"saved":btn.pressed_n,"active":w.isActiveWindow(),"hwnd":int(w.winId())}
    for k in ("hits","misses","wrong","round","lost","next","tiles","keys"):
        if hasattr(o,k): v=getattr(o,k); d[k]=int(v) if isinstance(v,bool) else v
    print(json.dumps(d),flush=True)
class Sig(QObject): cmd=Signal(str)
s=Sig()
def do(c):
    if c=="report": return report()
    if c=="quit": return app.quit()
    if c=="note": st.setCurrentIndex(1); w.setWindowTitle("Vesper test - Note"); ed.setFocus(); return
    st.setCurrentIndex(0); b.world=make(c); b.clicks=0; b.setFocus(); w.setWindowTitle("Vesper test - 2048" if c=="2048" else "Vesper test - "+c)
s.cmd.connect(do); threading.Thread(target=lambda:([s.cmd.emit(x.strip()) for x in sys.stdin],s.cmd.emit("quit")),daemon=True).start()
t=QTimer(); t.setTimerType(Qt.PreciseTimer); t.timeout.connect(b.update); t.start(15); QTimer.singleShot(170000,app.quit)
do("2048"); w.move(520,190); w.show(); w.raise_(); w.activateWindow(); app.exec()
