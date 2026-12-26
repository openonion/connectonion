"""`co http` (#4314), offline: two made-up hosts, and a search for the key in everything that comes out."""

import base64
import html
import json
import logging
from types import SimpleNamespace
from urllib.parse import quote, quote_plus

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
KEY = 'sk-T0p/S3cr"t&key+42'
HOST = "https://api.acme.test"
OTHER = "https://files.other.test"


def written(key):
    """The ways in which a server may write a key back."""
    lower = key.replace("/", "%2f").replace('"', "%22").replace("&", "%26").replace("+", "%2b")
    return [key, lower, quote(key, safe=""), quote_plus(key), html.escape(key), json.dumps(key)[1:-1],
            json.dumps(key)[1:-1].replace("/", "\\/"), base64.b64encode(key.encode()).decode().rstrip("="),
            base64.b64encode(f"{key}:".encode()).decode().rstrip("=")]


@pytest.fixture
def web(monkeypatch, tmp_path):
    """api.acme.test repeats what it was sent; a test can replace its answers. web.seen holds every request."""
    web = SimpleNamespace(seen=[], answers={}, settings={"ACME_API_KEY": KEY}, folder=tmp_path / "work", said="")

    def respond(request):
        web.seen.append(request)
        answer = web.answers.get(f"{request.url.scheme}://{request.url.host}{request.url.path}")
        if isinstance(answer, Exception):
            raise answer
        return answer or httpx.Response(200, json={"url": str(request.url), "headers": dict(request.headers),
                                                   "body": request.content.decode()})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: web.settings.get(name))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    web.folder.mkdir()
    monkeypatch.chdir(web.folder)
    return web


