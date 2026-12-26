"""`co docusign` and `co esign` (#4293), offline: nobody is contacted before --yes, and nobody is left out."""

import base64
import hashlib
import hmac
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pypdf import PdfWriter
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
TEMPLATE = "11111111-2222-3333-4444-555555555555"
DRAFT = "99999999-2222-3333-4444-555555555555"
SAM, ANA = "Sam Lee <sam@example.com>", "Ana Wu <ana@example.com>"


def person(role, order, name="", email="", status="created"):
    return {"roleName": role, "routingOrder": str(order), "name": name, "email": email, "status": status}


@pytest.fixture
def net(monkeypatch, tmp_path):
    """Both makers, with answers a test can replace. net.calls holds method, path and body."""
    secret = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = tmp_path / "key.pem"
    pem.write_bytes(secret.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                         serialization.NoEncryption()))
    account = {"account_id": "acc", "is_default": True, "account_name": "Trial", "base_uri": "https://demo.docusign.net"}
    people = {"signers": [person("Tenant", 1), person("Landlord", 2)], "recipientCount": "2"}
    envelope = {"status": "created", "emailSubject": "Lease", "envelopeDocuments": [
        {"name": "Lease.pdf", "type": "content"}, {"name": "Summary", "type": "summary"}],
        "recipients": {"signers": [person("Landlord", 2, "Ana Wu", "ana@example.com"),
                                   person("Tenant", 1, "Sam Lee", "sam@example.com")]}}
    done = lambda **data: httpx.Response(200, json={"code": 0, "message": "成功", "data": data})
    net = SimpleNamespace(calls=[], envelope=envelope, account=account, people=people, settings={
        "DOCUSIGN_INTEGRATION_KEY": "client", "DOCUSIGN_USER_ID": "user", "DOCUSIGN_PRIVATE_KEY_FILE": str(pem),
        "ESIGN_APP_ID": "7438000000", "ESIGN_APP_SECRET": "very-secret"})
    net.answers = {
        "/oauth/token": lambda: httpx.Response(200, json={"access_token": "tok", "expires_in": 3600}),
        "/oauth/userinfo": lambda: httpx.Response(200, json={"accounts": [net.account]}),
        f"/templates/{TEMPLATE}": lambda: httpx.Response(200, json={"name": "Flat lease", "recipients": net.people}),
        "/templates": lambda: httpx.Response(200, json={"envelopeTemplates": [
            {"templateId": TEMPLATE, "name": "Flat lease", "recipients": net.people}], "totalSetSize": "7"}),
        f"/envelopes/{DRAFT}": lambda: httpx.Response(200, json=net.envelope),
        "/envelopes": lambda: httpx.Response(201, json={"envelopeId": DRAFT, "status": "created"}),
        "/v3/files/file-upload-url": lambda: done(fileId="f1", fileUploadUrl="https://upload.example.com/f1"),
        "/v3/files/f1": lambda: done(fileStatus=2),
        "/v3/sign-flow/create-by-file": lambda: done(signFlowId="flow1"),
        "/v3/sign-flow/flow1/detail": lambda: done(signFlowStatus=1, signFlowDescription="签署中", signers=[
            {"psnSigner": {"psnName": "张三", "psnAccount": {"accountMobile": "13800000000"}}, "signStatus": 2},
            {"psnSigner": {"psnName": "李四", "psnAccount": {"accountMobile": "13900000000"}}, "signStatus": 1}]),
        "/f1": lambda: httpx.Response(200, json={}),
    }

    def respond(method, url, **kwargs):
        net.calls.append((method, url, kwargs))
        return next(answer for part, answer in net.answers.items() if url.endswith(part))()

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "put", lambda url, **kwargs: respond("PUT", url, **kwargs))
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: net.settings.get(name))
    monkeypatch.setattr(api, "_token_cache", lambda: (tmp_path / "tokens.json", {}))
    return net


