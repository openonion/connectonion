"""Point the installed driver at the loopback service; with 'fix', start Chromium itself on Windows."""
import pathlib, re, sys, onionwright
from nacl.signing import SigningKey
d = pathlib.Path(onionwright.__file__).parent; p = d / "paid.py"; s = p.read_text(encoding="utf-8")
s = re.sub(r'PRODUCTION_API = "[^"]+"', f'PRODUCTION_API = "http://127.0.0.1:{sys.argv[1]}"', s)
k = bytes(SigningKey(b"\x07" * 32).verify_key).hex()
s = re.sub(r"PINNED_SERVER_VERIFY_KEY = bytes\.fromhex\(\s*\"[0-9a-f]+\"\s*\)", f'PINNED_SERVER_VERIFY_KEY = bytes.fromhex("{k}")', s); assert k in s, [l for l in s.splitlines() if "PINNED" in l]
p.write_text(s, encoding="utf-8")
if "fix" in sys.argv:
    p = d / "async_paid_launcher.py"; s = p.read_text(encoding="utf-8")
    assert s.count("browser_owns_runtime = is_browser_owned(prepared)") == 1
    s = s.replace("browser_owns_runtime = is_browser_owned(prepared)", "browser_owns_runtime = False")
    s = s.replace("Path(prepared.executable), args", 'Path(prepared.executable).parent / "core" / "chrome.exe", args')
    p.write_text(s, encoding="utf-8")
    p = d / "paid_session.py"; s = p.read_text(encoding="utf-8")
    assert s.count('os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),') == 1
    s = s.replace('os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),', 'os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),')
    p.write_text(s, encoding="utf-8")
    p = d / "windows_runtime.py"; s = p.read_text(encoding="utf-8")
    print("OWNER_RIGHTS known:", "S-1-3-4" in s)
print("driver ready", sys.argv[1:])
