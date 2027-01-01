"""co gmail forward and co outlook forward: the note on top, and every file of the original along.

Gmail has no forward call, so the message is rebuilt here from the original's
bytes. Outlook has one, so what is checked there is the request Exchange gets.
All mail in this file is invented.
"""
import base64
import re
from email import policy
from email.parser import BytesParser
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import gmail_commands, outlook_commands
from connectonion.cli.main import app
from connectonion.useful_tools import outlook as outlook_module
from connectonion.useful_tools.gmail import Gmail
from connectonion.useful_tools.mail_forward import forward_subject

MESSAGE_ID = "<SYBPR01MB1234A1B2C3D4E5F6A7B8C9D0E1F2A@SYBPR01MB1234.ausprd01.prod.outlook.example>"


def b64(value) -> str:
    return base64.b64encode(value if isinstance(value, bytes) else value.encode()).decode()


HEADERS = f"""\
Received: from mail.example.cn by mx.example.com
From: =?utf-8?b?{b64("张三")}?= <zhang@example.cn>
To: Me <me@example.com>
Cc: =?utf-8?q?Jos=C3=A9?= <jose@example.com>
Bcc: hidden@example.com
Subject: =?utf-8?b?{b64("报价单 12月")}?=
Date: Fri, 25 Dec 2026 09:00:00 +0800
Message-ID: {MESSAGE_ID}
References: <first@example.cn>
MIME-Version: 1.0
"""
# What a person's mail program writes: two versions of the text, a logo inside it, and a file beside it.
QUOTE = HEADERS + f"""\
Content-Type: multipart/mixed; boundary=outer

--outer
Content-Type: multipart/related; boundary=page

--page
Content-Type: multipart/alternative; boundary=both

--both
Content-Type: text/plain; charset=gb2312
Content-Transfer-Encoding: base64

{b64("朱镕基，请看附件。".encode("gb18030"))}
--both
Content-Type: text/html; charset=utf-8
Content-Transfer-Encoding: base64

{b64('<html><body style="color:red"><b>请看附件</b><img src="cid:logo@x"></body></html>')}
--both--
--page
Content-Type: image/png; name=logo.png
Content-ID: <logo@x>
Content-Disposition: inline; filename=logo.png
Content-Transfer-Encoding: base64

{b64(b"PNG logo")}
--page--
--outer
Content-Type: application/pdf; name="=?UTF-8?B?{b64("报价单.pdf")}?="
Content-Disposition: attachment; filename="=?UTF-8?B?{b64("报价单.pdf")}?="
Content-Transfer-Encoding: base64

{b64(b"%PDF quote")}
--outer
Content-Type: message/rfc822
Content-Disposition: attachment; filename=earlier.eml

From: boss@example.cn
Subject: Earlier
Content-Type: text/plain

Ask for 5%.
--outer--
"""


def _gmail(tmp_path, original: str):
    gmail = Gmail.__new__(Gmail)
    gmail._attachment_root = tmp_path.resolve()
    gmail._allow_external_attachments = False
    service = MagicMock()
    service.users().messages().get().execute.return_value = {
        "raw": base64.urlsafe_b64encode(original.encode()).decode().rstrip("="), "threadId": "T1"}
    service.users().messages().send().execute.return_value = {"id": "S1"}
    service.users().drafts().create().execute.return_value = {"id": "D1"}
    for call in (service.users().messages().get, service.users().messages().send, service.users().drafts().create):
        call.reset_mock()
    gmail._get_service = lambda: service
    gmail._require_draft_write_scope = lambda: None
    return gmail, service


def _sent(service):
    body = service.users().messages().send.call_args.kwargs["body"]
    raw = base64.urlsafe_b64decode(body["raw"])
    return BytesParser(policy=policy.default).parsebytes(raw), raw, body


def _text(message, kind="plain"):
    return message.get_body((kind,)).get_content().replace("\r\n", "\n")


def _files(message):
    return {part.get_filename(): part for part in message.walk() if part.get_filename()}


