"""Outlook refused anything over 3 MB, what Graph takes in one request. Larger files go to a draft in parts (#908)."""

import os

import pytest

from connectonion.useful_tools import outlook as module

UPLOAD = "https://upload.example/session?authtoken=t"


class Graph:
    """Graph with one mailbox: drafts, what is attached to them, and what was sent."""

    def __init__(self):
        self.drafts, self.sent, self.parts, self.refuse_part = {}, [], [], None

    def request(self, method, url, headers=None, json=None, content=None, **_):
        if url == UPLOAD:
            assert "Authorization" not in headers          # the address carries its own permission
            if len(self.parts) == self.refuse_part:
                return module.httpx.Response(500)
            self.parts.append((headers["Content-Range"], content))
            return module.httpx.Response(202, json={})
        path = url.split("/v1.0")[1]
        if method == "GET":  # whose email is being answered
            return module.httpx.Response(200, json={"from": {"emailAddress": {"address": "bob@example.com"}}})
        if method == "DELETE":
            del self.drafts[path.rsplit("/", 1)[1]]
            return module.httpx.Response(204)
        if path == "/me/messages" or path.endswith(("/createReply", "/createReplyAll")):
            self.drafts["d1"] = {"made_with": path, "attached": [], **json}
            return module.httpx.Response(201, json={"id": "d1", "webLink": "https://outlook.example/d1"})
        if path.endswith("/createUploadSession"):
            self.drafts["d1"]["attached"].append((json["AttachmentItem"]["name"], json["AttachmentItem"]["size"]))
            return module.httpx.Response(201, json={"uploadUrl": UPLOAD})
        if path.endswith("/attachments"):
            self.drafts["d1"]["attached"].append((json["name"], "in one request"))
            return module.httpx.Response(201, json={"id": "a"})
        if path.endswith("/send"):
            self.sent.append(self.drafts.pop("d1"))
            return module.httpx.Response(202)
        if method == "PATCH":
            self.drafts["d1"].update(json)
            return module.httpx.Response(200, json={})
        raise AssertionError((method, path))


@pytest.fixture
def graph(monkeypatch):
    graph = Graph()
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.ReadWrite Mail.Send")
    monkeypatch.setattr(module.httpx, "request", graph.request)
    monkeypatch.setattr(module.Outlook, "_get_access_token", lambda self: "token")
    return graph


@pytest.fixture
def film(tmp_path):
    path = tmp_path / "film.mp4"
    path.write_bytes(os.urandom(7_000_000))
    return path


def _outlook():
    return module.Outlook(allow_external_attachments=True)


def test_a_large_file_is_uploaded_in_parts_and_then_the_mail_is_sent(graph, film, tmp_path):
    (tmp_path / "note.txt").write_text("small")
    said = _outlook().send("bob@example.com", "Cut", "Here", attachments=[str(film), str(tmp_path / "note.txt")])
    assert "sent successfully" in said and "film.mp4" in said
    assert b"".join(part for _, part in graph.parts) == film.read_bytes()
    assert [span for span, _ in graph.parts] == ["bytes 0-3276799/7000000", "bytes 3276800-6553599/7000000",
                                                 "bytes 6553600-6999999/7000000"]
    [mail] = graph.sent
    assert mail["attached"] == [("film.mp4", 7_000_000), ("note.txt", "in one request")]
    assert mail["subject"] == "Cut" and not graph.drafts


def test_a_reply_with_a_large_file_stays_in_its_thread(graph, film):
    assert "Reply sent" in _outlook().reply("m1", "Here it is", attachments=[str(film)], cc="dana@example.com")
    [mail] = graph.sent
    assert mail["made_with"] == "/me/messages/m1/createReply" and mail["attached"] == [("film.mp4", 7_000_000)]
    assert mail["ccRecipients"][0]["emailAddress"]["address"] == "dana@example.com"


def test_an_upload_that_fails_sends_nothing_and_leaves_no_draft(graph, film):
    graph.refuse_part = 1
    with pytest.raises(ValueError, match="Nothing was sent"):
        _outlook().send("bob@example.com", "Cut", "Here", attachments=[str(film)])
    assert not graph.sent and not graph.drafts


def test_a_sign_in_that_cannot_make_drafts_is_told_before_anything_is_created(graph, film, monkeypatch):
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.Read Mail.Send")
    with pytest.raises(ValueError, match="Mail.ReadWrite"):
        _outlook().send("bob@example.com", "Cut", "Here", attachments=[str(film)])
    assert not graph.sent and not graph.drafts and not graph.parts
