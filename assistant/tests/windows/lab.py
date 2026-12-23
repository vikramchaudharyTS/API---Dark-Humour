import io,os,subprocess,sys,time,json,urllib.request,urllib.parse,zipfile,hashlib,pathlib,wave,threading
import numpy as np
W=pathlib.Path("lab").absolute(); W.mkdir(exist_ok=True)
get=lambda u:urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"jarvis"}),timeout=60).read()
def part(name,f):
    print("==",name,flush=True); b=time.time()
    try: f()
    except Exception as e: import traceback; traceback.print_exc(limit=3)
    print(f"-- {time.time()-b:.0f}s",flush=True)
def hf():
    for repo in ("istupakov/parakeet-tdt-0.6b-v3-onnx","kyutai/pocket-tts-without-voice-cloning"):
        i=json.loads(get(f"https://huggingface.co/api/models/{repo}")); print(repo,i["sha"],i.get("cardData",{}).get("license"))
        for f in json.loads(get(f"https://huggingface.co/api/models/{repo}/tree/{i['sha']}?recursive=true")):
            if f["type"]=="file" and ("parakeet" in repo or "languages/english/" in f["path"]): print("  ",f["path"],f["size"],(f.get("lfs") or {}).get("oid"))
part("files",hf)
def search():
    from ddgs import DDGS
    for q in ("who won the last formula 1 race","iphone 18 price"):
        b=time.time()
        try: r=DDGS(timeout=8).text(q,max_results=8); print(q,len(r),f"{time.time()-b:.1f}s",[(x["title"][:60],x["href"][:60]) for x in r[:4]])
        except Exception as e: print(q,type(e).__name__,e)
    b=time.time()
    try: r=DDGS(timeout=8).news("artificial intelligence",max_results=5); print(len(r),f"{time.time()-b:.1f}s",[(x["title"][:60],x["date"]) for x in r[:3]])
    except Exception as e: print("news",type(e).__name__,e)
part("search",search)
T=["Good evening. I'm Jarvis, and everything's up and running.","You've got three new messages. The important one's from Ali, he wants to know if you're still coming at half past seven.",
"Honestly? I'd skip it. It's going to rain most of the afternoon, and you've already had a long week.","I can send that for you, but I'll need your permission first. Have a look at my window.",
"It costs $24.99 and it's 21°C at 7:30 PM, so about 15% cheaper than on 3 May 2025.","Yes?"]
exe=None
def fetch():
    global exe
    d=get("https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.1/pocket-tts-3.3.0-x86_64-pc-windows-msvc.zip"); print(len(d),hashlib.sha256(d).hexdigest()); zipfile.ZipFile(io.BytesIO(d)).extractall(W); exe=next(W.rglob("pocket-tts.exe"))
    print(subprocess.run([str(exe),"serve","--help"],capture_output=True,text=True).stdout)
part("voice program",fetch)
size=lambda:sum(f.stat().st_size for f in (W/"hf").rglob("*") if f.is_file() and not f.is_symlink())/1e6
def start(port,*more,**env):
    b=time.time(); log=open(W/"log.txt","ab"); p=subprocess.Popen([str(exe),"serve","--host","127.0.0.1","--port",str(port),*more],env={**os.environ,"HF_HOME":str(W/"hf"),"HF_HUB_DISABLE_TELEMETRY":"1",**env},stdout=log,stderr=log)
    while p.poll() is None and time.time()-b<300:
        try: get(f"http://127.0.0.1:{port}/health"); print(f"ready after {time.time()-b:.1f}s, files {size():.0f} MB"); return p
        except OSError: time.sleep(.2)
    print("did not start",p.poll(),(W/"log.txt").read_text(errors="replace")[-1500:]); return None
def tts(port,text,voice):
    b=time.time(); r=urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/tts",urllib.parse.urlencode({"text":text,"voice_url":voice}).encode()),timeout=120)
    head=r.read(44); first=None; data=b""
    while x:=r.read1(8192): first=first or time.time()-b; data+=x
    return np.frombuffer(data[:len(data)//2*2],np.int16),first,time.time()-b,head
heard=None
def hearing():
    global heard
    import onnx_asr; b=time.time(); m=onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3",str(W/"parakeet"),quantization="int8",providers=["CPUExecutionProvider"]); print(f"ready {time.time()-b:.0f}s",sorted((f.name,f.stat().st_size) for f in (W/"parakeet").iterdir()))
    heard=m
part("hearing",hearing)
def voices(more=()):
    p=start(8770,*more)
    if not p: return
    for v in ("alba","charles","paul","peter_yearsley","stuart_bell","george","michael","bill_boerst","javert","marius","anna","vera","fantine","eponine","azelma","jane","mary","eve","caro_davy"):
        try:
            f=[];s=0;w=0;txt=[]
            for t in (T if v in ("alba","peter_yearsley","charles","paul") else T[1:3]):
                a,first,total,head=tts(8770,t,v); f.append(first); s+=len(a)/24000; w+=total; x=a.astype(float)/32768; loud=np.where(np.abs(x)>.01)[0]
                h=heard.recognize(x.astype(np.float32),sample_rate=24000) if heard else ""
                txt.append(f"{len(a)/24000:.1f}s quiet {loud[0]/24000:.2f}/{(len(x)-loud[-1])/24000:.2f} rms {np.sqrt((x**2).mean()):.3f}: {h}")
            print(f"{v}: first sound {[round(q,2) for q in f]} speed {w/s:.2f}",flush=True); [print("    ",q) for q in txt]
        except Exception as e: print(v,type(e).__name__,e)
    p.terminate(); p.wait(); print("files",round(size()),"MB")
part("voices",voices)
part("again, offline",lambda:(lambda p:p and (print(tts(8771,T[0],"alba")[1:3]),p.terminate()))(start(8771,HF_HUB_OFFLINE="1",HTTPS_PROXY="http://127.0.0.1:9")))
part("quantized",lambda:(lambda p:p and (print([tts(8772,t,"alba")[1:3] for t in T[:3]]),p.terminate()))(start(8772,"--quantize")))
