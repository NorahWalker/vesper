from _here import HERE,OUT
import sys,os,time,threading,asyncio,logging
S=OUT; PART=sys.argv[1]; os.environ["VESPER_DATA"]=S+"/dry_"+PART; from pathlib import Path; Path(S+"/dry_"+PART).mkdir(exist_ok=True)
from vesper.win.windows import dpi_aware; dpi_aware()
logging.basicConfig(level=20,format="%(relativeCreated)6d %(name)s %(message)s",filename=S+f"/dry_{PART}.log",filemode="w",encoding="utf-8")
for n in("httpx","httpx2","comtypes"): logging.getLogger(n).setLevel(30)
from PIL import Image,ImageDraw,ImageFont; from types import SimpleNamespace as N
from vesper.config import Store; from vesper.app import Host; import vesper.app as app, vesper.acts as acts, vesper.prompt as prompt; from vesper.win.screen import View,Element,MAX_EDGE,OTHER_EDGE; from vesper.win.windows import Win; from vesper.win import pointer as pt, windows as W
f=lambda s:ImageFont.truetype("segoeui.ttf",s)
def premiere(dialog=""):
    i=Image.new("RGB",(1920,1080),(29,29,29)); d=ImageDraw.Draw(i); T=lambda x,y,t,s=14,c=(200,200,200):d.text((x,y),t,fill=c,font=f(s))
    for k,m in enumerate("File Edit Clip Sequence Markers Graphics View Window Help".split()): T(12+k*78,6,m)
    T(700,34,"Import      Edit      Export",16); d.rectangle((1780,30,1890,58),fill=(40,90,200)); T(1800,34,"Quick Export",13,(255,)*3)
    d.rectangle((0,620,620,1080),outline=(70,)*3); T(12,628,"Project: another create",13)
    for k,(n,c) in enumerate((("Glow.png",(250,200,60)),("beat.mp3",(60,160,90)),("intro.mp4",(80,110,190)),("outro.mp4",(150,70,150)))):
        x=30+k*145; d.rectangle((x,680,x+120,760),fill=c); T(x+14,768,n,13)
        if k==0: d.ellipse((x+35,695,x+85,745),fill=(255,250,200))
    d.rectangle((630,620,1920,1080),outline=(70,)*3); T(640,628,"Sequence 01",13); T(640,660,"00:00:12:08",18,(90,150,255))
    for k,n in enumerate(("V2","V1","A1","A2")): y=720+k*80; T(645,y+20,n); d.rectangle((700,y,1910,y+70),outline=(55,)*3)
    d.rectangle((700,800,1200,870),fill=(80,110,190)); T(710,805,"intro.mp4",12,(255,)*3); d.rectangle((700,880,1500,950),fill=(60,160,90)); T(710,885,"beat.mp3",12,(255,)*3); d.line((980,690,980,1070),fill=(90,150,255),width=2)
    d.rectangle((960,80,1900,600),fill=(5,5,5)); T(1300,320,"Program: Sequence 01",16,(120,)*3)
    if dialog: d.rectangle((560,250,1360,760),fill=(50,50,50),outline=(120,)*3); T(590,270,"Export Settings",20,(255,)*3); T(590,330,"File name    another create.mp4"); T(590,370,"Preset    Match Source - Adaptive High Bitrate"); T(590,410,"Format    H.264"); d.rectangle((1210,700,1330,735),fill=(40,90,200)); T(1245,707,"Export",14,(255,)*3); T(1120,707,"Cancel")
    return i
def mail():
    i=Image.new("RGB",(1920,1080),(255,)*3); d=ImageDraw.Draw(i); T=lambda x,y,t,s=15,c=(40,40,40):d.text((x,y),t,fill=c,font=f(s))
    T(60,30,"Gmail",24); T(420,36,"Search mail",16); d.rounded_rectangle((30,100,190,150),16,fill=(194,231,255)); T(80,114,"Compose",16)
    for k,m in enumerate(("Inbox","Starred","Snoozed","Sent","Drafts")): T(60,180+k*40,m)
    for k,(a,b,c) in enumerate((("Lan Phạm","File âm thanh cho tập 5","9:12"),("Steam","Your invoice for December","8:40"),("Minh Trần","Lịch quay tuần sau","Dec 25"),("YouTube","New comment on your video","Dec 25"),("Google","Security alert","Dec 24"))): y=180+k*48; T(330,y,a); T(620,y,b); T(1780,y,c); d.line((300,y+36,1900,y+36),fill=(230,)*3)
    return i
def discord():
    i=Image.new("RGB",(1920,1080),(49,51,56)); d=ImageDraw.Draw(i); T=lambda x,y,t,s=15,c=(220,220,220):d.text((x,y),t,fill=c,font=f(s))
    T(20,14,"# general",18); T(300,120,"Minh   Today at 14:02",15,(255,)*3); T(300,146,"Tối nay 9 giờ quay tiếp nha, nhớ mang file intro mới"); T(300,200,"Lan   Today at 14:10",15,(255,)*3); T(300,226,"ok, tao render xong rồi gửi link sau"); return i
