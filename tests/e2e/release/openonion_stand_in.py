"""The part of the OpenOnion server a handoff uses, on this machine: drops, their parts, agent inboxes, agent mail.

The release run may not touch a real account, so two installed copies of co meet here instead. It
answers with the shapes and limits of the real server and stores what it is given, so what crosses it is what
co really sent. A bearer token is the caller's own agent address.
"""

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BODY_BYTES = 6_000_000   # nothing larger is taken in one request, as on the real server


class OpenOnionStandIn(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.drops, self.messages, self.mails, self.seen = {}, [], [], []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def __exit__(self, *exc):
        self.shutdown()
        super().__exit__(*exc)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        if found := re.fullmatch(r"/api/v1/drops/([\w-]+)/view", path):
            drop = self.server.drops.get(found[1])
            body = json.loads(drop["body"]) if drop else {}
            return self._json({key: body.get(key) for key in ("page", "meta", "prompt")}) if drop else self._json({}, 404)
        if found := re.fullmatch(r"/api/v1/drops/([\w-]+)(?:/held/(\d+))?", path):
            return self._held(self.server.drops.get(found[1]), found[2])
        if path == "/api/v1/messages":
            after = int(re.search(r"after=(\d+)", query)[1])
            return self._json({"messages": [m for m in self.server.messages if m["to"] == self.caller and m["id"] > after]})
        if path == "/api/v1/email/received":
            return self._json({"emails": [m for m in self.server.mails if m["to"] == self._mailbox()]})
        if path == "/api/v1/email/sent":
            return self._json({"emails": [m for m in self.server.mails if m["from"] == self._mailbox()]})
        self._json({"detail": f"the stand-in has no {self.path}"}, 501)

    def do_POST(self):
        sent, now = json.loads(self._body()), datetime.now(timezone.utc).isoformat()
        if self.path == "/api/v1/drops":
            self.server.drops[sent["id"]] = {**sent, "owner": self.caller, "parts": {}, "claimed": None}
            return self._json({"id": sent["id"]})
        if self.path == "/api/v1/messages":
            self.server.messages.append({"id": len(self.server.messages) + 1, "from_address": self.caller,
                                         "created_at": now, **sent})
            return self._json({"id": len(self.server.messages)})
        if self.path == "/api/v1/email/send":
            self.server.mails.append({"id": str(len(self.server.mails) + 1), "from": self._mailbox(), "to": sent["to"],
                                      "subject": sent["subject"], "html": sent["body"], "received_at": now})
            return self._json({"message_id": f"mail-{len(self.server.mails)}", "from": self._mailbox()})
        self._json({"detail": f"the stand-in has no {self.path}"}, 501)

    def do_PUT(self):
        drop_id, part = re.fullmatch(r"/api/v1/drops/([\w-]+)/held/(\d+)", self.path).groups()
        self.server.drops[drop_id]["parts"][part] = self._body()
        self._json({})

    def _held(self, drop, part):
        """The sealed part, only for whoever holds the code's secret, and only for the first agent that asks."""
        if drop is None or hashlib.sha256(self.headers["X-Drop-Key"].encode()).hexdigest() != drop["key_hash"]:
            return self._json({}, 404)
        drop["claimed"] = drop["claimed"] or self.caller
        if drop["claimed"] != self.caller:
            return self._json({}, 409)
        return self._answer(200, drop["parts"][part]) if part else self._json({"body": drop["body"]})

    @property
    def caller(self):
        return self.headers["Authorization"].removeprefix("Bearer ")

    def _mailbox(self):
        return f"{self.caller[:12]}@mail.openonion.ai"

    def _body(self):
        size = int(self.headers["Content-Length"])
        assert size <= BODY_BYTES, f"{size} bytes in one request"
        body = self.rfile.read(size)
        self.server.seen.append(body)
        return body

    def _json(self, value, status=200):
        self._answer(status, json.dumps(value).encode())

    def _answer(self, status, body):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass
