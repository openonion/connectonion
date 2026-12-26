import os, subprocess, sys
from pathlib import Path
here = Path(__file__).parent
log = open(here / "helper.log", "a", encoding="utf-8")
args = sys.argv[1:]
found = {}
for fd in (3, 4):
    try:
        import msvcrt; found[fd] = msvcrt.get_osfhandle(fd)
    except OSError as e: found[fd] = repr(e)
print("fds the helper sees:", found, file=log, flush=True)
if os.environ.get("IO_PIPES") and all(isinstance(v, int) for v in found.values()):
    for v in found.values(): os.set_handle_inheritable(v, True)
    args = [f"--remote-debugging-io-pipes={found[3]},{found[4]}" if a == "--remote-debugging-pipe" else a for a in args]
    args.insert(0, "--remote-debugging-pipe")
b = subprocess.Popen([os.environ["CORE"], *args], stdout=log, stderr=log, close_fds=False)
code = b.wait(); print("browser exit", code, file=log, flush=True); sys.exit(code & 0xff)
