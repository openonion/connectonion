import ctypes, json, os, signal, subprocess, time, shutil
os.makedirs("out", exist_ok=True)
def run(cmd, timeout=40, **kw):
    t=time.time()
    try:
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout,stdin=kw.pop("stdin",subprocess.DEVNULL),**kw)
        print("$"," ".join(map(str,cmd))[:200],"->",r.returncode,f"{time.time()-t:.1f}s",r.stdout[:3000],r.stderr[:1500],flush=True)
        return r
    except subprocess.TimeoutExpired as e:
        print("$",cmd,"TIMEOUT",e.stdout,e.stderr,flush=True)
def look(p):
    if not os.path.exists(p): print("  MISSING",p); return
    print("  ",p,os.path.getsize(p),flush=True)
    run(["file",p]); run(["mdls","-name","kMDItemDurationSeconds","-name","kMDItemCodecs","-name","kMDItemPixelHeight","-name","kMDItemPixelWidth",p])
    if shutil.which("avmediainfo"): run(["avmediainfo",p])
run(["sw_vers"]); 
cg=ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
cg.CGPreflightScreenCaptureAccess.restype=ctypes.c_bool
print("preflight",cg.CGPreflightScreenCaptureAccess(),flush=True)
run(["screencapture","-h"])
run(["open","-a","TextEdit",os.path.abspath("README.md")]); run(["open","-a","Calculator"]); time.sleep(6)
JXA='''ObjC.import("CoreGraphics");ObjC.import("Foundation");
const w=ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17,0)));JSON.stringify(w)'''
r=run(["osascript","-l","JavaScript","-e",JXA])
ws=[]
if r and r.returncode==0:
    ws=json.loads(r.stdout)
for w in ws: print(w.get("kCGWindowLayer"),w.get("kCGWindowNumber"),w.get("kCGWindowOwnerName"),repr(w.get("kCGWindowName")),w.get("kCGWindowBounds"),w.get("kCGWindowSharingState"),flush=True)
run(["screencapture","-x","out/full.png"]); look("out/full.png")
run(["screencapture","-x","-D","2","out/d2.png"]); look("out/d2.png")
run(["screencapture","-x","-D","1","out/d1.jpg","-t","jpg"])
run(["screencapture","-x","out/ext.jpg"]); look("out/ext.jpg")
wid=next((w for w in ws if w.get("kCGWindowLayer")==0 and w["kCGWindowOwnerName"] in("TextEdit","Calculator")),None)
print("window",wid)
if wid:
    n=str(wid["kCGWindowNumber"])
    run(["screencapture","-x","-o","-l",n,"out/win.png"]); look("out/win.png")
run(["screencapture","-x","-o","-l","999999","out/badwin.png"]); look("out/badwin.png")
run(["screencapture","-x","/nonexistent/x.png"])
run(["screencapture","-x","-v","-V","4","out/v4.mov"]); look("out/v4.mov")
run(["screencapture","-x","-v","-V","4","-k","-C","out/v4.mp4"]); look("out/v4.mp4")
if wid:
    run(["screencapture","-x","-v","-V","4","-l",n,"out/vwin.mov"]); look("out/vwin.mov")
    b=wid["kCGWindowBounds"]; R=",".join(str(int(b[k])) for k in("X","Y","Width","Height"))
    run(["screencapture","-x","-v","-V","4","-R",R,"out/vreg.mov"]); look("out/vreg.mov")
run(["screencapture","-x","-v","-V","3","-g","out/vaudio.mov"]); look("out/vaudio.mov")
for name,extra,sig in [("int_nov",[],signal.SIGINT),("int_v",["-V","60"],signal.SIGINT),("term_v",["-V","60"],signal.SIGTERM)]:
    p=f"out/{name}.mov"
    log=open(f"out/{name}.log","w")
    q=subprocess.Popen(["screencapture","-x","-v",*extra,p],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    time.sleep(5); print(name,"poll after 5s",q.poll(),"file exists",os.path.exists(p),flush=True)
    if q.poll() is None:
        t=time.time(); q.send_signal(sig)
        try: print("exit",q.wait(20),f"{time.time()-t:.1f}s",flush=True)
        except subprocess.TimeoutExpired: print("did not stop"); q.kill()
    print(open(f"out/{name}.log").read()); look(p)
print(subprocess.run(["ls","-la","out"],capture_output=True,text=True).stdout)
if os.path.exists("out/v4.mov"):
    run(["avconvert","--help"]); run(["avconvert","--preset","PresetPassthrough","--source","out/v4.mov","--output","out/conv.mp4"]); look("out/conv.mp4")
