"""co figma export: one request for all images, and nothing on this computer lost."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import download as download_module
from connectonion.cli.main import app

HOST = "https://images.example.com/"
LINK = "https://www.figma.com/design/KEY/App?node-id=1-2&t=abc"


@pytest.fixture
def figma(monkeypatch, tmp_path):
    """Figma as a dictionary of drawn nodes; .asked holds the requests, .files what each link serves."""

    class Figma:
        def __init__(self):
            self.asked, self.fetched, self.status, self.headers = [], [], 200, {}
            self.images = {"1:2": HOST + "a", "1:3": HOST + "b"}
            self.files = {HOST + "a": b"first", HOST + "b": b"second"}

    fake = Figma()

    def ask(method, url, **kwargs):
        fake.asked.append((url, kwargs["params"], kwargs["headers"]))
        wanted = kwargs["params"]["ids"].split(",")
        return httpx.Response(fake.status, json={"err": None, "images": {one: fake.images.get(one) for one in wanted}},
                              headers=fake.headers)

    def serve(request):
        fake.fetched.append(request)
        body = fake.files.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(403)

    client = httpx.Client(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(httpx, "request", ask)
    monkeypatch.setattr(httpx, "stream", client.stream)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "figd-secret")
    monkeypatch.chdir(tmp_path)
    return fake


def run(*args):
    result = CliRunner().invoke(app, ["figma", "export", *args])
    assert "figd-secret" not in said(result)
    return result


def said(result):
    return f"{result.output} {result.exception}"


def printed(result):
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]


def test_a_pasted_link_brings_its_file_and_its_frame(figma, tmp_path):
    result = run(LINK, "--output", "login.png")
    assert result.exit_code == 0, result.output
    url, params, headers = figma.asked[0]
    assert url == "https://api.figma.com/v1/images/KEY"
    assert params == {"ids": "1:2", "format": "png", "scale": 1}
    assert headers["X-Figma-Token"] == "figd-secret"
    assert (tmp_path / "login.png").read_bytes() == b"first"


def test_a_link_to_a_branch_exports_from_the_branch(figma):
    run("https://figma.com/design/KEY/branch/BRANCH/App?node-id=1-2")
    assert figma.asked[0][0].endswith("/images/BRANCH")


def test_all_nodes_go_in_one_request_and_a_repeated_one_goes_once(figma, tmp_path):
    result = run("KEY", "1:2", "1-3", "1:2", "--format", "svg", "--output", "icons")
    assert result.exit_code == 0, result.output
    assert [params["ids"] for _, params, _ in figma.asked] == ["1:2,1:3"]
    assert sorted(path.name for path in (tmp_path / "icons").iterdir()) == ["1-2.svg", "1-3.svg"]


def test_the_name_of_the_file_decides_the_format(figma):
    run("KEY", "1:2", "--output", "photo.JPEG", "--scale", "2")
    assert figma.asked[0][1] == {"ids": "1:2", "format": "jpg", "scale": 2}


@pytest.mark.parametrize("args", [
    ["KEY"],
    ["KEY", "login"],
    ["KEY", "1:2,1:3"],
    ["https://www.figma.com/design/KEY/App"],
    ["https://figma.example.com/design/KEY/App?node-id=1-2"],
    ["https://www.figma.com/"],
    ["KEY", "1:2", "1:3", "--output", "one.png"],
    ["KEY", "1:2", "--format", "svg", "--output", "one.png"],
    ["KEY", "1:2", "--format", "gif"],
    ["KEY", "1:2", "--scale", "5"],
])
def test_input_that_cannot_work_uses_no_request(args, figma):
    assert run(*args).exit_code != 0
    assert figma.asked == []


def test_a_file_already_here_is_kept_and_figma_is_not_asked(figma, tmp_path):
    (tmp_path / "login.png").write_bytes(b"mine")
    result = run(LINK, "--output", "login.png")
    assert result.exit_code == 1 and "--yes" in said(result)
    assert figma.asked == [] and (tmp_path / "login.png").read_bytes() == b"mine"
    assert run(LINK, "--output", "login.png", "--yes").exit_code == 0
    assert (tmp_path / "login.png").read_bytes() == b"first"


def test_a_node_that_cannot_be_drawn_is_named_and_the_others_are_saved(figma, tmp_path):
    result = run("KEY", "9:9", "1:3")
    assert result.exit_code == 1
    assert "could not draw 9:9" in said(result) and "Next: check the ID" in said(result)
    assert (tmp_path / "1-3.png").read_bytes() == b"second"


def test_a_failed_download_prints_its_link_and_the_others_are_saved(figma, tmp_path):
    del figma.files[HOST + "a"]
    result = run("KEY", "1:2", "1:3")
    assert result.exit_code == 1 and len(figma.asked) == 1
    assert printed(result)[0]["link"] == HOST + "a"
    assert [path.name for path in tmp_path.iterdir()] == ["1-3.png"]


def test_the_token_is_not_sent_to_the_place_that_holds_the_images(figma):
    run(LINK)
    assert "x-figma-token" not in figma.fetched[0].headers


@pytest.mark.parametrize("link", ["http://images.example.com/a", "https://192.168.1.1/a", "https://localhost/a",
                                  "https://nas.local/a", "file:///etc/hosts"])
def test_a_link_into_the_home_network_is_not_followed(link, figma, tmp_path):
    figma.images = {"1:2": link}
    assert run(LINK).exit_code == 1
    assert figma.fetched == [] and list(tmp_path.iterdir()) == []


def test_a_download_without_end_is_stopped_and_leaves_nothing(figma, tmp_path, monkeypatch):
    monkeypatch.setattr(download_module, "MOST", 3)
    assert run(LINK).exit_code == 1
    assert list(tmp_path.iterdir()) == []


def test_a_used_up_limit_says_how_long_and_how_to_spend_less(figma):
    figma.status, figma.headers = 429, {"Retry-After": "397000"}
    result = run(LINK)
    assert result.exit_code == 1
    assert "397000" in said(result) and "20 of these requests a month" in said(result)
    assert "all nodes in one command" in said(result)
