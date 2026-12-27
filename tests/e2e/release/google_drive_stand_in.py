"""Google Drive's v3 files API, on this machine, behind the address co really calls.

co and Google's own library both call https://www.googleapis.com, and nothing in co is patched: a
sitecustomize.py on PYTHONPATH sends that one address here, where a certificate made for this test answers.
"""

import datetime
import hashlib
import json
import re
import ssl
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "www.googleapis.com"
REDIRECT = """import socket

connect, lookup = socket.socket.connect, socket.getaddrinfo
here = lambda host, port: ("127.0.0.1", {port}) if host == "{host}" else (host, port)
socket.getaddrinfo = lambda host, port, *args, **kwargs: lookup(*here(host, port), *args, **kwargs)
socket.socket.connect = lambda self, address: connect(self, here(*address) if len(address) == 2 else address)
"""


class DriveStandIn(ThreadingHTTPServer):
    def __init__(self, folder):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.files, self.uploads = {}, {}
        self.redirect, self.certificate = folder / "redirect", _certificate(folder)
        self.redirect.mkdir()
        (self.redirect / "sitecustomize.py").write_text(REDIRECT.format(host=HOST, port=self.server_port), encoding="utf-8")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(self.certificate)
        self.socket = tls.wrap_socket(self.socket, server_side=True)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def env(self):
        """What makes co's HTTP libraries come here and trust the certificate."""
        trusted = str(self.certificate)
        return {"PYTHONPATH": str(self.redirect), "NO_PROXY": f"{HOST},127.0.0.1,localhost",
                "REQUESTS_CA_BUNDLE": trusted, "HTTPLIB2_CA_CERTS": trusted}

    def __exit__(self, *exc):
        self.shutdown()
        super().__exit__(*exc)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        path, query = self._asked()
        if path == "/drive/v3/about":
            return self._json({"user": {"emailAddress": "release@example.com"}})
        if path == "/drive/v3/files":
            return self._json({"files": [_shown(f) for f in self.server.files.values() if not f["trashed"]]})
        file = self.server.files[path.removeprefix("/drive/v3/files/")]
        if query.get("alt") != ["media"]:
            return self._json(_shown(file))
        start = int(re.match(r"bytes=(\d+)-", self.headers.get("Range") or "bytes=0-")[1])
        self._answer(206 if start else 200, file["data"][start:],
                     **{"Content-Range": f"bytes {start}-{len(file['data']) - 1}/{len(file['data'])}"} if start else {})

    def do_POST(self):
        """An upload opens a session with the file's name; its bytes follow in PUTs."""
        meta = json.loads(self._body())
        file_id = f"file-{len(self.server.files) + len(self.server.uploads) + 1}"
        self.server.uploads[file_id] = {"id": file_id, "trashed": False, "data": b"", **meta,
                                        "mimeType": self.headers.get("X-Upload-Content-Type") or "text/plain"}
        self._answer(200, b"", Location=f"https://{HOST}/upload/{file_id}")

    def do_PUT(self):
        file_id = self.path.rsplit("/", 1)[1]
        file = self.server.uploads[file_id]
        file["data"] += self._body()
        done = not self.headers.get("Content-Range") or self.headers["Content-Range"].endswith(f"/{len(file['data'])}")
        if not done:
            return self._answer(308, b"", Range=f"bytes=0-{len(file['data']) - 1}")
        self.server.files[file_id] = self.server.uploads.pop(file_id)
        self._json(_shown(file))

    def do_PATCH(self):
        file = self.server.files[self._asked()[0].rsplit("/", 1)[1]]
        file.update(json.loads(self._body()))
        self._json(_shown(file))

    def _asked(self):
        address = urllib.parse.urlsplit(self.path)
        return address.path, urllib.parse.parse_qs(address.query)

    def _body(self):
        return self.rfile.read(int(self.headers["Content-Length"]))

    def _json(self, value, status=200):
        self._answer(status, json.dumps(value).encode(), **{"Content-Type": "application/json"})

    def _answer(self, status, body, **headers):
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _shown(file):
    return {**{key: file[key] for key in ("id", "name", "mimeType", "trashed")}, "size": str(len(file["data"])),
            "md5Checksum": hashlib.md5(file["data"]).hexdigest(), "sha256Checksum": hashlib.sha256(file["data"]).hexdigest(),
            "ownedByMe": True, "modifiedTime": "2026-12-26T08:00:00.000Z", "webViewLink": f"https://drive.google.com/{file['id']}"}


def _certificate(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, HOST)])
    signed = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(1).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
              .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
              .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
    path = folder / "drive.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()) + signed.public_bytes(serialization.Encoding.PEM))
    return path
