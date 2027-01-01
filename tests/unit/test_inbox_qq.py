"""Unit tests for the QQ inbox provider.

LLM-Note: Tests for connectonion.inbox.qq

What it tests:
- Private, group, guild-channel and guild-direct events become Messages whose chat says how to answer
- The gateway session: identify, heartbeat, resume, and what each of QQ's close codes leads to
- send(): the path and body per kind of chat, a new number per answer, QQ's words without the secret
- check()/missing(), and that `co qq` has the inbox verbs beside its own `send`

No network: the socket and requests are fakes.
"""

import asyncio
import json
import re

import pytest
from typer.testing import CliRunner
from websockets.exceptions import ConnectionClosedError
from websockets.frames import Close

from connectonion.cli.main import app
from connectonion.inbox import ListenerStopped, Unreachable, provider
from connectonion.inbox import qq as qq_module
from connectonion.inbox.qq import INTENTS, QQ, BadCredentials, Dropped, Refused
from connectonion.inbox.store import Inbox

SECRET = "very-secret-value"
PRIVATE = {"id": "ROBOT1.0_a", "content": " is the report ready? ", "timestamp": "2026-12-28T15:00:00+08:00",
           "author": {"user_openid": "U1"}}
GROUP = {"id": "ROBOT1.0_b", "content": " status?", "timestamp": "2026-12-28T15:00:00+08:00", "group_openid": "G1",
         "author": {"member_openid": "M1", "username": "Ellis"}}
HELLO = {"op": 10, "d": {"heartbeat_interval": 45000}}
READY = {"op": 0, "s": 1, "t": "READY", "d": {"session_id": "S1", "user": {"id": "9", "username": "opsbot"}}}


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("QQ_BOT_APP_ID", "1024")
    monkeypatch.setenv("QQ_BOT_SECRET", SECRET)
    value = QQ()
    value._token, value._token_until = "tok-1", float("inf")
    return value


@pytest.fixture
def box(tmp_path):
    return Inbox("qq", home=tmp_path / "qq")


