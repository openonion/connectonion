"""co instagram: its page script, what it prints, and where it stops.

No test talks to Instagram. The page script runs in Node against a stand-in
page that refuses what the real website is known to refuse: a request without
the page's tokens, an unknown operation id, a missing variable. Field names
come from open-source clients of the same website, so these tests prove co
sends and reads that shape, not that Instagram still uses it.
"""

import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import instagram, instagram_web as web
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
ME = {"id": "111", "interop_messaging_user_fbid": "9111", "username": "me.ig"}
BOB = {"id": "222", "interop_messaging_user_fbid": "9222", "username": "bob"}
EVE = {"id": "333", "interop_messaging_user_fbid": "9333", "username": "eve"}
BOB_CHAT, GROUP_CHAT = "17840000000000001", "17840000000000002"


def message(number, sender, text="", **content):
    return {"message_id": f"mid.{number}", "sender_fbid": sender["interop_messaging_user_fbid"],
            "timestamp_ms": str(1798070400000 + number * 1000), "text_body": text or None,
            "content": {"__typename": "SlideMessageText", **content}}


def thread(chat_id, users, messages, title="", cursor=None, read_until=0):
    """A chat as the website sends it: messages newest first."""
    return {"as_ig_direct_thread": {
        "id": chat_id, "thread_title": title, "users": users, "viewer": ME,
        "last_activity_timestamp_ms": messages[-1]["timestamp_ms"],
        "slide_read_receipts": [{"participant_fbid": "9111", "watermark_timestamp_ms": str(read_until)}],
        "slide_messages": {"edges": [{"node": node} for node in reversed(messages)],
                           "page_info": {"has_next_page": cursor is not None, "end_cursor": cursor}}}}


BOBS = [message(1, BOB, "Lunch?"), message(2, ME, "Sure")]
GROUPS = [message(3, EVE, "", __typename="SlideMessageXMAContent",
                  xma={"title_text": "A reel", "target_url": "https://www.instagram.com/reel/abc/"})]
INBOX = {"get_slide_mailbox_for_iris_subscription": {
    "threads_by_folder": {"edges": [{"node": thread(BOB_CHAT, [BOB], BOBS, read_until=1798070402000)}]},
    "pinned_threads_v2": [thread(GROUP_CHAT, [BOB, EVE], GROUPS, title="Book Club")]}}


@pytest.fixture
def site(monkeypatch):
    """Answers by operation name, and every request made. Nothing reaches a browser."""
    calls, answers = [], {
        "PolarisDirectInboxQuery": INBOX,
        "IGDThreadDetailQuery": {"get_slide_thread_nullable": thread(BOB_CHAT, [BOB], BOBS, cursor="c:2")},
        "IGDMessageListOffMsysQuery": {"fetch__SlideThread": thread(BOB_CHAT, [], [message(0, BOB, "Hi")])},
        "IGDirectTextSendMutation": {"xig_direct_text_send_with_slide_messaging_response": {
            "message_id": "mid.new", "timestamp_ms": "1798070405000"}},
        "PolarisProfilePageContentQuery": {"user": {"username": "me.ig"}},
    }

    def run(args):
        calls.append(args)
        if args.get("path", "") is None:
            return {"viewer": "111", "path": "/"}
        answer = answers[args.get("operation") or "profile"]
        if isinstance(answer, dict) and "status" in answer:
            return {"viewer": "111", "path": "/api/graphql", **answer}
        return {"viewer": "111", "status": 200, "path": "/api/graphql", "text": json.dumps({"data": answer})}

    monkeypatch.setattr(web, "_on_instagram", lambda: True)
    monkeypatch.setattr(web, "_run", run)
    return calls, answers


def co(*args, **kwargs):
    result = runner.invoke(app, ["instagram", *args], **kwargs)
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


# -- reading -----------------------------------------------------------------

def test_the_inbox_lists_each_chat_once_newest_first_with_whole_ids(site):
    chats = co("inbox")
    assert [chat["id"] for chat in chats] == [GROUP_CHAT, BOB_CHAT]
    assert chats[1]["name"] == "bob" and chats[1]["unread"] is False
    assert chats[1]["last"] == {"id": "mid.2", "time": "2026-12-24T00:00:02Z", "from": "me.ig", "from_me": True,
                                "kind": "text", "text": "Sure"}
    assert chats[0]["unread"] is True and chats[0]["last"]["kind"] == "share"
    assert chats[0]["last"]["text"] == "A reel https://www.instagram.com/reel/abc/"
    assert len(site[0]) == 1


