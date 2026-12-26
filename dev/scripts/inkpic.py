from _here import HERE,OUT
import sys; from PySide6.QtWidgets import QApplication; from PySide6.QtGui import QImage,QPainter,QColor,QLinearGradient; from vesper.ink import Ink; from vesper import glass
app=QApplication([]); k=Ink(); pl=lambda x,y,s=None:(int(x),int(y))
for l in ('t1 text 420 90 "Hello, can you see me?"','t1 red','t1 bigger','t2 text 420 190 "Chào bạn, mình viết được cả tiếng Việt" yellow size 34','a1 arrow 150 330 330 260 cyan size 6','b1 box 60 330 180 120 green','c1 circle 420 380 60 pink size 5','l1 label 640 300 "Luke: 3"','l2 label 760 360 "Anna: 2" gold size 30','s1 list 560 420 "Bolder numbers" "Softer shadow" "Moving second hand"','s1 tick 1 2','p1 path 80 560 120 500 160 560 200 500 240 560 orange size 7','k1 text 380 540 "đen trên nền sáng" black size 30'): k.do(l,pl)
img=QImage(1000,640,QImage.Format_ARGB32); p=QPainter(img); g=QLinearGradient(0,0,1000,640); g.setColorAt(0,QColor("#223")); g.setColorAt(.5,QColor("#8aa")); g.setColorAt(1,QColor("#fff")); p.fillRect(0,0,1000,640,g); p.setRenderHints(QPainter.Antialiasing)
for i in k.items.values(): glass.paint(p,i,0,True)
p.end(); img.save(sys.argv[1]); print(k.told(lambda x,y:f"{x},{y}"))
