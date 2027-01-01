import asyncio
import base64
import json
from types import SimpleNamespace

from connectonion.network.host.ws_router.rem import handle_rem_answer

RAW = json.dumps([dict(name="notes.txt", data="YWJj")]).encode()


def test_same_connection_required_for_one_complete_turn(tmp_path):
    turns = []
    trusted = {"owner"}
    routes = dict(rem_root=tmp_path, trust_agent=SimpleNamespace(is_admin=trusted.__contains__),
                  ensure_bot_owner=lambda sid: sid == "bot-code",
                  bot_turn=lambda sid, text, **kw: turns.append((sid, text)))
    conn = dict(authenticated=True, signed_commands=True, agent_address="owner")
    other = dict(conn)

    async def run():
        async def ask(part=None, offset=0, connection=conn, bot="bots/code", total=len(RAW)):
            replies = []

            async def capture(msg):
                replies.append(msg)

            cmd = dict(type="REM_WORK", request_id="test", bot=bot)
            if part is None:
                cmd.update(action="bot_commit", text="Review")
            else:
                cmd.update(action="bot_upload", offset=offset, total=total,
                           part=base64.b64encode(part).decode())
            await handle_rem_answer(cmd, capture, connection, routes)
            return replies[0]

        assert not (await ask(b"x", total=4020001))["ok"]
        assert not (await ask(b"x"*262145, total=300000))["ok"]
        assert (await ask(RAW[:5]))["result"]["received"] == 5
        assert not (await ask(RAW[5:], 5, other))["ok"]
        assert not (await ask(RAW[5:], 6))["ok"]
        assert not (await ask())["ok"]
        assert not turns and not list(tmp_path.rglob("chat-files"))
        assert (await ask(RAW[:5]))["ok"]
        assert (await ask(RAW[5:], 5))["result"]["received"] == len(RAW)
        assert not (await ask(connection=other))["ok"]
        trusted.clear()
        assert not (await ask())["ok"]
        trusted.add("owner")
        assert not (await ask(bot="bots/other"))["ok"]
        assert not turns and not list(tmp_path.rglob("chat-files"))
        assert (await ask(RAW))["ok"]
        assert (await ask())["result"]["sent"]
        assert not (await ask())["ok"]
        assert len(turns) == 1 and turns[0][0] == "bot-code"
        assert next(tmp_path.rglob("notes.txt")).read_bytes() == b"abc"

    asyncio.run(run())
