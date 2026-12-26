"""`co appstore` (#4287), offline: answers in the shape of Apple's OpenAPI file, and a key made for each run."""

import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
PRIVATE = ec.generate_private_key(ec.SECP256R1())
PEM = PRIVATE.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
BODY = "".join(PEM.splitlines()[1:-1])
FRIENDS, OTHER_APPS = "group-2", "group-9"


def thing(kind, at, points=None, **attributes):
    return {"type": kind, "id": at, "attributes": attributes, "relationships": {
        name: {"data": data} for name, data in (points or {}).items()}}


def many(*data, total=None, included=()):
    return {"data": list(data), "included": list(included), "meta": {"paging": {"total": total or len(data), "limit": 50}}}


def tester(at, email, *groups):
    return thing("betaTesters", at, {"betaGroups": [{"type": "betaGroups", "id": one} for one in groups]},
                 email=email, firstName="Kim", state="INSTALLED")


@pytest.fixture
def apple(monkeypatch):
    """App Store Connect. apple.answers maps (method, path) to an answer; apple.sent holds every write."""
    build = {"build": {"type": "builds", "id": "b1"}}
    apple = SimpleNamespace(settings={"APPSTORE_KEY_ID": "2X9R4HXF34", "APPSTORE_PRIVATE_KEY": BODY}, asked=[], sent=[])
    apple.answers = {
        "apps": many(thing("apps", "1", name="Onion", bundleId="ai.onion"),
                     thing("apps", "2", name="Onion Pro", bundleId="ai.onion.pro")),
        "builds": many(thing("builds", "b1", {"preReleaseVersion": {"type": "preReleaseVersions", "id": "v"},
                                              "buildBetaDetail": {"type": "buildBetaDetails", "id": "b1"}},
                             version="57", processingState="VALID", expired=False), total=23, included=[
            thing("preReleaseVersions", "v", version="1.4"),
            thing("buildBetaDetails", "b1", internalBuildState="IN_BETA_TESTING", externalBuildState="IN_BETA_REVIEW")]),
        "betaGroups": many(thing("betaGroups", "group-1", name="Team", isInternalGroup=True),
                           thing("betaGroups", FRIENDS, name="Friends", isInternalGroup=False)),
        "betaTesters": many(tester("t1", "kim@example.com", FRIENDS, OTHER_APPS)),
        "builds/b1/betaBuildLocalizations": many(thing("betaBuildLocalizations", "l1", locale="en-US", whatsNew="Old")),
        "apps/1/betaFeedbackScreenshotSubmissions": many(thing(
            "x", "s1", build, createdDate="2026-12-23T10:00:00Z", comment="Cut off", email="kim@example.com",
            screenshots=[{"url": "https://example.com/a.png"}]), included=[thing("builds", "b1", version="57")]),
        "apps/1/betaFeedbackCrashSubmissions": many(thing(
            "x", "c1", build, createdDate="2026-12-24T10:00:00Z", comment="Crashed", email="kim@example.com")),
        "betaFeedbackCrashSubmissions/c1/crashLog": {"data": thing("betaCrashLogs", "c1", logText="SIGABRT\n")},
    }

    def respond(method, url, headers, params, json, **kwargs):
        assert url.startswith("https://api.appstoreconnect.apple.com/v1/")
        path = url.split("/v1/")[1]
        apple.token = headers["Authorization"].split()[1]
        apple.asked.append((path, params))
        if method != "GET":
            apple.sent.append((method, path, json["data"]))
            return httpx.Response(204)
        answer = apple.answers[path]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: apple.settings.get(name))
    return apple


def co(*args, **kwargs):
    result = runner.invoke(app, ["appstore", *args], **kwargs)
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def opened(token):
    """The token's two parts, after its signature has been checked with the public key."""
    head, claims, signature = token.split(".")
    raw = base64.urlsafe_b64decode(signature + "==")
    assert len(raw) == 64
    PRIVATE.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                                f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    return [json.loads(base64.urlsafe_b64decode(part + "==")) for part in (head, claims)]


def test_a_personal_key_signs_as_user_for_less_than_twenty_minutes(apple):
    co("apps")
    head, claims = opened(apple.token)
    assert head == {"alg": "ES256", "kid": "2X9R4HXF34", "typ": "JWT"}
    assert (claims["sub"], claims["aud"], "iss" in claims) == ("user", "appstoreconnect-v1", False)
    assert 0 < claims["exp"] - claims["iat"] <= 1200


def test_a_team_key_signs_with_its_issuer(apple):
    apple.settings["APPSTORE_ISSUER_ID"] = "57246542"
    co("apps")
    claims = opened(apple.token)[1]
    assert claims["iss"] == "57246542" and "sub" not in claims


@pytest.mark.parametrize("saved", [PEM, PEM.replace("\n", "\\n"), PEM.replace("\n", " ")])
def test_the_whole_file_works_as_a_key_too(apple, saved):
    apple.settings["APPSTORE_PRIVATE_KEY"] = saved
    assert co("apps")["apps"][0] == {"name": "Onion", "bundle_id": "ai.onion", "id": "1"}


