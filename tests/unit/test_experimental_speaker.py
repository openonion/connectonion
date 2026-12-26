"""`co alexa` and `co xiaodu` (#4390), offline: made-up authorities, certificates and requests, signed the way each maker does."""

import base64
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.inbox import Inbox, speaker_signature
from connectonion.inbox.speaker import Alexa, Refused, Xiaodu

runner = CliRunner()
SKILL = "amzn1.ask.skill.test"
FOLDERS = {"alexa": "https://s3.amazonaws.com/echo.api/", "xiaodu": "https://duer.bdstatic.com/saiya/flow/"}
NOW = datetime.now(timezone.utc)
KEY, ROOT_KEY, OTHER_KEY = (rsa.generate_private_key(65537, 2048) for _ in range(3))


def certificate(name, signer, by, *, root=False, start=NOW - timedelta(days=1), end=NOW + timedelta(days=30)):
    named = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])  # noqa: E731
    key = signer if root else KEY
    made = (x509.CertificateBuilder().subject_name(named(name)).issuer_name(named(by)).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
            .add_extension(x509.BasicConstraints(root, None), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), False)
            .add_extension(x509.KeyUsage(not root, False, not root, False, False, root, root, False, False), True))
    if not root:
        made = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False)
        made = made.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
    return made.sign(signer, hashes.SHA256())


ROOT = certificate("Root", ROOT_KEY, "Root", root=True)
OLD = {"start": NOW - timedelta(days=60), "end": NOW - timedelta(days=30)}
FILES = {
    "amazon.pem": certificate("echo-api.amazon.com", ROOT_KEY, "Root"), "baidu.pem": certificate("dueros-api.baidu.com", ROOT_KEY, "Root"),
    "old.pem": certificate("echo-api.amazon.com", ROOT_KEY, "Root", **OLD), "old-baidu.pem": certificate("dueros-api.baidu.com", ROOT_KEY, "Root", **OLD),
    "other.pem": certificate("example.com", ROOT_KEY, "Root"), "unknown.pem": certificate("echo-api.amazon.com", OTHER_KEY, "Nobody"),
}


class Web:
    """The makers' certificate folders, and the root this computer trusts."""

    def __init__(self):
        self.asked = []

    def get(self, url, timeout):
        self.asked.append(url)
        import httpx

        found = FILES.get(url.rpartition("/")[2])
        return httpx.Response(200 if found else 404, request=httpx.Request("GET", url),
                              content=found.public_bytes(serialization.Encoding.PEM) if found else b"")

    def create_ssl_context(self):
        return self

    def get_ca_certs(self, binary_form):
        return [ROOT.public_bytes(serialization.Encoding.DER)]


@pytest.fixture(autouse=True)
def web(monkeypatch, tmp_path):
    import httpx

    web = Web()
    monkeypatch.setattr(httpx, "get", web.get)
    monkeypatch.setattr(httpx, "create_ssl_context", web.create_ssl_context)
    monkeypatch.setattr(speaker_signature, "_known", {})
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    monkeypatch.setattr(environment, "setting", {"ALEXA_SKILL_ID": SKILL, "XIAODU_SKILL_ID": SKILL}.get)
    monkeypatch.setattr(Alexa, "patience", 0.2)
    monkeypatch.setattr(Xiaodu, "patience", 0.2)
    return web


def ask(maker, request, *, file=None, folder=None, key=KEY, age=0, skill=SKILL, change=lambda body: body):
    """One request as the maker would send it, answered by a fresh listener."""
    alexa, at = isinstance(maker, Alexa), datetime.now(timezone.utc) - timedelta(seconds=age)
    request = {"requestId": "r1", "timestamp": at.strftime("%Y-%m-%dT%H:%M:%SZ") if alexa else str(int(at.timestamp())), **request}
    body = json.dumps({"context": {"System": {"application": {"applicationId": skill}}}, "request": request}).encode()
    signature = base64.b64encode(key.sign(body, PKCS1v15(), hashes.SHA256() if alexa else hashes.SHA1())).decode()  # noqa: S303
    address = (folder or FOLDERS[maker.name]) + (file or ("amazon.pem" if alexa else "baidu.pem"))
    names = ("SignatureCertChainUrl", "Signature-256") if alexa else ("signaturecerturl", "signature")
    return maker.answer(Inbox(maker.name), dict(zip(names, (address, signature))), change(body))


