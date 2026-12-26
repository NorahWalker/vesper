import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import subprocess,sys,json,time,os
S=os.path.dirname(os.path.abspath(__file__)); p=subprocess.Popen([sys.executable,S+"/win.py"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
def cmd(c): p.stdin.write(c+"\n"); p.stdin.flush()
def rep(): cmd("report"); return json.loads(p.stdout.readline())
time.sleep(1.6); r=rep(); print(r)
from vesper.win.windows import dpi_aware; dpi_aware()
from vesper.games.play import find_board,area; from vesper.win import windows
w=next(x for x in windows.list_windows() if x.title.startswith("Vesper test")); print(w); print("board",find_board([(w.hwnd,area(w.rect,w.exe))]))
for c in ("still","moving","sequence","numbers","note"): cmd(c); time.sleep(.25); print(c,rep())
cmd("quit"); print("closed",p.wait(5))