def test_a_missing_or_wrong_key_says_how_to_save_it_and_is_not_repeated(apple):
    apple.settings["APPSTORE_PRIVATE_KEY"] = "bm90IGEga2V5"
    said = co("apps")
    assert "not the key" in said and "grep -v" in said and "bm90IGEga2V5" not in said
    del apple.settings["APPSTORE_PRIVATE_KEY"]
    assert "is missing" in co("apps")
    assert apple.asked == []


def test_a_refused_key_names_the_issuer_and_never_shows_key_or_token(apple):
    apple.answers["apps"] = httpx.Response(401, json={"errors": [{"title": "NOT_AUTHORIZED", "detail": "Bad token."}]})
    said = co("apps")
    assert "Bad token." in said and "APPSTORE_ISSUER_ID" in said
    assert BODY not in said and apple.token not in said


def test_builds_of_the_app_with_exactly_that_bundle_id(apple):
    answer = co("builds", "ai.onion", "-n", "1")
    [build] = answer["builds"]
    assert (build["version"], build["build"], build["for_team"], build["for_others"]) == (
        "1.4", "57", "IN_BETA_TESTING", "IN_BETA_REVIEW")
    assert answer["more"] == 22
    assert apple.asked[-1][1]["filter[app]"] == "1"


def test_an_app_that_only_begins_the_same_is_never_taken(apple):
    assert "0 apps" in co("builds", "ai.oni")
    assert "0 apps" in co("testers", "Oni")


def test_testers_name_only_the_groups_of_this_app(apple):
    answer = co("testers", "Onion")
    assert answer["testers"] == [{"email": "kim@example.com", "state": "INSTALLED", "name": "Kim", "groups": ["Friends"]}]
    assert answer["groups"][0] == {"name": "Team", "team_only": True}


def test_a_new_tester_is_shown_first_and_added_with_yes(apple):
    add = ["add-tester", "ai.onion", "sam@example.com", "--group", "friends", "--first-name", "Sam"]
    preview = co(*add)
    assert "sends this person an email" in preview["note"] and preview["target"]["group"] == "Friends"
    assert apple.sent == []
    co(*add, "--yes")
    [(method, path, data)] = apple.sent
    assert (method, path, data["attributes"]) == ("POST", "betaTesters", {"email": "sam@example.com", "firstName": "Sam"})
    assert data["relationships"]["betaGroups"]["data"] == [{"type": "betaGroups", "id": FRIENDS}]


def test_somebody_who_tests_another_app_joins_the_group_with_the_same_record(apple):
    apple.answers["betaTesters"] = many(tester("t2", "Lee@example.com", OTHER_APPS))
    co("add-tester", "ai.onion", "lee@example.com", "--group", "Friends", "--yes")
    assert apple.sent == [("POST", f"betaGroups/{FRIENDS}/relationships/betaTesters", [{"type": "betaTesters", "id": "t2"}])]


def test_nobody_is_invited_twice(apple):
    assert co("add-tester", "ai.onion", "kim@example.com", "--group", "Friends", "--yes")["already_in_group"]
    assert apple.sent == []


def test_a_wrong_address_or_group_stops_before_anything_is_sent(apple):
    assert "not an email address" in co("add-tester", "ai.onion", "a@b.com,c@d.com", "--group", "Friends", "--yes")
    assert apple.asked == []
    assert "It has: Team, Friends" in co("add-tester", "ai.onion", "sam@example.com", "--group", "Family", "--yes")
    assert apple.sent == []


def test_notes_are_read_previewed_and_replaced(apple):
    assert co("notes", "b1") == {"notes": {"en-US": "Old"}}
    preview = co("notes", "b1", "--input-file", "-", input="New\n")
    assert preview["body"] == "New" and "'Old'" in preview["note"]
    assert apple.sent == []
    co("notes", "b1", "--input-file", "-", "--yes", input="New\n")
    assert apple.sent == [("PATCH", "betaBuildLocalizations/l1", {
        "type": "betaBuildLocalizations", "id": "l1", "attributes": {"whatsNew": "New"}})]


def test_notes_in_a_new_language_are_added(apple):
    co("notes", "b1", "--input-file", "-", "--language", "de-DE", "--yes", input="Neu")
    [(method, path, data)] = apple.sent
    assert (method, path, data["attributes"]) == ("POST", "betaBuildLocalizations", {"locale": "de-DE", "whatsNew": "Neu"})


def test_the_language_is_never_guessed_and_empty_notes_are_refused(apple):
    assert "is empty" in co("notes", "b1", "--input-file", "-", "--yes", input=" \n")
    apple.answers["builds/b1/betaBuildLocalizations"] = many()
    assert "--language" in co("notes", "b1", "--input-file", "-", "--yes", input="New")
    assert apple.sent == []


def test_feedback_is_one_list_newest_first_without_the_senders(apple):
    answer = co("feedback", "ai.onion")
    assert [(one["kind"], one["comment"]) for one in answer["feedback"]] == [("crash", "Crashed"), ("screenshot", "Cut off")]
    assert answer["feedback"][1]["screenshots"] == ["https://example.com/a.png"]
    assert "kim@example.com" not in json.dumps(answer)
    assert co("feedback", "ai.onion", "-n", "1")["more"] == 1


def test_a_crash_log_is_plain_text(apple):
    result = runner.invoke(app, ["appstore", "crash-log", "c1"])
    assert result.stdout.startswith("SIGABRT")