@pytest.fixture
def contract(tmp_path):
    pdf = PdfWriter()
    for _ in range(3):
        pdf.add_blank_page(595, 842)
    pdf.write(tmp_path / "contract.pdf")
    return str(tmp_path / "contract.pdf")


def co(*args):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = runner.invoke(app, list(args))
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    assert "Next:" in str(result.exception)
    return str(result.exception)


def writes(net) -> list:
    return [url for method, url, _ in net.calls if method != "GET" and "/oauth/" not in url]


def test_templates_show_the_roles_to_fill_and_how_many_there_are(net):
    found = co("docusign", "templates", "--demo")
    assert [role["role"] for role in found["templates"][0]["roles"]] == ["Tenant", "Landlord"]
    assert found["found_in_all"] == 7


def test_prepare_makes_a_draft_and_never_sends(net):
    made = co("docusign", "prepare", TEMPLATE, "--to", f"Tenant={SAM}", "--to", f"Landlord={ANA}", "--demo")
    assert made["draft"] == DRAFT and made["next"].endswith("--demo")
    assert net.calls[-1][2]["json"] == {"templateId": TEMPLATE, "status": "created", "templateRoles": [
        {"roleName": "Tenant", "name": "Sam Lee", "email": "sam@example.com"},
        {"roleName": "Landlord", "name": "Ana Wu", "email": "ana@example.com"}]}


@pytest.mark.parametrize("to, says", [
    ([f"Tenant={SAM}"], "Landlord"),
    ([SAM], "say which role"),
    ([f"Buyer={SAM}"], "Tenant, Landlord"),
    ([f"Tenant={SAM}", f"Tenant={ANA}"], "once each"),
    (["Tenant=sam@example.com"], "printed under the signature"),
])
def test_an_empty_or_unclear_role_stops_before_a_draft_is_made(net, to, says):
    assert says in refused("docusign", "prepare", TEMPLATE, *[part for one in to for part in ("--to", one)])
    assert writes(net) == []


def test_a_single_open_role_needs_no_role_name(net):
    net.people["signers"][1] = person("Landlord", 2, "Ana Wu", "ana@example.com")
    assert co("docusign", "prepare", TEMPLATE, "--to", SAM)["to"][0]["roleName"] == "Tenant"


def test_send_shows_people_in_order_and_contacts_nobody_without_yes(net):
    shown = co("docusign", "send", DRAFT)
    assert [one["email"] for one in shown["target"]["people"]] == ["sam@example.com", "ana@example.com"]
    assert shown["target"]["documents"] == ["Lease.pdf"]
    assert "emails sam@example.com right away" in shown["note"]
    assert writes(net) == []


def test_send_with_yes_sends_once_and_says_who_was_emailed(net):
    assert co("docusign", "send", DRAFT, "--yes")["emailed_now"] == ["sam@example.com"]
    assert [kwargs["json"] for method, _, kwargs in net.calls if method == "PUT"] == [{"status": "sent"}]


def test_a_contract_already_sent_is_not_sent_again(net):
    net.envelope["status"] = "sent"
    assert "co docusign status" in refused("docusign", "send", DRAFT, "--yes")
    assert writes(net) == []


def test_status_says_whose_turn_it_is_and_which_email_came_back(net):
    net.envelope["recipients"] = {"signers": [person("A", 1, "Sam Lee", "s@example.com", "completed"),
                                              person("B", 2, "Ana Wu", "a@example.com", "delivered"),
                                              person("C", 2, "Bo Tan", "b@example.com", "autoresponded")]}
    found = co("docusign", "status", DRAFT)
    assert found["waiting_for"] == ["Ana Wu"]
    assert "came back" in found["people"][2]["status"]


def test_the_first_sign_in_gives_the_user_a_link_to_agree(net):
    net.answers["/oauth/token"] = lambda: httpx.Response(400, json={"error": "consent_required"})
    said = refused("docusign", "templates", "--demo")
    link = urlparse(said.split(" ")[-1])
    assert (link.hostname, link.path) == ("account-d.docusign.com", "/oauth/auth")
    assert parse_qs(link.query)["client_id"] == ["client"]