def test_a_forward_carries_the_note_the_headers_the_text_and_every_file(tmp_path):
    gmail, service = _gmail(tmp_path, QUOTE)

    said = gmail.forward("M1", "王五 <wang@example.cn>", "请过目 <今天>", cc="sam@example.com")

    service.users().messages().get.assert_called_once_with(userId="me", id="M1", format="raw")
    message, raw, body = _sent(service)
    assert message["To"] == "王五 <wang@example.cn>" and message["Cc"] == "sam@example.com"
    assert message["Subject"] == "Fwd: 报价单 12月"
    assert _text(message) == (
        "请过目 <今天>\n\n---------- Forwarded message ---------\nFrom: 张三 <zhang@example.cn>\n"
        "Date: Fri, 25 Dec 2026 09:00:00 +0800\nSubject: 报价单 12月\nTo: Me <me@example.com>\n"
        "Cc: José <jose@example.com>\n\n朱镕基，请看附件。\n")
    page = _text(message, "html")
    assert page.startswith('<html><body style="color:red"><div>请过目 &lt;今天&gt;<br>')
    assert "From: 张三 &lt;zhang@example.cn&gt;<br>" in page
    assert page.rstrip().endswith('<b>请看附件</b><img src="cid:logo@x"></body></html>')
    files = _files(message)
    assert files["报价单.pdf"].get_content() == b"%PDF quote"
    assert files["logo.png"].get_content() == b"PNG logo" and files["logo.png"]["Content-ID"] == "<logo@x>"
    assert files["earlier.eml"].get_content()["Subject"] == "Earlier"
    assert files["earlier.eml"].get_content().get_content().strip() == "Ask for 5%."
    # The old envelope stays behind, my own Bcc with it.
    assert b"Received" not in raw and b"hidden@example.com" not in raw
    # In the same conversation, with an ordinary long Outlook id left readable.
    assert body["threadId"] == "T1"
    assert f"In-Reply-To: {MESSAGE_ID}\n".encode() in raw
    assert f"References: <first@example.cn>\n {MESSAGE_ID}\n".encode() in raw
    assert said == ("Email forwarded to 王五 <wang@example.cn> with attachment(s): 报价单.pdf, earlier.eml. "
                    "Message ID: S1")


def test_an_added_file_goes_beside_the_originals(tmp_path):
    (tmp_path / "ours.pdf").write_bytes(b"%PDF ours")
    gmail, service = _gmail(tmp_path, QUOTE)

    said = gmail.forward("M1", "sam@example.com", attachments=[str(tmp_path / "ours.pdf")])

    message, raw, _ = _sent(service)
    assert set(_files(message)) == {"报价单.pdf", "logo.png", "earlier.eml", "ours.pdf"}
    assert _files(message)["ours.pdf"].get_content() == b"%PDF ours"
    assert _text(message).startswith("---------- Forwarded message")
    assert b"X-ConnectOnion" not in raw
    assert "ours.pdf" in said


@pytest.mark.parametrize("content_type,body", [
    ("application/pdf; name=scan.pdf", b64(b"%PDF scan")),
    ("multipart/signed; micalg=sha-256; protocol=\"application/pkcs7-signature\"; boundary=s",
     "--s\nContent-Type: text/plain\n\nSigned words.\n--s\n"
     "Content-Type: application/pkcs7-signature; name=smime.p7s\n\nc2ln\n--s--\n"),
    ("multipart/mixed; boundary=s", "--s\nContent-Type: application/pdf; name=scan.pdf\n\nx\n--s\n"
                                    "Content-Type: text/plain\n\nSent from my phone\n--s--\n"),
    ("multipart/mixed", "a mail program forgot the boundary"),
])
def test_a_mail_whose_text_cannot_be_edited_goes_whole_below_the_headers(tmp_path, content_type, body):
    transfer = "Content-Transfer-Encoding: base64\n" if content_type.startswith("application") else ""
    gmail, service = _gmail(tmp_path, f"{HEADERS}Content-Type: {content_type}\n{transfer}\n{body}")

    gmail.forward("M1", "sam@example.com", "See below")

    message, raw, _ = _sent(service)
    first, original = message.get_payload()
    assert message.get_content_type() == "multipart/mixed"
    assert first.get_content().startswith("See below\n\n---------- Forwarded message ---------\nFrom: 张三")
    assert original["Content-Type"].split(";")[0] == content_type.split(";")[0]
    assert body.strip().encode() in raw.replace(b"\r\n", b"\n")


