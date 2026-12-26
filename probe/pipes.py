"""Does a browser started through a two-step desktop entry keep the driver's debugging pipes on Windows?"""
import os, sys, time, tempfile, pathlib
from patchright.sync_api import sync_playwright
here = pathlib.Path(__file__).parent
chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
os.environ["CORE"] = chrome; os.environ["HELPER_PYTHON"] = sys.executable
def attempt(name, exe, env=None):
    for k in ("IO_PIPES",): os.environ.pop(k, None)
    os.environ.update(env or {})
    (here/"helper.log").unlink(missing_ok=True)
    t = time.time()
    with sync_playwright() as p:
        try:
            c = p.chromium.launch_persistent_context(tempfile.mkdtemp(), executable_path=str(exe), headless=True, timeout=45000)
            page = c.new_page(); page.goto("data:text/html,<title>ok</title>"); r = "WORKS " + page.title(); c.close()
        except Exception as e: r = "FAILS " + str(e).replace("\n"," | ")[:700]
    print(f"### {name}: {r} ({time.time()-t:.0f}s)")
    if (here/"helper.log").exists(): print((here/"helper.log").read_text(encoding="utf-8")[-1500:])
    sys.stdout.flush()
attempt("browser started directly", chrome)
attempt("through the entry, as shipped", here/"plain.exe")
attempt("through an entry that hands descriptors on", here/"forward.exe")
attempt("through that entry, handles named on the command line", here/"forward.exe", {"IO_PIPES":"1"})
