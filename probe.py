import base64, ctypes, json, os, signal, subprocess, time, threading
os.makedirs("out", exist_ok=True)
def run(cmd, timeout=30, quiet=False):
    r=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout,stdin=subprocess.DEVNULL)
    if not quiet: print("$"," ".join(map(str,cmd))[:160],"->",r.returncode,r.stdout[-700:].strip(),r.stderr[-400:].strip(),flush=True)
    return r
def look(p):
    if not os.path.exists(p): print("  MISSING",p,flush=True); return
    o=run(["avmediainfo",p],quiet=True).stdout
    print("  ",p,os.path.getsize(p),[l.strip() for l in o.splitlines() if l.startswith("Duration") or "Encoded" in l or "Sound" in l],flush=True)
def show(p,name,w=360):
    run(["qlmanage","-t","-s",str(w),"-o","out",p],quiet=True)
    src=f"out/{os.path.basename(p)}.png"
    if not os.path.exists(src): src=p
    run(["sips","-Z",str(w),"-s","format","jpeg","-s","formatOptions","50",src,"--out",f"out/{name}.small.jpg"],quiet=True)
    f=f"out/{name}.small.jpg"
    if os.path.exists(f): print(f"B64 {name} "+base64.b64encode(open(f,"rb").read()).decode(),flush=True)
    else: print("no thumb",name,flush=True)
run(["open","-a","TextEdit",os.path.abspath("README.md")]); run(["open","-a","Calculator"]); time.sleep(5)
JXA='''ObjC.import("CoreGraphics");JSON.stringify(ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17,0))))'''
ws=json.loads(run(["osascript","-l","JavaScript","-e",JXA],quiet=True).stdout)
wid=str(next(w["kCGWindowNumber"] for w in ws if w["kCGWindowLayer"]==0 and w["kCGWindowOwnerName"]=="TextEdit"))
def rec(name,args,stop,secs=4):
    p=f"out/{name}.mov"
    q=subprocess.Popen(["screencapture","-x","-v",*args,p],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    time.sleep(secs); alive=q.poll(); t=time.time()
    try:
        if stop=="int": q.send_signal(signal.SIGINT)
        elif stop=="char": q.stdin.write(b"x"); q.stdin.flush()
        elif stop=="nl": q.stdin.write(b"x\n"); q.stdin.flush()
        elif stop=="eof": q.stdin.close(); q.stdin=None
    except BrokenPipeError: print("broken pipe")
    try: code=q.wait(6)
    except subprocess.TimeoutExpired: code="STILL RUNNING"; q.kill(); q.wait()
    print(f"[{name}] {args} stop={stop} alive_before={alive} exit={code} after {time.time()-t:.1f}s",flush=True); look(p)
rec("pipe_int",[],"int"); rec("pipe_char",[],"char"); rec("pipe_eof",[],"eof")
rec("v_char",["-V","30"],"char"); rec("v_eof",["-V","30"],"eof")
rec("winO",["-o","-l",wid],"int"); show("out/winO.mov","winO")
rec("disp",["-C","-k","-D","1"],"int"); show("out/disp.mov","disp")
rec("mic",["-g"],"int")
rec("neg",["-R","-50,-20,400,300"],"int")
run(["screencapture","-x","-o","-l",wid,"out/win.png"]); show("out/win.png","win")
# without permission
code='import ctypes;c=ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics");f=c.CGPreflightScreenCaptureAccess;f.restype=ctypes.c_bool;print("preflight",f())'
run(["python3","-c",code])
run(["sudo","tccutil","reset","ScreenCapture"]); time.sleep(2)
run(["python3","-c",code])
r=run(["screencapture","-x","out/noperm.png"],timeout=20); 
if os.path.exists("out/noperm.png"): show("out/noperm.png","noperm")
rec("noperm_v",[],"int")
run(["screencapture","-x","-o","-l",wid,"out/noperm_win.png"])
run(["python3","-c",code.replace("Preflight","Request").replace('"preflight"','"request"')])
time.sleep(2); 
ws=json.loads(run(["osascript","-l","JavaScript","-e",JXA],quiet=True).stdout)
print([(w["kCGWindowOwnerName"],w.get("kCGWindowName")) for w in ws])