def test_plain_text_keeps_its_charset_and_line_rules(tmp_path):
    original = (HEADERS + "Content-Type: text/plain; charset=x-nobody-knows; format=flowed; delsp=yes\n"
                          "Content-Transfer-Encoding: 8bit\n\n一行很长的 \n文字\n")
    gmail, service = _gmail(tmp_path, original)

    gmail.forward("M1", "sam@example.com")

    message, _, _ = _sent(service)
    assert _text(message).endswith("Cc: José <jose@example.com>\n\n一行很长的 \n文字\n")
    assert message.get_param("format") == "flowed" and message.get_param("delsp") == "yes"


def test_a_name_split_inside_a_character_is_read_and_cannot_add_a_header(tmp_path):
    name = "张三\r\nBcc: spy@example.com".encode()
    original = (f"From: =?utf-8?b?{b64(name[:4])}?= =?utf-8?b?{b64(name[4:])}?= <z@example.cn>\n"
                f"Subject: =?utf-8?b?{b64(chr(10).join(['Hi', 'Bcc: spy@example.com']))}?=\n\nHello\n")
    gmail, service = _gmail(tmp_path, original)

    gmail.forward("M1", "sam@example.com")

    message, _, _ = _sent(service)
    assert "From: 张三 Bcc: spy@example.com <z@example.cn>\n" in _text(message)
    assert message["Subject"] == "Fwd: Hi Bcc: spy@example.com" and message["Bcc"] is None


def test_too_many_megabytes_send_nothing_and_say_which_files(tmp_path):
    (tmp_path / "film.mp4").write_bytes(b"x" * 15_000_000)
    big = (HEADERS + "Content-Type: multipart/mixed; boundary=o\n\n--o\nContent-Type: text/plain\n\nHi\n--o\n"
           "Content-Type: application/zip; name=plans.zip\nContent-Transfer-Encoding: base64\n\n"
           + b64(b"y" * 12_000_000) + "\n--o--\n")
    gmail, service = _gmail(tmp_path, big)

    for draft in (False, True):
        with pytest.raises(ValueError, match=re.escape(
                "Nothing was forwarded: Gmail sends 25 MB of files at most and these are 27.0 MB: "
                "plans.zip (12.0 MB), film.mp4 (15.0 MB)")):
            gmail.forward("M1", "sam@example.com", attachments=[str(tmp_path / "film.mp4")], draft=draft)

    service.users().messages().send.assert_not_called()
    service.users().drafts().create.assert_not_called()


def test_a_draft_is_saved_and_can_be_reviewed(tmp_path):
    from connectonion.cli.commands.gmail_draft_review import prepare_review
    gmail, service = _gmail(tmp_path, QUOTE)
    gmail.get_account_email = lambda: "me@example.com"

    saved = gmail.forward("M1", "sam@example.com", "For review", draft=True)

    service.users().messages().send.assert_not_called()
    created = service.users().drafts().create.call_args.kwargs["body"]["message"]
    assert created["threadId"] == "T1"
    assert saved["id"] == "D1" and saved["body"].startswith("For review\n")
    service.users().drafts().get().execute.return_value = {"id": "D1", "message": created}
    review = prepare_review(gmail, "D1").manifest
    assert [item["name"] for item in review["attachments"]] == ["logo.png", "报价单.pdf", "earlier.eml"]


@pytest.mark.parametrize("subject,forwarded", [
    ("Quote", "Fwd: Quote"), ("Fwd: Quote", "Fwd: Quote"), ("FW: fwd: Quote", "Fwd: Quote"),
    ("Re: Fwd: Quote", "Fwd: Re: Quote"), ("Re: Quote", "Fwd: Re: Quote"), ("Forward: march", "Fwd: Forward: march"),
    ("", "Fwd:"),
])
def test_the_subject_has_one_fwd(subject, forwarded):
    assert forward_subject(subject) == forwarded