class FakeSocket:
    """Plays `frames`, then closes with `code` (None: a clean end)."""

    def __init__(self, frames, code=None):
        self.frames, self.code, self.sent, self.closed = [json.dumps(f) for f in frames], code, [], False

    async def send(self, value):
        self.sent.append(json.loads(value))

    async def close(self):
        self.closed = True

    async def recv(self):
        if self.frames:
            return self.frames.pop(0)
        raise ConnectionClosedError(Close(self.code, "") if self.code else None, None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.frames and self.code is None:
            raise StopAsyncIteration
        return await self.recv()


class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload


def event(kind, data, seq=2):
    return {"op": 0, "s": seq, "t": kind, "d": data}


def play(bot, box, frames, code=None):
    socket = FakeSocket(frames, code)
    with pytest.raises(Dropped) as dropped:
        asyncio.run(bot._session(socket, box, raw=False))
    return socket, dropped.value.code


def stored(box):
    return [json.loads(p.read_text()) for p in box.unread()]


class TestAnEventBecomesAMessage:
    def test_a_private_message(self, bot):
        record = bot.to_message("C2C_MESSAGE_CREATE", PRIVATE).to_dict()
        assert (record["id"], record["chat"], record["chat_type"]) == ("ROBOT1.0_a", "user:U1", "direct")
        assert (record["text"], record["mentioned"]) == ("is the report ready?", True)
        assert record["at"] == "2026-12-28T07:00:00Z"

    def test_a_group_message_is_addressed_only_when_it_ats_the_bot(self, bot):
        at = bot.to_message("GROUP_AT_MESSAGE_CREATE", GROUP)
        assert (at.chat, at.chat_type, at.sender, at.sender_name) == ("group:G1", "group", "M1", "Ellis")
        assert at.mentioned is True
        assert bot.to_message("GROUP_MESSAGE_CREATE", GROUP).mentioned is False
        assert bot.to_message("GROUP_MESSAGE_CREATE", {**GROUP, "mentions": [{"is_you": True}]}).mentioned is True

    def test_guild_channel_and_guild_direct_message(self, bot):
        data = {**PRIVATE, "author": {"id": "7", "username": "Ellis"}, "channel_id": "C1", "guild_id": "D1"}
        assert bot.to_message("AT_MESSAGE_CREATE", data).chat == "channel:C1"
        direct = bot.to_message("DIRECT_MESSAGE_CREATE", data)
        assert (direct.chat, direct.chat_type) == ("dm:D1", "direct")

    def test_a_voice_message_carries_qqs_transcript(self, bot):
        voice = {"content_type": "voice", "url": "https://qq.example/v.silk", "filename": "v.silk"}
        heard = bot.to_message("C2C_MESSAGE_CREATE", {
            **PRIVATE, "content": "", "attachments": [{**voice, "asr_refer_text": "ship it"}]})
        assert (heard.text, heard.kind, heard.transcribed) == ("ship it", "audio", True)
        unheard = bot.to_message("C2C_MESSAGE_CREATE", {**PRIVATE, "content": "", "attachments": [voice]})
        assert (unheard.text, unheard.transcribed) == ("[audio]", False)
        assert unheard.attachments[0]["url"] == "https://qq.example/v.silk"

    def test_a_picture_with_words_keeps_the_words(self, bot):
        message = bot.to_message("C2C_MESSAGE_CREATE", {
            **PRIVATE, "attachments": [{"content_type": "image/png", "url": "https://qq.example/p", "size": 9}]})
        assert (message.kind, message.text) == ("image", "is the report ready?")

    def test_a_quoted_message_is_kept_without_guessing_who_wrote_it(self, bot):
        message = bot.to_message("C2C_MESSAGE_CREATE", {
            **PRIVATE, "message_type": 103, "msg_elements": [{"msg_idx": "REFIDX_1", "content": "Report v2"}]})
        assert (message.quoted["text"], message.quoted["from_me"]) == ("Report v2", None)

    def test_bots_other_events_and_empty_messages_are_skipped(self, bot):
        assert bot.to_message("AT_MESSAGE_CREATE", {**PRIVATE, "author": {"id": "7", "bot": True}}) is None
        assert bot.to_message("GROUP_ADD_ROBOT", GROUP) is None
        assert bot.to_message("C2C_MESSAGE_CREATE", {**PRIVATE, "content": ""}) is None


class TestTheSession:
    def test_it_identifies_then_writes_and_remembers_where_it_was(self, bot, box):
        socket, _ = play(bot, box, [HELLO, READY, event("C2C_MESSAGE_CREATE", PRIVATE, 5)])
        assert socket.sent[0] == {"op": 2, "d": {"token": "QQBot tok-1", "intents": INTENTS[0], "shard": [0, 1]}}
        assert [m["id"] for m in stored(box)] == ["ROBOT1.0_a"]
        assert (bot._session_id, bot._seq) == ("S1", 5)

    def test_the_next_connection_resumes_and_a_repeat_is_dropped(self, bot, box):
        play(bot, box, [HELLO, READY, event("C2C_MESSAGE_CREATE", PRIVATE, 5), {"op": 7}])
        socket, _ = play(bot, box, [HELLO, event("C2C_MESSAGE_CREATE", PRIVATE, 6)])
        assert socket.sent[0] == {"op": 6, "d": {"token": "QQBot tok-1", "session_id": "S1", "seq": 5}}
        assert len(stored(box)) == 1

    def test_a_message_that_could_not_be_written_is_asked_for_again(self, bot, box, monkeypatch):
        def full(*args, **kwargs):
            raise OSError("disk full")
        monkeypatch.setattr(box, "deliver", full)
        with pytest.raises(OSError):
            asyncio.run(bot._session(FakeSocket([HELLO, READY, event("C2C_MESSAGE_CREATE", PRIVATE, 5)]), box,
                                     raw=False))
        assert bot._seq == 1

    def test_an_unreadable_event_is_one_log_line(self, bot, box):
        play(bot, box, [HELLO, READY, event("C2C_MESSAGE_CREATE", {**PRIVATE, "timestamp": "soon"}, 5),
                        event("GROUP_AT_MESSAGE_CREATE", GROUP, 6)])
        assert [m["id"] for m in stored(box)] == ["ROBOT1.0_b"]

    def test_a_refused_session_starts_over_and_keeps_qqs_reason(self, bot, box):
        bot._session_id, bot._seq = "OLD", 40
        _, code = play(bot, box, [HELLO, {"op": 9, "d": False}], code=4014)
        assert (code, bot._session_id, bot._seq) == (4014, "", None)

    def test_the_heartbeat_sends_the_last_number_and_closes_a_silent_line(self, bot):
        socket = FakeSocket([])
        bot._seq = 12
        asyncio.run(bot._beat(socket, 0))        # nobody answers the first one
        assert socket.sent == [{"op": 1, "d": 12}]
        assert socket.closed


class TestAfterAClose:
    @pytest.mark.parametrize("code,kept", [(None, "S1"), (4009, "S1"), (4008, "S1"), (4006, ""), (4900, "")])
    def test_which_codes_keep_the_session(self, bot, box, code, kept):
        bot._session_id = "S1"
        bot._after_close(box, code)
        assert bot._session_id == kept

    def test_a_refused_token_is_replaced(self, bot, box):
        bot._after_close(box, 4004)
        assert bot._token_until == 0

    def test_it_asks_for_fewer_kinds_then_stops(self, bot, box):
        for expected in range(1, len(INTENTS)):
            bot._after_close(box, 4014)
            assert bot._hello_back()["d"]["intents"] == INTENTS[expected]
        with pytest.raises(ListenerStopped, match="no message events"):
            bot._after_close(box, 4014)

    @pytest.mark.parametrize("code,words", [(4914, "withdrawn"), (4915, "banned"), (4012, "code 4012")])
    def test_codes_no_reconnect_can_fix_stop_the_listener(self, bot, box, code, words):
        with pytest.raises(ListenerStopped, match=words):
            bot._after_close(box, code)

    def test_a_wrong_secret_stops_the_listener(self, bot, box, monkeypatch):
        bot._token_until = 0
        monkeypatch.setattr(qq_module.requests, "request", lambda *a, **k: Response(
            {"code": 100016, "message": f"invalid appid or secret {SECRET}"}))
        with pytest.raises(ListenerStopped) as stopped:
            bot.run(box)
        assert "invalid appid or secret" in str(stopped.value) and SECRET not in str(stopped.value)


class TestSend:
    @pytest.fixture
    def posts(self, monkeypatch, tmp_path):
        made = []
        monkeypatch.setattr(qq_module, "Inbox", lambda name: Inbox(name, home=tmp_path / "qq"))
        monkeypatch.setattr(qq_module.requests, "request", lambda method, url, **k: made.append(
            (method, url, k["json"])) or Response({"id": "sent-1"}))
        return made

    @pytest.mark.parametrize("chat,path", [("user:U1", "v2/users/U1"), ("group:G1", "v2/groups/G1"),
                                           ("channel:C1", "channels/C1"), ("dm:D1", "dms/D1")])
    def test_each_kind_of_chat_has_its_own_path(self, bot, posts, chat, path):
        assert bot.send(chat, "On it") == "sent-1"
        method, url, body = posts[0]
        assert (method, url, body["content"]) == ("POST", f"https://api.sgroup.qq.com/{path}/messages", "On it")

    def test_a_second_answer_gets_a_new_number_and_a_retry_does_not(self, bot, posts, box):
        bot.send("group:G1", "one", reply_to="M")
        box.record_sent(chat="group:G1", text="one", reply_to="M", error="broken", by="reply")
        bot.send("group:G1", "one", reply_to="M")
        box.record_sent(chat="group:G1", text="one", reply_to="M", provider_id="s1", by="reply")
        bot.send("group:G1", "two", reply_to="M")
        assert [body["msg_seq"] for _, _, body in posts] == [1, 1, 2]
        assert posts[0][2] == {"content": "one", "msg_id": "M", "msg_type": 0, "msg_seq": 1}

    def test_an_id_without_its_kind_is_refused_before_the_network(self, bot, posts):
        with pytest.raises(RuntimeError, match="co qq chats"):
            bot.send("G1", "hi")
        assert posts == []

    def test_qqs_refusal_is_repeated_without_the_token(self, bot, monkeypatch):
        monkeypatch.setattr(qq_module.requests, "request", lambda *a, **k: Response(
            {"code": 304023, "message": "limit reached tok-1"}, 403))
        with pytest.raises(Refused) as refused:
            bot.send("user:U1", "hi")
        assert "limit reached" in str(refused.value) and "tok-1" not in str(refused.value)


class TestSetup:
    def test_each_missing_key_is_named(self, monkeypatch, tmp_path):
        monkeypatch.setattr(qq_module, "setting", lambda name: None)
        assert [p.split()[0] for p in QQ().check()] == ["QQ_BOT_APP_ID", "QQ_BOT_SECRET"]

    def test_the_token_is_fetched_once_and_renewed_when_old(self, bot, monkeypatch):
        bot._token_until = 0
        asked = []
        monkeypatch.setattr(qq_module.requests, "request", lambda method, url, **k: asked.append(url) or Response(
            {"access_token": f"tok-{len(asked)}", "expires_in": "7200"}))
        assert bot._access_token() == bot._access_token() == "tok-1"
        bot._token_until = 0
        assert bot._access_token() == "tok-2"

    def test_no_network_is_not_a_wrong_key(self, bot, monkeypatch):
        def offline(*args, **kwargs):
            raise qq_module.requests.ConnectionError("no route")
        monkeypatch.setattr(qq_module.requests, "request", offline)
        assert "Could not reach QQ" in bot.check()[0]
        assert not issubclass(Unreachable, BadCredentials)

    def test_co_qq_has_the_inbox_verbs_and_its_own_send(self):
        assert provider("qq").name == "qq"
        page = CliRunner().invoke(app, ["qq", "--help"]).output
        for verb in ("listen", "receive", "reply", "consume", "chats"):
            assert verb in page
        sending = CliRunner().invoke(app, ["qq", "send", "--help"], env={"COLUMNS": "200"}).output
        assert "--input-file" in re.sub(r"\x1b\[[0-9;]*m", "", sending)      # CI colours the page