state={"dialog":""}; h=None
pw=Win(11,"D:\\v\\another create.prproj - Adobe Premiere Pro 2026","Adobe Premiere Pro.exe",901,(0,0,1920,1080),False); dw=Win(12,"#general | Squad - Discord","Discord.exe",902,(0,-1080,1920,0),False)
if PART=="mail": pw=Win(21,"Inbox (5) - Gmail - Google Chrome","chrome.exe",903,(0,0,1920,1080),False)
def V(img,origin,edge,win,n):
    sc=1920/edge; v=View(img.resize((edge,round(edge*9/16)),Image.Resampling.BICUBIC),origin,sc,win,full=img,screen=n); v.words=h.reader.start(img); return v
def look(*a,**k):
    v=V(mail() if PART=="mail" else premiere(state["dialog"]),(0,0),MAX_EDGE,pw,1); v.others=[V(discord(),(0,-1080),OTHER_EDGE,None,2)]; v.add_words(3); h.last=v; return v
sig=type("Ui",(),{"__getattr__":lambda s,n:N(emit=lambda *a:None)})()
H=Host(Store(),sig); h=H.eyes; h.look=look; h.settle=lambda *a:time.sleep(.15); h.thumb=lambda size=(160,90):Image.new("L",(16,9),int(time.time()*50)%250); h.still_there=lambda *a:True
app.windows.list_windows=W.list_windows=lambda:[pw,dw]; app.windows.foreground=lambda:pw
spoken=[]; H.voice.feed=lambda t:spoken.append((time.perf_counter(),t)); H.voice.say=H.voice.feed; H.voice.flush=lambda:None
steps=[]
def one(s,v,said):
    steps.append((time.perf_counter(),s.line)); H.actor.hit="button"
    if any(p==s.line for p in ("press ctrl+m",)): state["dialog"]="x"
    return ""
H.actor._one=one; H.hands=N(stop=lambda:None); H.actor.hands=N(begin=lambda:None,pause=lambda s:None,check=lambda:None,release_all=lambda:None)
import vesper.win.inputs as inp; inp.cursor=lambda:(400,300)
def mark(words,x,y,w=pw,img=None):
    img=img or premiere(); H.pointer._n+=1; n=f"P{H.pointer._n}"; x0,y0=min(max(x-190,0),1540),min(max((y+1080 if y<0 else y)-120,0),840)
    m=pt.Mark(n,words,x,y,w.hwnd,w.exe,w.title,w.rect,"",None,(img.crop((x0,y0,x0+380,y0+240)),(x-x0,(y+1080 if y<0 else y)-y0))); H.pointer.marks[n]=m; return m
rows=[]
async def q(text,other="",marks=()):
    state["dialog"]=""; steps.clear(); spoken.clear(); H.view_job=None; H._look_early(); await asyncio.sleep(.45); t=time.perf_counter(); H.t_end=t
    try: await asyncio.wait_for(H.handle(text,"vi",other,list(marks)),40)
    except asyncio.TimeoutError: print("   TIMEOUT"); H.stop_all(); await asyncio.sleep(1)
    e=time.perf_counter()-t; first=min([x[0] for x in steps+spoken] or [t+99])-t; rows.append((first,e)); said="".join(x[1] for x in spoken).strip()
    print(f">> {text}{'  ['+', '.join(m.name for m in marks)+']' if marks else ''}\n   first thing {first:.2f}s, all done {e:.2f}s\n   steps: {' | '.join(s for _,s in steps) or '-'}\n   says: {said!r}",flush=True)
async def main():
    from vesper.brain import Brain
    await H.brain.start(); await H.brain.warm_up(); ps=sys.argv[2]
    p1=lambda:mark("icon này",90,720); p2=lambda:mark("timeline này",1400,755)
    J={"a":lambda:q("lưu project lại đi rồi mở cửa sổ xuất video"),"b":lambda:q("copy icon này rồi paste vào timeline này","cóp pi ai con này rồi pết vào tham lai này",[p1(),p2()]),
     "c":lambda:q("Nhìn vào icon này đi vesper, có thấy chúng không?","",[p1()]),"d":lambda:q("bấm vào nút export nhanh màu xanh ở góc trên bên phải"),
     "e":lambda:q("xem trong Discord ai vừa nhắn gì"),"f":lambda:q("cắt clip intro ngay chỗ playhead rồi xóa phần đầu đi"),"g":lambda:q("đang mở project tên gì đó"),
     "h":lambda:q("kéo cái này xuống track V2 ở đây","kéo cái này xuống trách vê hai ở đây",[mark("cái này",380,720),mark("ở đây",1300,755)]),"i":lambda:q("mệt quá, edit hoài không xong"),"k":lambda:q("mở mail của Lan"),"l":lambda:q("soạn mail cho Nam hẹn mai 9 giờ gặp ở studio, khoan gửi"),"m":lambda:q("tìm mail về hóa đơn"),"n":lambda:q("có mail nào mới hôm nay không"),"o":lambda:q("what do you think I should eat tonight"),"p":lambda:q("mở YouTube tìm nhạc lofi"),"j":lambda:q("xuất video ra với tên là tập 5, định dạng H264")}
    for p in ps: await J[p]()
    print("median first %.2f s, median done %.2f s"%tuple(sorted(c)[len(c)//2] for c in zip(*rows)))
    await H.brain.close()
H.loop=asyncio.new_event_loop(); asyncio.set_event_loop(H.loop)
threading.Timer(70,lambda:(print("TIME"),os._exit(1))).start()
H.loop.run_until_complete(main()); sys.stdout.flush(); os._exit(0)