# Outlook -----------------------------------------------------------------

class Graph:
    """One received mail, m1, and the requests made about it."""

    def __init__(self):
        self.calls, self.refuse_file = [], False

    def request(self, method, url, headers=None, json=None, params=None, **_):
        path = url.split("/v1.0")[1]
        self.calls.append((method, path, json))
        reply = outlook_module.httpx.Response
        if path == "/me/messages/m1?$select=subject,hasAttachments":
            return reply(200, json={"subject": "Re: FW: 报价单", "hasAttachments": True})
        if path == "/me/messages/m1/attachments":
            return reply(200, json={"value": [{"id": "a1", "name": "plans.zip", "size": 12_000_000}]})
        if path == "/me/messages/m1/createForward":
            return reply(201, json={"id": "d1", "webLink": "https://outlook.example/d1"})
        if path == "/me/messages/d1/attachments":
            return reply(500 if self.refuse_file else 201, json={"id": "a"})
        if path in ("/me/messages/m1/forward", "/me/messages/d1/send"):
            return reply(202)
        if (method, path) == ("DELETE", "/me/messages/d1"):
            return reply(204)
        raise AssertionError((method, path))

    def paths(self):
        return [(method, path) for method, path, _ in self.calls]


@pytest.fixture
def graph(monkeypatch):
    graph = Graph()
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.ReadWrite Mail.Send")
    monkeypatch.setenv("MICROSOFT_EMAIL", "me@example.com")
    monkeypatch.setattr(outlook_module.httpx, "request", graph.request)
    monkeypatch.setattr(outlook_module.Outlook, "_get_access_token", lambda self: "token")
    return graph


def _outlook():
    return outlook_module.Outlook(allow_external_attachments=True)


def _people(*addresses):
    return [{"emailAddress": {"address": address}} for address in addresses]


FORWARD_REQUEST = {"comment": "<p>See &lt;this&gt;<br>today</p>", "message": {
    "subject": "Fwd: Re: 报价单", "toRecipients": _people("sam@example.com", "li@example.cn"),
    "ccRecipients": _people("cc@example.com"), "bccRecipients": _people("bcc@example.com")}}
SEE_THIS = dict(cc="cc@example.com", bcc="bcc@example.com")


def test_outlook_forwards_the_message_exchange_holds(graph):
    said = _outlook().forward("m1", "sam@example.com, li@example.cn", "See <this>\ntoday", **SEE_THIS)

    assert graph.calls[1:] == [("POST", "/me/messages/m1/forward", FORWARD_REQUEST)]
    assert said == "Email forwarded to sam@example.com, li@example.cn with attachment(s): the original's"


def test_outlook_adds_a_file_to_a_draft_that_holds_the_originals(graph, tmp_path):
    (tmp_path / "ours.txt").write_bytes(b"ours")

    said = _outlook().forward("m1", "sam@example.com, li@example.cn", "See <this>\ntoday",
                              attachments=[str(tmp_path / "ours.txt")], **SEE_THIS)

    assert graph.calls[2][2] == FORWARD_REQUEST
    assert graph.paths() == [("GET", "/me/messages/m1?$select=subject,hasAttachments"),
                             ("GET", "/me/messages/m1/attachments"),
                             ("POST", "/me/messages/m1/createForward"),
                             ("POST", "/me/messages/d1/attachments"), ("POST", "/me/messages/d1/send")]
    assert graph.calls[3][2]["name"] == "ours.txt" and graph.calls[3][2]["contentBytes"] == b64("ours")
    assert "the original's, ours.txt" in said


def test_outlook_draft_is_not_sent_and_links_to_itself(graph):
    said = _outlook().forward("m1", "sam@example.com", draft=True)

    assert graph.paths()[1:] == [("POST", "/me/messages/m1/createForward")]
    assert graph.calls[1][2] == {"comment": "", "message": {"subject": "Fwd: Re: 报价单",
                                                            "toRecipients": _people("sam@example.com")}}
    assert "not sent" in said and "https://outlook.example/d1" in said


