"""Where a warm start spends its time on Windows: the driver's own steps, timed one by one."""
import pathlib, sys, time, os
import onionwright, onionwright.paid as paid
from onionwright.paid_session import PaidSessionClient
def wrap(owner, name):
    real = getattr(owner, name)
    def timed(*a, **k):
        t = time.time(); r = real(*a, **k); print(f"   {name}: {time.time()-t:.1f}s", flush=True); return r
    setattr(owner, name, timed)
for n in ("_sha256",): 
    pass
for n in ("_archive_runtime_fingerprint", "_require_runtime_fingerprint", "_extract_archive"): wrap(paid, n)
for n in ("_signed_manifest", "_cache_state", "_ensure_archive", "_ensure_extracted"): wrap(PaidSessionClient, n)
c = PaidSessionClient(token="x", home=pathlib.Path.home() / ".onionwright")
for label in ("cold", "warm"):
    t = time.time(); p = c.prepare("154.0.8037.100"); print(label, "prepare", f"{time.time()-t:.1f}s", p.capability.reason, p.capability.next_action, flush=True)
t = time.time(); c._verify_prepared(p); print("re-proof before charging", f"{time.time()-t:.1f}s")
rt = pathlib.Path(p.executable).parent; fs = [f for f in rt.rglob("*") if f.is_file()]; print(len(fs), "files", sum(f.stat().st_size for f in fs)//2**20, "MB")