def test_a_chat_reads_oldest_first_and_older_messages_keep_their_senders_name(site):
    first = co("read", BOB_CHAT)
    assert [m["text"] for m in first["messages"]] == ["Lunch?", "Sure"]
    assert first["older"] == "c:2"
    older = co("read", BOB_CHAT, "--before", "c:2")
    assert older["messages"][0]["text"] == "Hi" and older["messages"][0]["from"] == "bob"
    assert older["older"] is None
    assert site[0][-1]["variables"]["after"] == "c:2"


def test_reading_never_asks_instagram_to_mark_anything(site):
    co("inbox"), co("read", "@bob"), co("check")
    assert not [call for call in site[0] if "Mutation" in (call.get("operation") or "")]


@pytest.mark.parametrize("kind,node", [
    ("photo", {"__typename": "SlideMessageImageContent"}),
    ("sticker", {"__typename": "SlideMessageStoreStickerContent"}),
    ("view-once", {"__typename": "SlideMessageRavenImageContent"}),
    ("other", {"__typename": "SlideMessageSomethingNew"}),
])
def test_a_message_without_words_says_what_it_is(kind, node):
    assert instagram._message(message(1, BOB, "", **node), {}, "111")["kind"] == kind


def test_check_names_the_account(site):
    assert co("check") == {"signed_in": True, "username": "me.ig", "id": "111"}


def test_a_profile_and_its_posts_are_short_records(site):
    calls, answers = site
    answers["profile"] = {"user": {"username": "cafe", "id": "5", "full_name": "Cafe", "biography": "Coffee",
                                   "edge_followed_by": {"count": 9}, "edge_follow": {"count": 2},
                                   "edge_owner_to_timeline_media": {"count": 1}, "is_private": False}}
    assert co("profile", "@cafe")["followers"] == 9
    assert calls[-1]["path"].endswith("?username=cafe")
    answers["PolarisProfilePostsTabContentQuery_connection"] = {
        "xdt_api__v1__feed__user_timeline_graphql_connection": {
            "edges": [{"node": {"code": "AbC", "pk": "7", "taken_at": 1798070400, "caption": {"text": "Open"},
                                "like_count": 3, "comment_count": 0}}],
            "page_info": {"has_next_page": True, "end_cursor": "next"}}}
    page = co("posts", "cafe", "-n", "1")
    assert page["older"] == "next"
    assert page["posts"] == [{"url": "https://www.instagram.com/p/AbC/", "id": "7", "time": "2026-12-24T00:00:00Z",
                              "caption": "Open", "likes": 3, "comments": 0}]


# -- sending -----------------------------------------------------------------

def test_send_previews_without_touching_the_browser(monkeypatch):
    monkeypatch.setattr(web, "_browser", lambda *a, **k: pytest.fail("a preview must not use the browser"))
    preview = co("send", "@bob", "On my way")
    assert preview["target"] == {"chat": "@bob"} and preview["body"] == {"text": "On my way"}


def test_send_reaches_the_persons_own_chat_and_not_a_group_they_are_in(site):
    assert co("send", "@Bob", "On my way", "--yes")["sent"] == "mid.new"
    call = site[0][-1]
    assert call["operation"] == "IGDirectTextSendMutation"
    assert call["variables"]["ig_thread_igid"] == BOB_CHAT
    assert call["variables"]["text"] == {"sensitive_string_value": "On my way"}


def test_two_sends_carry_different_numbers_so_the_second_is_not_dropped(site):
    for _ in range(2):
        co("send", BOB_CHAT, "ok", "--yes")
    numbers = [call["variables"]["offline_threading_id"] for call in site[0]]
    assert len(set(numbers)) == 2 and all(int(number) < 2 ** 63 for number in numbers)


def test_an_at_name_never_reaches_a_group_that_was_named_after_the_person(site):
    site[1]["PolarisDirectInboxQuery"] = {"get_slide_mailbox_for_iris_subscription": {
        "threads_by_folder": {"edges": [{"node": thread(GROUP_CHAT, [BOB, EVE], GROUPS, title="bob")}]}}}
    with pytest.raises(ExperimentError, match="starts no new ones"):
        co("send", "@bob", "a private thing", "--yes")
    assert len(site[0]) == 1


@pytest.mark.parametrize("name,said", [("eve", "starts no new ones"), ("Book", "starts no new ones"), ("@", "Name a chat")])
def test_a_name_that_is_no_chat_sends_nothing(site, name, said):
    with pytest.raises(ExperimentError, match=said):
        co("send", name, "hello", "--yes")
    assert not [call for call in site[0] if call.get("operation") == "IGDirectTextSendMutation"]