def test_outlook_sends_nothing_when_a_file_does_not_fit_or_is_refused(graph, tmp_path):
    (tmp_path / "film.mp4").write_bytes(b"x" * 15_000_000)
    with pytest.raises(ValueError, match=re.escape("27.0 MB: plans.zip (12.0 MB), film.mp4 (15.0 MB)")):
        _outlook().forward("m1", "sam@example.com", attachments=[str(tmp_path / "film.mp4")])
    assert all(method == "GET" for method, _ in graph.paths())

    graph.refuse_file = True
    (tmp_path / "ours.txt").write_bytes(b"ours")
    with pytest.raises(ValueError):
        _outlook().forward("m1", "sam@example.com", attachments=[str(tmp_path / "ours.txt")])
    assert graph.paths()[-1] == ("DELETE", "/me/messages/d1")


def test_outlook_without_draft_rights_can_still_forward_but_not_add_a_file(graph, tmp_path, monkeypatch):
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.Read Mail.Send")
    (tmp_path / "ours.txt").write_bytes(b"ours")
    for options in ({"draft": True}, {"attachments": [str(tmp_path / "ours.txt")]}):
        with pytest.raises(ValueError, match="Mail.ReadWrite"):
            _outlook().forward("m1", "sam@example.com", **options)
    assert not graph.calls
    _outlook().forward("m1", "sam@example.com")
    assert graph.paths()[-1] == ("POST", "/me/messages/m1/forward")


# The commands ------------------------------------------------------------

def test_co_gmail_forward_sends_and_names_the_files(tmp_path, monkeypatch):
    gmail, service = _gmail(tmp_path, QUOTE)
    monkeypatch.setattr(gmail_commands, "_gmail", lambda **_: gmail)

    result = CliRunner().invoke(app, ["gmail", "forward", "M1", "sam@example.com", "-", "--bcc", "b@example.com"],
                                input="From stdin\n")

    assert result.exit_code == 0, result.output
    message, _, _ = _sent(service)
    assert _text(message).startswith("From stdin\n\n-----") and message["Bcc"] == "b@example.com"
    assert "with attachment(s): 报价单.pdf, earlier.eml" in result.output
    assert "co gmail sent" in result.output


def test_co_gmail_forward_draft_says_how_to_send_it(tmp_path, monkeypatch):
    gmail, service = _gmail(tmp_path, QUOTE)
    monkeypatch.setattr(gmail_commands, "_gmail", lambda **_: gmail)

    result = CliRunner().invoke(app, ["gmail", "forward", "M1", "sam@example.com", "--draft"])

    assert result.exit_code == 0, result.output
    assert "Forward saved as a draft" in result.output and "co gmail draft review D1" in result.output
    service.users().messages().send.assert_not_called()


def test_co_gmail_forward_too_big_exits_1_with_the_reason(tmp_path, monkeypatch):
    gmail, service = _gmail(tmp_path, HEADERS + "Content-Type: application/zip; name=plans.zip\n"
                            "Content-Transfer-Encoding: base64\n\n" + b64(b"y" * 26_000_000))
    monkeypatch.setattr(gmail_commands, "_gmail", lambda **_: gmail)

    result = CliRunner().invoke(app, ["gmail", "forward", "M1", "sam@example.com"])

    assert result.exit_code == 1 and "plans.zip (26.0 MB)" in result.output
    service.users().messages().send.assert_not_called()


def test_co_outlook_forward_sends_and_saves(graph, monkeypatch):
    monkeypatch.setattr(outlook_commands, "_outlook", _outlook)

    result = CliRunner().invoke(app, ["outlook", "forward", "m1", "sam@example.com", "FYI", "--cc", "c@example.com"])
    assert result.exit_code == 0, result.output
    assert "Email forwarded to sam@example.com" in result.output and "Cc: c@example.com" in result.output
    assert graph.calls[-1][2]["comment"] == "<p>FYI</p>"

    result = CliRunner().invoke(app, ["outlook", "forward", "m1", "sam@example.com", "--draft"])
    assert result.exit_code == 0, result.output
    assert "https://outlook.example/d1" in result.output and "co outlook drafts" in result.output