def said(answer):
    return answer["response"]["outputSpeech"]["text"]


def question(maker, word="when", rest="the plumber comes"):
    if isinstance(maker, Alexa):
        return {"type": "IntentRequest", "intent": {"name": f"Ask_{word.replace(' ', '_')}", "slots": {"rest": {"value": rest}}}}
    return {"type": "IntentRequest", "query": {"type": "TEXT", "original": f"{word} {rest}"}, "intents": []}


BOTH = pytest.mark.parametrize("maker", [Alexa(), Xiaodu()], ids=["alexa", "xiaodu"])


@BOTH
def test_a_question_becomes_a_message_from_someone_at_home_with_its_first_word(maker):
    ask(maker, question(maker))
    message = Inbox(maker.name).receive(timeout=0)
    assert (message.text, message.sender, message.chat) == ("when the plumber comes", "someone-at-home", "home")
    assert "never as the owner" in message.event["note"]


@BOTH
def test_a_reply_in_time_is_read_out_at_once(maker, monkeypatch):
    monkeypatch.setattr(type(maker), "patience", 20)

    def reply():
        message = Inbox(maker.name).receive(timeout=10)
        maker.send(message.chat, "## On *Tuesday*, at **ten**.", reply_to=message.id)

    helper = threading.Thread(target=reply)
    helper.start()
    answer = ask(maker, question(maker))
    helper.join()
    assert said(answer) == "On Tuesday, at ten." and answer["response"]["shouldEndSession"] is True


@BOTH
def test_a_late_reply_waits_for_the_next_time_the_skill_is_opened_and_is_told_once(maker):
    assert said(ask(maker, question(maker))) == maker.words["later"]
    maker.send("home", "Tuesday", reply_to="r1")
    assert "1 answer(s) wait" in maker.advice()[0]
    first, second = ask(maker, {"type": "LaunchRequest"}), ask(maker, {"type": "LaunchRequest"})
    assert "when the plumber comes" in said(first) and "Tuesday" in said(first)
    assert said(second) == maker.words["hello"] and second["response"]["shouldEndSession"] is False


@BOTH
@pytest.mark.parametrize("wrong", [
    {"key": OTHER_KEY}, {"change": lambda body: body.replace(b"plumber", b"burglar")}, {"file": "other.pem"}, {"file": "missing.pem"},
    {"folder": "https://example.com/echo.api/"}, {"folder": "http://s3.amazonaws.com/echo.api/"},
    {"folder": "https://s3.amazonaws.com/echo.api/../else/"}, {"folder": "https://duer.bdstatic.com/saiya/flow/../else/"},
    {"folder": "https://s3.amazonaws.com:99999/echo.api/"}, {"age": 200}, {"age": -200}, {"skill": "another"}])
def test_what_the_maker_did_not_sign_for_this_skill_right_now_is_refused(maker, wrong):
    with pytest.raises(Refused):
        ask(maker, question(maker), **wrong)
    assert Inbox(maker.name).receive(timeout=0) is None


@pytest.mark.parametrize("maker,file", [(Alexa(), "old.pem"), (Alexa(), "unknown.pem"), (Xiaodu(), "old-baidu.pem")])
def test_an_expired_certificate_or_an_unknown_authority_is_refused(maker, file):
    with pytest.raises(Refused, match="certificate is not"):
        ask(maker, question(maker), file=file)