def test_a_name_two_chats_share_sends_nothing_and_lists_both(site):
    site[1]["PolarisDirectInboxQuery"] = {"get_slide_mailbox_for_iris_subscription": {
        "threads_by_folder": {"edges": [{"node": thread(chat, [BOB, EVE], GROUPS, title="Trip")}
                                        for chat in (BOB_CHAT, GROUP_CHAT)]}}}
    with pytest.raises(ExperimentError) as failure:
        co("send", "trip", "hello", "--yes")
    assert BOB_CHAT in str(failure.value) and GROUP_CHAT in str(failure.value)
    assert len(site[0]) == 1


def test_a_send_without_a_message_id_says_to_look_first(site):
    site[1]["IGDirectTextSendMutation"] = {"xig_direct_text_send_with_slide_messaging_response": None}
    with pytest.raises(ExperimentError, match="may or may not have been sent"):
        co("send", BOB_CHAT, "hello", "--yes")


def test_a_message_can_come_from_stdin_and_an_empty_one_is_refused(site):
    assert co("send", BOB_CHAT, "--input-file", "-", "--yes", input="two\nlines")["sent"]
    assert site[0][-1]["variables"]["text"] == {"sensitive_string_value": "two\nlines"}
    assert runner.invoke(app, ["instagram", "send", BOB_CHAT, " ", "--yes"]).exit_code == 2


# -- where it stops ----------------------------------------------------------

@pytest.mark.parametrize("answer,said", [
    ({"status": 200, "text": '{"error": 1357001, "errorSummary": "Log in"}'}, web.SIGNED_OUT),
    ({"status": 200, "text": 'for (;;);{"error": 1357004}'}, "Next: co instagram login"),
    ({"status": 200, "text": '{"errors": [{"code": 1675004, "message": "Rate limit exceeded"}]}'}, web.LIMITED),
    ({"status": 429, "text": "<html>"}, web.LIMITED),
    ({"status": 400, "text": '{"message": "feedback_required"}'}, web.LIMITED),
    ({"status": 400, "text": '{"message": "checkpoint_required"}'}, web.HUMAN_CHECK),
    ({"status": 200, "path": "/challenge/", "text": "<html>"}, web.HUMAN_CHECK),
    ({"status": 200, "path": "/accounts/login/", "text": "<html>"}, web.SIGNED_OUT),
    ({"status": 200, "text": '{"errors": [{"message": "The GraphQL document with ID 1 was not found."}]}'}, "retired"),
    ({"status": 200, "text": "<html>"}, "refused IGDirectTextSendMutation (HTTP 200)"),
    ({"status": 200, "text": '{"error": {"message": "odd"}, "data": null, "errors": [{"message": "Bad"}]}'}, "Bad"),
])
def test_each_refusal_has_its_own_sentence_and_is_never_retried(site, answer, said):
    site[1]["IGDirectTextSendMutation"] = answer
    with pytest.raises(ExperimentError) as failure:
        co("send", BOB_CHAT, "hello", "--yes")
    assert said in str(failure.value)
    assert len(site[0]) == 1


def test_a_complaint_beside_usable_data_does_not_hide_the_data(site):
    text = json.dumps({"data": INBOX, "errors": [{"message": "one field failed"}]}) + '\n{"label": "later part"}'
    site[1]["PolarisDirectInboxQuery"] = {"status": 200, "text": text}
    assert len(co("inbox")) == 2


def test_an_inbox_of_another_shape_is_an_error_not_an_empty_inbox(site):
    site[1]["PolarisDirectInboxQuery"] = {"something_else": {"a": 1}}
    with pytest.raises(ExperimentError, match="new shape"):
        co("inbox")


# -- the page script, run for real in Node -----------------------------------

STAND_IN = r"""
const script = require("fs").readFileSync(process.argv[2], "utf8");
const page = JSON.parse(process.argv[3]);
const tokens = '["DTSGInitialData",[],{"token":"dtsg-secret"},258],["LSD",[],{"token":"lsd-secret"},323],' +
  '["IGDMqttWebDeviceID",[],{"clientID":"device-1"},5],["CurrentUserInitialData",[],{"IG_USER_EIMU":"9111"},270]';
globalThis.location = { origin: page.origin || "https://www.instagram.com", pathname: page.path || "/" };
globalThis.document = { cookie: page.cookie, scripts: page.fresh ? [{ textContent: tokens }] : [] };
const seen = [];
const reply = (url, body, status = 200) => ({ url: "https://www.instagram.com" + url, redirected: url !== page.asked,
  status, text: async () => body });
globalThis.fetch = async (url, options = {}) => {
  page.asked = url;
  seen.push(url);
  if (url !== "/api/graphql") return url.startsWith("/api/") ? reply(url, '{"data":{"user":{"id":"5"}}}')
    : reply(page.sent_to || url, page.bare ? "<html></html>" : "<script>" + tokens + "</script>");
  const form = Object.fromEntries(options.body);
  const right = form.fb_dtsg === "dtsg-secret" && form.lsd === "lsd-secret" && form.av === "9111" &&
    options.headers["X-CSRFToken"] === "csrf-secret" && options.headers["X-FB-LSD"] === "lsd-secret";
  return right ? reply(url, JSON.stringify({ data: { echo: { id: form.doc_id, name: form.fb_api_req_friendly_name,
    variables: JSON.parse(form.variables) } } })) : reply(url, '{"error":1357001}');
};
eval(script)().then((answer) => console.log(JSON.stringify({ answer, seen })));
"""
COOKIE = "csrftoken=csrf-secret; ds_user_id=111"