def test_the_token_never_goes_to_an_address_outside_docusign(net):
    net.account["base_uri"] = "https://docusign.net.example.com"
    assert "outside docusign.net" in refused("docusign", "templates")
    assert {urlparse(url).hostname for _, url, _ in net.calls} == {"account.docusign.com"}


def test_an_id_that_is_not_one_is_refused_before_anything_is_read(net):
    refused("docusign", "prepare", "../users", "--to", SAM)
    assert net.calls == []


def test_an_answer_that_is_a_web_page_is_no_traceback(net):
    net.answers[f"/envelopes/{DRAFT}"] = lambda: httpx.Response(200, text="<html>")
    assert "something other than JSON" in refused("docusign", "status", DRAFT)


def test_esign_uploads_nothing_without_yes(net, contract):
    shown = co("esign", "send", contract, "--to", "+86 138 0000 0000", "--name", "张三")
    assert shown["target"]["to"] == "13800000000" and shown["target"]["pages"] == 3
    assert net.calls == []


def test_esign_lets_the_signer_choose_the_place_unless_one_is_given(net, contract):
    co("esign", "send", contract, "--to", "13800000000", "--yes")
    co("esign", "send", contract, "--to", "13800000000", "--at", "3,300,120", "--yes")
    free, fixed = [json.loads(kwargs["content"])["signers"][0]["signFields"][0]["normalSignFieldConfig"]
                   for _, url, kwargs in net.calls if url.endswith("create-by-file")]
    assert free == {"autoSign": False, "freeMode": True}
    assert fixed["signFieldPosition"] == {"positionPage": "3", "positionX": 300, "positionY": 120}


def test_esign_signs_each_request_over_the_bytes_it_sends(net, contract):
    co("esign", "send", contract, "--to", "13800000000", "--demo", "--yes")
    _, url, kwargs = net.calls[0]
    digest = base64.b64encode(hashlib.md5(kwargs["content"]).digest()).decode()
    text = f"POST\n*/*\n{digest}\napplication/json\n\n/v3/files/file-upload-url"
    expected = base64.b64encode(hmac.new(b"very-secret", text.encode(), hashlib.sha256).digest()).decode()
    assert url == "https://smlopenapi.esign.cn/v3/files/file-upload-url"
    assert kwargs["headers"]["X-Tsign-Open-Ca-Signature"] == expected
    assert "very-secret" not in str(kwargs)


@pytest.mark.parametrize("args", [["--to", "12345"], ["--to", "13800000000", "--at", "4,1,1"],
                                  ["--to", "13800000000", "--at", "last"]])
def test_esign_refuses_a_wrong_number_or_a_page_that_is_not_there(net, contract, args):
    refused("esign", "send", contract, *args, "--yes")
    assert net.calls == []


def test_esign_takes_only_a_readable_pdf(net, tmp_path):
    (tmp_path / "contract.docx").write_text("hello", encoding="utf-8")
    assert "not a readable PDF" in refused("esign", "send", str(tmp_path / "contract.docx"), "--to", "13800000000")


def test_esign_contacts_nobody_when_the_file_cannot_be_prepared(net, contract):
    net.answers["/v3/files/f1"] = lambda: httpx.Response(200, json={"code": 0, "data": {"fileStatus": 3}})
    assert "Nobody was contacted" in refused("esign", "send", contract, "--to", "13800000000", "--yes")
    assert not any(url.endswith("create-by-file") for url in writes(net))


def test_esign_status_says_who_has_signed(net):
    found = co("esign", "status", "flow1")
    assert found["status"] == "waiting for signatures"
    assert [(one["name"], one["signed"]) for one in found["signers"]] == [("张三", True), ("李四", False)]


def test_esign_repeats_a_refusal_without_the_secret(net):
    net.answers["/v3/sign-flow/flow1/detail"] = lambda: httpx.Response(401, json={"code": 401, "message": "bad very-secret"})
    said = refused("esign", "status", "flow1")
    assert "--demo" in said and "very-secret" not in said