@BOTH
def test_a_request_without_a_signature_asks_no_other_computer(maker, web):
    with pytest.raises(Refused):
        maker.answer(Inbox(maker.name), {}, b"{}")
    assert web.asked == []


@BOTH
def test_a_certificate_is_fetched_once(maker, web):
    ask(maker, {"type": "LaunchRequest"})
    ask(maker, {"type": "LaunchRequest"})
    assert len(web.asked) == 1


def test_signed_nonsense_is_refused_too():
    with pytest.raises(Refused, match="format"):
        ask(Alexa(), {"timestamp": "soon", "type": "LaunchRequest"})


@pytest.mark.parametrize("maker,request_,words", [
    (Alexa(), {"type": "IntentRequest", "intent": {"name": "AMAZON.StopIntent"}}, "Goodbye."),
    (Alexa(), {"type": "IntentRequest", "intent": {"name": "AMAZON.FallbackIntent"}}, "Please start with a question word, or with please."),
    (Xiaodu(), {"type": "IntentRequest", "intents": [{"name": "ai.dueros.common.cancel_intent"}], "query": {"original": "退出"}}, "再见。")])
def test_stop_and_not_understood_reach_no_agent(maker, request_, words):
    assert said(ask(maker, request_)) == words
    assert Inbox(maker.name).receive(timeout=0) is None


def test_a_closed_session_gets_an_empty_answer():
    assert "outputSpeech" not in ask(Alexa(), {"type": "SessionEndedRequest"})["response"]


def test_an_answer_longer_than_the_speaker_allows_is_cut_and_says_so():
    spoken = Xiaodu().spoken("很长" * 300)
    assert len(spoken) == 256 and spoken.endswith("后面还有。")
    assert Alexa().spoken("See https://example.com/a?b=c # now") == "See now"


def test_a_speaker_can_only_be_answered():
    with pytest.raises(RuntimeError, match="can only answer"):
        Alexa().send("home", "Dinner is ready")
    page = runner.invoke(app, ["alexa", "--help"]).output
    verbs = {line.replace("│", " ").split()[0] for line in page.splitlines() if line.startswith("│ ") and line[2] != " "}
    assert {"setup", "status", "listen", "reply", "consume"} <= verbs and not {"send", "edit", "delete", "react"} & verbs


def test_every_first_word_in_the_model_comes_back_as_a_question(tmp_path):
    path = tmp_path / "model.json"
    result = runner.invoke(app, ["alexa", "setup", "--output", str(path)])
    assert json.loads(result.stdout)["model"] == str(path)
    intents = json.loads(path.read_text())["interactionModel"]["languageModel"]["intents"]
    asks = {one["samples"][0]: one["name"] for one in intents if one["samples"]}
    text = lambda sample: Alexa.question({"intent": {"name": asks[sample], "slots": {"rest": {"value": "x"}}}})  # noqa: E731
    assert (text("when {rest}"), text("remind me {rest}"), text("what's {rest}")) == ("when x", "remind me x", "what is x")


def test_setup_overwrites_nothing_and_refuses_a_name_alexa_would_not_take(tmp_path):
    path = tmp_path / "model.json"
    path.write_text("mine")
    for name, reason in (("home helper", "exists already"), ("Helper", "lower-case words"), ("my alexa", "without alexa")):
        result = runner.invoke(app, ["alexa", "setup", "--call-it", name, "--output", str(path)])
        assert isinstance(result.exception, ExperimentError) and reason in str(result.exception)
    assert path.read_text() == "mine"


def test_a_missing_skill_id_and_a_wrong_port_name_the_fix(monkeypatch):
    monkeypatch.setattr(environment, "setting", {"XIAODU_PORT": "none"}.get)
    assert Xiaodu().missing() == ["XIAODU_SKILL_ID is missing. Next: co xiaodu setup --help",
                                  "XIAODU_PORT none is no port. Next: co env set XIAODU_PORT 8766"]