@pytest.fixture
def page(monkeypatch, tmp_path):
    """The real page script, in Node, in a stand-in page; `seen` is what it fetched."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node to run the page script")
    runner_file = tmp_path / "page.js"
    runner_file.write_text(STAND_IN)
    state, seen, lines = {"cookie": COOKIE}, [], []

    def browser(line, tab=web.TAB):
        lines.append(line)
        words = shlex.split(line)
        if words[0] == "get_current_url":
            return 0, "https://www.instagram.com/"
        assert words[0] == "run_page_script" and Path(words[1]).stat().st_mode & 0o077 == 0
        done = subprocess.run([node, str(runner_file), words[1], json.dumps(state)], capture_output=True, text=True,
                              timeout=20)
        assert done.returncode == 0, done.stderr
        out = json.loads(done.stdout)
        seen.extend(out["seen"])
        return 0, json.dumps(out["answer"])

    monkeypatch.setattr(web, "_browser", browser)
    return state, seen, lines


@pytest.mark.parametrize("fresh,fetched", [(True, ["/api/graphql"]), (False, ["/direct/inbox/", "/api/graphql"])])
def test_the_page_sends_its_own_tokens_and_reads_the_page_again_only_when_it_must(page, fresh, fetched):
    state, seen, _ = page
    state["fresh"] = fresh
    echo = web.inbox()["data"]["echo"]
    assert echo["name"] == "PolarisDirectInboxQuery" and echo["id"] == web.OPERATIONS["PolarisDirectInboxQuery"]
    assert echo["variables"]["device_id_for_iris_subscription"] == "device-1"
    assert seen == fetched


def test_a_message_reaches_the_page_whole_and_never_the_command_line(page):
    text = "quote \" backslash \\ line\nbreak </script> 你好 🎉 $(id)"
    assert web.send(BOB_CHAT, text)["data"]["echo"]["variables"]["text"]["sensitive_string_value"] == text
    assert not any("你好" in line or "quote" in line for line in page[2])
    script = next(shlex.split(line)[1] for line in page[2] if line.startswith("run_page_script"))
    assert not Path(script).exists()


@pytest.mark.parametrize("state,said,fetched", [
    ({"cookie": ""}, web.SIGNED_OUT, []),
    ({"origin": "https://example.com"}, web.SIGNED_OUT, []),
    ({"path": "/challenge/action/"}, web.HUMAN_CHECK, []),
    ({"sent_to": "/accounts/login/"}, web.SIGNED_OUT, ["/direct/inbox/"]),
    ({"bare": True}, "no longer has what this command reads", ["/direct/inbox/"]),
])
def test_a_page_that_cannot_answer_stops_before_any_message_request(page, state, said, fetched):
    page[0].update(state)
    with pytest.raises(ExperimentError) as failure:
        web.send(BOB_CHAT, "hello")
    assert said in str(failure.value)
    assert page[1] == fetched


def test_no_secret_of_the_page_comes_back_to_python(page, monkeypatch):
    answers = []
    real = web._run
    monkeypatch.setattr(web, "_run", lambda args: answers.append(real(args)) or answers[-1])
    web.inbox(), web.profile("cafe"), web.viewer()
    assert not re.search("dtsg-secret|lsd-secret|csrf-secret", json.dumps(answers))


# -- signing in --------------------------------------------------------------

def test_login_opens_its_own_free_tab_and_leaves_the_sign_in_to_the_person(monkeypatch):
    lines = []

    def browser(line, tab=web.TAB):
        lines.append((line, tab))
        return 0, "https://www.instagram.com/" if line == "get_current_url" else "{}"

    monkeypatch.setattr(web, "_browser", browser)
    answer = co("login")
    assert answer["signed_in"] is False and "co instagram check" in answer["next"]
    assert lines[1][0].startswith("tab open instagram ") and lines[2] == ("go_to https://www.instagram.com/", "instagram")


def test_a_browser_that_will_not_open_says_why(monkeypatch):
    monkeypatch.setattr(web, "_browser", lambda line, tab=None: (6, "running on another engine; co browser close"))
    with pytest.raises(ExperimentError, match="another engine"):
        co("inbox")
