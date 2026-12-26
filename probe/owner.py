"""Who owns the agent key co writes, and does the paid driver accept it?"""
import ctypes, subprocess, sys, tempfile, pathlib
from connectonion import address
from onionwright import windows_runtime as w
home = pathlib.Path.home()/".co"; 
d = pathlib.Path(tempfile.mkdtemp(dir=pathlib.Path.home()))
address.save(address.generate(), d)
key = d/"keys"/"agent.key"
print(subprocess.run(["icacls", str(key)], capture_output=True, text=True).stdout)
print(subprocess.run(["powershell","-NoProfile","-Command",f"(Get-Acl '{key}').Owner; whoami; [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')"], capture_output=True, text=True).stdout)
print("user sid", w.current_sid(), "owners accepted by the driver", w.owner_sids())
try: w.private_path(key); print("driver accepts the key")
except Exception as e: print("driver REFUSES the key:", e)
own=w._token_sid(w.TOKEN_OWNER); print("new files are owned by the user:", own==w.current_sid())
