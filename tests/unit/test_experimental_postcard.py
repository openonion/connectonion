"""`co postcard` (#4279), offline: a stand-in for Lob, invented people, pictures drawn here."""

import io
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, postcard
from connectonion.cli.main import app

runner = CliRunner()
CARD = "psc_5c002b86ce47537a"
ADA = {"name": "Ada Example", "address_line1": "210 King St", "address_city": "San Francisco", "address_state": "CA",
       "address_zip": "94107", "address_country": "US"}
BO = {"name": "Bo Example", "address_line1": "1 Example St", "address_city": "Sydney", "address_country": "AU"}


@pytest.fixture
def lob(monkeypatch, tmp_path):
    """Lob, answering with lob.card; lob.calls holds every request."""
    lob = SimpleNamespace(calls=[], keys={"LOB_TEST_KEY": "test_1", "LOB_LIVE_KEY": "live_1"}, trouble=None, pdf=b"%PDF-1.7 both",
                          card={"id": CARD, "status": "rendered", "to": {"name": "ADA EXAMPLE"},
                                "url": "https://lob-assets.com/postcards/x.pdf",
                                "send_date": (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()})

    def respond(method, url, **kwargs):
        lob.calls.append((method, url, kwargs))
        if isinstance(lob.trouble, Exception):
            raise lob.trouble
        return lob.trouble or httpx.Response(200, json=lob.card)

    @contextmanager
    def stream(method, url, **kwargs):
        yield httpx.Response(200, content=lob.pdf)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(postcard.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: lob.keys.get(name))
    monkeypatch.chdir(tmp_path)
    Image.new("RGB", (4000, 3000), "navy").save("beach.jpg")
    for name, address in (("ada", ADA), ("bo", BO)):
        (tmp_path / f"{name}.json").write_text(json.dumps(address), encoding="utf-8")
    return lob


def send(*more, front="beach.jpg", message="Thank you!", to="ada.json"):
    return runner.invoke(app, ["postcard", "send", "--front", front, "--message", message, "--to", to, *more])


def ok(result):
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(result) -> str:
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_a_preview_uses_the_test_key_and_saves_both_sides(lob, tmp_path):
    seen = ok(send())
    assert seen["preview"] and seen["body"]["to"] == {"name": "ADA EXAMPLE"}
    assert {call[2]["auth"] for call in lob.calls} == {("test_1", "")}
    assert (tmp_path / "postcard.pdf").read_bytes() == lob.pdf


def test_yes_sends_one_card_with_the_live_key(lob, tmp_path):
    seen = ok(send("--yes"))
    method, _, sent = lob.calls[0]
    assert (method, len(lob.calls), sent["auth"]) == ("POST", 1, ("live_1", ""))
    assert sent["data"]["to[address_zip]"] == "94107" and sent["data"]["size"] == "4x6"
    assert seen["id"] == CARD and seen["cancel_before"] and not (tmp_path / "postcard.pdf").exists()
    assert "live_1" not in json.dumps(seen)


def test_the_picture_has_the_size_that_is_printed(lob):
    ok(send("--yes"))
    picture = Image.open(io.BytesIO(lob.calls[0][2]["files"]["front"][1]))
    assert picture.size == (1875, 1275)


def test_the_colours_of_a_phone_photo_keep_their_profile(lob):
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.new("RGB", (4000, 3000)).save("phone.jpg", icc_profile=profile)
    ok(send("--yes", front="phone.jpg"))
    assert Image.open(io.BytesIO(lob.calls[0][2]["files"]["front"][1])).info["icc_profile"] == profile


def test_a_tall_photo_is_turned_and_says_so(lob):
    Image.new("RGB", (3000, 4000)).save("tall.jpg")
    assert ok(send(front="tall.jpg"))["body"]["photo"]["turned_on_its_side"] is True


def test_the_same_card_has_the_same_key_and_another_message_another(lob):
    for message in ("Hi", "Hi", "Hello"):
        ok(send("--yes", message=message))
    first, again, other = (call[2]["headers"]["Idempotency-Key"] for call in lob.calls)
    assert first == again != other


@pytest.mark.parametrize("name", ["LOB_TEST_KEY", "LOB_LIVE_KEY"])
def test_keys_in_each_others_place_stop_before_any_request(lob, name):
    lob.keys = {"LOB_TEST_KEY": "live_1", "LOB_LIVE_KEY": "test_1"}
    assert name in refused(send(*(["--yes"] if name == "LOB_LIVE_KEY" else [])))
    assert lob.calls == []


def test_a_card_abroad_needs_a_return_address_in_the_us(lob):
    assert "return address in the US" in refused(send(to="bo.json"))
    assert "return address in the US" in refused(send("--from", "bo.json", to="bo.json"))
    assert lob.calls == []
    ok(send("--from", "ada.json", to="bo.json"))
    assert lob.calls[0][2]["data"]["from[address_state]"] == "CA"


@pytest.mark.parametrize("change, says", [
    ({"address_country": None}, "address_country"), ({"address_country": "Australia"}, "longer than"),
    ({"address_country": "us"}, "capital letters"), ({"address_zip": None}, "address_zip"), ({"name": None}, "name"),
    ({"zip": "94107"}, "these names"), ({"name": "A" * 41}, "longer than")])
def test_an_address_that_could_go_wrong_is_refused(lob, tmp_path, change, says):
    (tmp_path / "ada.json").write_text(json.dumps({**ADA, **change}), encoding="utf-8")
    assert says in refused(send("--yes"))
    assert lob.calls == []


@pytest.mark.parametrize("message, fits", [("walk home " * 44, True), ("walk home " * 70, False), ("好" * 200, True),
                                           ("好" * 300, False), ("a\n" * 30, False), ("  ", False)])
def test_a_message_must_fit_beside_the_address(lob, message, fits):
    result = send(message=message)
    assert ok(result) if fits else "other half of the card" in refused(result)


def test_the_message_is_text_and_never_markup(lob):
    ok(send(message="<img src=x> & co"))
    assert "&lt;img src=x&gt; &amp; co" in lob.calls[0][2]["data"]["back"]


def test_a_picture_that_would_print_badly_or_is_none_is_refused(lob, tmp_path):
    Image.new("RGB", (640, 480)).save("small.jpg")
    assert "too small" in refused(send(front="small.jpg"))
    assert "no picture" in refused(send(front="ada.json"))
    assert "no such file" in refused(send(front="gone.jpg"))


def test_a_card_that_lob_cannot_draw_says_why(lob):
    lob.card |= {"status": "failed", "failure_reason": {"failure_reason": "invalid_file", "remediation": "Send a JPG"}}
    assert "invalid_file. Next: Send a JPG" in refused(send())


@pytest.mark.parametrize("url", ["http://lob-assets.com/x.pdf", "https://192.168.1.1/x.pdf", None])
def test_the_drawing_is_fetched_from_lob_only(lob, url):
    lob.card["url"] = url
    assert "no link" in refused(send())


def test_no_answer_says_that_repeating_is_safe(lob):
    lob.trouble = httpx.ReadTimeout("slow")
    assert "one card" in refused(send("--yes"))


def test_cancel_waits_for_yes_and_explains_a_card_at_the_printer(lob):
    assert ok(runner.invoke(app, ["postcard", "cancel", CARD]))["preview"] and lob.calls == []
    assert ok(runner.invoke(app, ["postcard", "cancel", CARD, "--yes"])) == {"id": CARD, "cancelled": True}
    lob.trouble = httpx.Response(422, json={"error": {"message": "cannot be deleted", "code": "not_deletable"}})
    assert "at the printer" in refused(runner.invoke(app, ["postcard", "cancel", CARD, "--yes"]))


def test_status_says_whether_it_can_still_be_stopped(lob):
    assert ok(runner.invoke(app, ["postcard", "status", CARD]))["can_be_cancelled"] is True
    lob.card["send_date"] = "2026-01-01T00:00:00.000Z"
    assert ok(runner.invoke(app, ["postcard", "status", CARD]))["can_be_cancelled"] is False
