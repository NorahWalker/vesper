"""Headless Edge over its debugging port, with a tiny websocket client."""
import base64,json,os,socket,struct,subprocess,time,urllib.request,io,tempfile,itertools
import numpy as np; from PIL import Image
class Page:
    def __init__(s,url,port,w=900,h=760):
        s.dir=tempfile.mkdtemp(prefix="vesper_edge_"); s.p=subprocess.Popen([r"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe","--headless=new",f"--remote-debugging-port={port}",f"--user-data-dir={s.dir}","--no-first-run","--mute-audio",f"--window-size={w},{h}","--force-device-scale-factor=1","about:blank"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(60):
            try: t=[x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json",timeout=2)) if x["type"]=="page"]; break
            except OSError: time.sleep(.25)
        path=t[0]["webSocketDebuggerUrl"].split(str(port),1)[1]; s.s=socket.create_connection(("127.0.0.1",port),30); s.s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        s.s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        s.b=b""
        while b"\r\n\r\n" not in s.b: s.b+=s.s.recv(4096)
        s.b=s.b.split(b"\r\n\r\n",1)[1]; s.n=itertools.count(1); s.w,s.h=w,h; s.ev=[]
        s.call("Emulation.setDeviceMetricsOverride",width=w,height=h,deviceScaleFactor=1,mobile=False); s.call("Page.enable"); s.call("Page.navigate",url=url)
    def _rd(s,n):
        while len(s.b)<n: 
            d=s.s.recv(1<<20)
            if not d: raise EOFError
            s.b+=d
        r,s.b=s.b[:n],s.b[n:]; return r
    def _msg(s):
        out=b""
        while True:
            a,l=s._rd(2); l&=127
            if l==126: l=struct.unpack(">H",s._rd(2))[0]
            elif l==127: l=struct.unpack(">Q",s._rd(8))[0]
            out+=s._rd(l)
            if a&128: return json.loads(out) if a&15 in (0,1) else {}
    def send(s,m,**k):
        i=next(s.n); d=json.dumps({"id":i,"method":m,"params":k}).encode(); x=os.urandom(4); l=len(d)
        s.s.sendall(bytes([129])+(bytes([128|l]) if l<126 else bytes([254])+struct.pack(">H",l) if l<65536 else bytes([255])+struct.pack(">Q",l))+x+bytes(c^x[j&3] for j,c in enumerate(d))); return i
    def wait(s,i):
        while True:
            m=s._msg()
            if m.get("id")==i:
                if "error" in m: raise RuntimeError(m["error"])
                return m["result"]
    def call(s,m,**k): return s.wait(s.send(m,**k))
    def js(s,e): return s.call("Runtime.evaluate",expression=e,returnByValue=True,awaitPromise=True)["result"].get("value")
    def shot(s): return np.asarray(Image.open(io.BytesIO(base64.b64decode(s.call("Page.captureScreenshot",format="png",optimizeForSpeed=True)["data"]))).convert("RGB"))
    # hands and eyes
    def begin(s): pass
    def check(s): pass
    def tap(s,x,y,hold=0):
        a=[s.send("Input.dispatchMouseEvent",type=t,x=x,y=y,button="left" if t!="mouseMoved" else "none",clickCount=0 if t=="mouseMoved" else 1) for t in ("mouseMoved","mousePressed","mouseReleased")]; s.wait(a[-1])
    def press(s,k,times=1):
        n={"left":("ArrowLeft",37),"up":("ArrowUp",38),"right":("ArrowRight",39),"down":("ArrowDown",40)}[k]
        a=[s.send("Input.dispatchKeyEvent",type=t,key=n[0],code=n[0],windowsVirtualKeyCode=n[1]) for t in ("rawKeyDown","keyUp")]; s.wait(a[-1])
    def grabber(s): return lambda b: s.shot()[b[1]:b[3],b[0]:b[2]]
    def close(s):
        try: s.call("Browser.close")
        except Exception: pass
        try: s.p.wait(8)
        except Exception: s.p.kill()
        import shutil; shutil.rmtree(s.dir,ignore_errors=True)