def run(*args):
    result = runner.invoke(app, ["http", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["http", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def sent_with_key(request):
    return any(one in f"{request.url} {dict(request.headers)}" for one in written(KEY))


@pytest.mark.parametrize("form, where", [
    ("bearer", ("authorization", f"Bearer {KEY}")), ("header:X-API-Key", ("x-api-key", KEY)),
    ("basic", ("authorization", "Basic " + base64.b64encode(f"{KEY}:".encode()).decode())),
])
def test_the_key_goes_out_in_a_header_and_comes_back_as_its_name(web, form, where):
    run("allow", "ACME_API_KEY", "api.acme.test", "--as", form)
    answer = run("get", f"{HOST}/orders")
    assert web.seen[0].headers[where[0]] == where[1]
    assert answer["key_sent"] == "ACME_API_KEY" and "[ACME_API_KEY]" in answer["body"]["headers"][where[0]]


def test_a_key_in_the_address_joins_what_is_already_there(web):
    run("allow", "ACME_API_KEY", "api.acme.test", "--as", "query:api_key")
    run("get", f"{HOST}/orders?page=2")
    assert dict(web.seen[0].url.params) == {"page": "2", "api_key": KEY}


@pytest.mark.parametrize("form", ["bearer", "basic", "header:X-API-Key", "query:api_key"])
def test_the_key_is_in_nothing_that_the_command_leaves_behind(web, tmp_path, caplog, form):
    caplog.set_level(logging.DEBUG)
    everything = "\n".join(written(KEY))
    web.answers = {
        f"{HOST}/text": httpx.Response(200, text=everything),
        f"{HOST}/json": httpx.Response(200, json={"key": KEY}),
        f"{HOST}/escaped": httpx.Response(200, text='{"key": "' + "".join(f"\\u{ord(one):04x}" for one in KEY) + '"}'),
        f"{HOST}/type": httpx.Response(200, text=everything, headers={"content-type": f"text/{KEY}"}),
        f"{HOST}/refused": httpx.Response(401, json={"error": f"bad token {KEY}"}),
        f"{HOST}/away": httpx.Response(302, headers={"location": f"{OTHER}/x?key={quote(KEY, safe='')}"}),
        f"{HOST}/broken": httpx.ReadError(f"lost {KEY}"),
        f"{HOST}/long": httpx.Response(200, text=(everything + "\n") * 500),
        f"{HOST}/picture": httpx.Response(200, content=b"\x89PNG\0" + everything.encode()),
    }
    (web.folder / "order.json").write_text('{"n": 1}')
    results = [runner.invoke(app, ["http", "allow", "ACME_API_KEY", "api.acme.test", "--as", form])]
    results += [runner.invoke(app, ["http", "get", address]) for address in web.answers]
    results += [runner.invoke(app, ["http", "post", f"{HOST}/{path}", "--input-file", "order.json", *yes])
                for path in ("echo", "refused", "away") for yes in ([], ["--yes"])]
    assert sum(map(sent_with_key, web.seen)) == 12
    left = [f"{one.output} {one.exception}" for one in results] + [caplog.text]
    left += [path.read_bytes().decode("latin-1") for path in tmp_path.rglob("*") if path.is_file()]
    assert len(list(web.folder.glob("http-*"))) == 2
    for one in written(KEY):
        assert not [text for text in left if one in text], one


def test_the_password_of_a_login_is_hidden_when_it_comes_back_alone(web):
    web.settings["ACME_API_KEY"] = "maker:p4ss-word"
    run("allow", "ACME_API_KEY", "api.acme.test", "--as", "basic")
    web.answers[f"{HOST}/me"] = httpx.Response(200, text="hello maker, your password is p4ss-word")
    assert run("get", f"{HOST}/me")["body"] == "hello maker, your password is [ACME_API_KEY]"


@pytest.mark.parametrize("form", ["bearer", "header:X-API-Key", "query:api_key"])
def test_a_redirect_to_another_host_arrives_without_the_key(web, form):
    run("allow", "ACME_API_KEY", "api.acme.test", "--as", form)
    web.answers[f"{HOST}/away"] = httpx.Response(302, headers={"location": f"{OTHER}/file"})
    answer = run("get", f"{HOST}/away", "--header", "X-Team: 7")
    assert [sent_with_key(one) for one in web.seen] == [True, False]
    assert "x-team" not in web.seen[1].headers and OTHER in answer["note"]


def test_the_key_does_not_come_back_when_the_other_host_redirects_home(web):
    run("allow", "ACME_API_KEY", "api.acme.test")
    web.answers = {f"{HOST}/away": httpx.Response(302, headers={"location": f"{OTHER}/back"}),
                   f"{OTHER}/back": httpx.Response(302, headers={"location": f"{HOST}/delete-everything"})}
    run("get", f"{HOST}/away")
    assert [sent_with_key(one) for one in web.seen] == [True, False, False]


def test_a_redirect_that_carries_the_key_in_its_address_is_not_followed(web):
    run("allow", "ACME_API_KEY", "api.acme.test", "--as", "query:api_key")
    web.answers[f"{HOST}/away"] = httpx.Response(302, headers={"location": f"{OTHER}/x?api_key={quote(KEY, safe='')}"})
    assert "Nothing was sent there" in failure("get", f"{HOST}/away")
    assert len(web.seen) == 1


def test_a_redirect_on_the_same_host_keeps_the_key(web):
    run("allow", "ACME_API_KEY", "api.acme.test")
    web.answers[f"{HOST}/old"] = httpx.Response(301, headers={"location": "/new"})
    assert "note" not in run("get", f"{HOST}/old")
    assert [sent_with_key(one) for one in web.seen] == [True, True]


@pytest.mark.parametrize("address", ["https://acme.test/x", "https://api.acme.test:8443/x", "http://api.acme.test/x",
                                     "https://api.acme.test.evil.test/x"])
def test_the_key_goes_to_the_exact_host_only(web, address):
    run("allow", "ACME_API_KEY", "api.acme.test")
    assert run("get", address)["key_sent"] is None
    assert not sent_with_key(web.seen[0])


def test_a_refusal_without_a_key_says_which_command_allows_one(web):
    web.answers[f"{HOST}/orders"] = httpx.Response(401, json={"error": "who are you"})
    assert f"co http allow <KEY_NAME> {HOST} --as bearer" in failure("get", f"{HOST}/orders")


def test_a_host_has_one_key_and_a_key_has_one_host(web):
    web.settings["NEW_API_KEY"] = "sk-another-one"
    run("allow", "ACME_API_KEY", "api.acme.test")
    assert run("allow", "NEW_API_KEY", "api.acme.test")["replaced"][0]["key"] == "ACME_API_KEY"
    run("allow", "NEW_API_KEY", "files.other.test")
    assert [(one["key"], one["host"]) for one in run("keys")] == [("NEW_API_KEY", OTHER)]
    run("forget", "NEW_API_KEY")
    assert run("keys") == []


@pytest.mark.parametrize("host", ["http://api.acme.test", "http://8.8.8.8", "http://10.evil.test", "api.acme.test/v1",
                                  "https://user:pass@api.acme.test"])
def test_a_host_that_would_expose_the_key_is_refused(web, host):
    failure("allow", "ACME_API_KEY", host)
    assert run("keys") == []


@pytest.mark.parametrize("value", [KEY + "\n", "sk-é1234", "abc"])
def test_a_key_that_could_not_be_sent_or_hidden_is_refused_without_being_quoted(web, value):
    web.settings["ACME_API_KEY"] = value
    said = failure("allow", "ACME_API_KEY", "api.acme.test")
    assert "co env set ACME_API_KEY" in said and value.strip() not in said


def test_a_write_previews_and_then_sends_once(web):
    run("allow", "ACME_API_KEY", "api.acme.test")
    (web.folder / "order.json").write_text('{"item": "a pen"}')
    preview = run("post", f"{HOST}/orders", "--input-file", "order.json")
    assert (preview["preview"], preview["body"]) == (f"POST {HOST}/orders", {"item": "a pen"}) and not web.seen
    run("post", f"{HOST}/orders", "--input-file", "order.json", "--yes")
    assert [(one.method, json.loads(one.content)) for one in web.seen] == [("POST", {"item": "a pen"})]


@pytest.mark.parametrize("answer", [httpx.ReadTimeout("timed out"), httpx.Response(307, headers={"location": f"{OTHER}/x"})])
def test_a_write_that_ends_unclear_is_not_repeated_or_redirected(web, answer):
    web.answers[f"{HOST}/orders"] = answer
    assert "look before you repeat it" in failure("post", f"{HOST}/orders", "--yes")
    assert len(web.seen) == 1


def test_a_long_answer_goes_to_a_file_with_how_it_begins(web):
    web.answers[f"{HOST}/orders"] = httpx.Response(200, json=[{"id": number} for number in range(5000)])
    answer = run("get", f"{HOST}/orders")
    [saved] = web.folder.iterdir()
    assert (answer["saved"], answer["bytes"]) == (str(saved), saved.stat().st_size) and "body" not in answer
    assert saved.suffix == ".json" and len(json.loads(saved.read_text())) == 5000 and answer["begins"].startswith('[{"id"')


def test_what_the_answer_is_counts_and_not_what_it_claims_to_be(web):
    web.answers = {f"{HOST}/page": httpx.Response(200, text="<p>Log in</p>", headers={"content-type": "application/json"}),
                   f"{HOST}/data": httpx.Response(200, text='{"ok": true}'),
                   f"{HOST}/latin": httpx.Response(200, content=b"caf\xe9", headers={"content-type": "text/plain; charset=latin-1"})}
    assert [run("get", address)["body"] for address in web.answers] == ["<p>Log in</p>", {"ok": True}, "café"]


@pytest.mark.parametrize("header", ["Authorization: Bearer x", "cookie: a=b", "Host: files.other.test", "X-Team", "X-Team: 7\r\nHost: b"])
def test_a_header_that_holds_a_key_or_is_broken_is_refused_before_anything_is_sent(web, header):
    assert "co http allow" in failure("get", f"{HOST}/orders", "--header", header)
    assert not web.seen


def test_a_strange_answer_is_shown_and_not_a_crash(web):
    run("allow", "ACME_API_KEY", "api.acme.test")
    web.answers = {
        f"{HOST}/charset": httpx.Response(200, content=b"fine", headers={"content-type": "text/plain; charset=hex"}),
        f"{HOST}/nested": httpx.Response(200, text="[" * 15000),
        f"{HOST}/half": httpx.Response(200, text='{"name": "\\ud83d"}')}
    assert [run("get", address)["body"] for address in web.answers] == ["fine", "[" * 15000, {"name": "?"}]
