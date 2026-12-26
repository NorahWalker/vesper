import os,sys; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from _here import HERE,OUT
import sys; from sets import DEV,HELD; from emma import addressed as A, instant as I
for nm,S in (("dev",DEV),("held out",HELD)):
    c={}
    for t,me,q,last in S:
        v,why=A.judge(t,A.calls(t),A.Heard(q,last.endswith("?"),bool(I.match(t) or I.project(t) or I.target(t)))); k=("right" if (v=="emma")==bool(me) else "WRONG") if v!="unsure" else "unsure"; c[k]=c.get(k,0)+1
        if k=="WRONG": print("  wrong:",t,v,why)
    print(nm,c)
for t in ("Nhìn vào icon này đi emma, có thấy chúng không","Emma ơi","con Emma này hay ghê","tôi đang nói về Emma đó","mở cái đó giùm Emma","Emma nó bị lag rồi mày ơi","hỏi Emma đi","is Emma listening","Emma, is this right"): print(A.calls(t),t)
