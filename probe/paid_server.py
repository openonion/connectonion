"""A paid WTF Browser service on loopback: signed catalogue, download, sessions. Nothing here can charge anyone."""
import hashlib, io, json, os, pathlib, sys, tarfile, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import zstandard
from nacl.signing import SigningKey, VerifyKey
root = pathlib.Path(sys.argv[1]); port = int(sys.argv[2]); REV = "154.0.8037.100"; TAG = "windows-x86_64"
key = SigningKey(b"\x07" * 32); commit = "2" * 40; ID = f"chrome/{REV}/{TAG}.tar.zst"
data = (root / "package.tar.zst").read_bytes()
artifact = dict(artifact_id=ID, product="onion_browser", schema_version=1, browser_revision=REV, platform_tag=TAG, os="windows",
  architecture="x86_64", minimum_os_version="10.0", minimum_client_version="0.0.16", object_key=f"chrome/{REV}/builds/{commit}/{TAG}.tar.zst",
  size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), package_format="tar.zst", executable_path="chrome.exe",
  repository_commit=commit, provenance_sha256="3" * 64, signing_mode="internal_unsigned", notarized=False, bundle_path=None,
  signing_identity_sha256=None, paid_ready=True)
log = {"starts": 0, "releases": 0, "renewals": 0, "downloads": 0}; sessions = {}
def signed(body):
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode(); return raw.hex(), key.sign(raw).signature.hex()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): print(time.strftime("  %H:%M:%S"), self.command, self.path[:70], flush=True)
    def reply(self, body, raw=None):
        out = raw if raw is not None else json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def body(self): return json.loads(self.rfile.read(int(self.headers["Content-Length"])))
    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/log": return self.reply(log)
        if p == "/artifact": log["downloads"] += 1; return self.reply(None, data)
        if p.endswith("/artifacts/manifest"):
            payload, sig = signed({"v": 1, "product": "onion_browser", "generated_at": int(time.time()), "artifacts": [artifact]})
            return self.reply({"payload": payload, "signature": sig})
        if p.endswith("/browser/capability"):
            return self.reply({"product": "onion_browser", "channel": "production", "platform_tag": TAG, "browser_revision": REV,
                               "artifact": artifact, "paid_capable": True, "interval_usd": "0.025"})
        self.send_error(404)
    def do_POST(self):
        b = self.body(); p = self.path; k = self.headers.get("Idempotency-Key")
        if p.endswith("/artifacts/download"):
            return self.reply({"artifact_id": ID, "sha256": artifact["sha256"], "size_bytes": len(data), "charged_usd": 0, "expires_in": 900,
                               "url": f"http://127.0.0.1:{port}/artifact"})
        if p.endswith("/spend-challenges"):
            now = int(time.time())
            payload, sig = signed({"v": 1, "purpose": "openonion-browser-spend-v1", "product": "onion_browser", "channel": "production",
              "license_address": os.environ["FAKE_ACCOUNT"], "amount_usd": "0.02500000", "billing_interval_seconds": 900, "idempotency_key": k,
              "nonce": "12" * 32, "issued_at": now, "expires_at": now + 120, **b})
            return self.reply({"payload": payload, "signature": sig})
        if p.endswith("/browser/sessions"):
            VerifyKey(bytes.fromhex(os.environ["FAKE_ACCOUNT"][2:])).verify(bytes.fromhex(b["spend_authorization"]["payload"]), bytes.fromhex(b["spend_authorization"]["agent_signature"]))
            log["starts"] += 1; sid = str(uuid.uuid4()); now = int(time.time())
            lic = {"v": 1, "product": "onion_browser", "license_address": os.environ["FAKE_ACCOUNT"], "session_id": sid, "artifact_id": ID, "browser_revision": REV,
                   "platform_tag": TAG, "issued_at": now, "paid_until": now + 900, "period_sequence": 0, "billing_interval_seconds": 900}
            payload, sig = signed(lic)
            return self.reply({"session": {"session_id": sid, "status": "active", "artifact_id": ID, "period_sequence": 0, "paid_until": now + 900},
              "charge": {"amount_usd": "0.02500000", "balance_after_usd": "1.0", "replayed": False}, "license": {"payload": payload, "signature": sig}})
        self.send_error(404)
    def do_DELETE(self): log["releases"] += 1; self.reply({"session_id": self.path.rsplit("/", 1)[1], "status": "released"})
ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
