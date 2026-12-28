"""Exercise setup through the CLI without using local accounts or provider credentials."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands import project_cmd_lib
from connectonion.cli.main import app

MARK = "test-only-sentinel"


def create(*args):
    return CliRunner().invoke(app, ["sandbox", "create", *args, "--json"], catch_exceptions=False)


@pytest.fixture
def sent(monkeypatch):
    requests = []
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", "https://backend.invalid")
    monkeypatch.setattr(project_cmd_lib, "load_api_key", lambda: "offline")
    monkeypatch.setattr(environment, "setting", lambda name: MARK if name == "EXAMPLE" else None)

    def send(client, request, **kwargs):
        requests.append(request)
        return httpx.Response(201, json={"id": "box", "state": "started", "task_id": "job"})

    monkeypatch.setattr(httpx.Client, "send", send)
    return requests


def test_preview_hides_all_values_and_reads_nothing(sent, monkeypatch):
    monkeypatch.setattr(environment, "setting", lambda name: pytest.fail("unexpected lookup"))
    result = create(
        "--template",
        "missing.json",
        "--env",
        "MODE=" + MARK,
        "--init-script",
        MARK,
        "--env-file",
        "missing.env",
        "--secret",
        "PROMPT",
        "--copy-env",
        "EXAMPLE",
        "--secret-file",
        "FILE=missing",
        "--allow-network",
    )
    assert result.exit_code == 0 and "preview" in json.loads(result.stdout)
    assert MARK not in result.output and not sent


@pytest.mark.parametrize("template", ["python", "node", "video-render"])
def test_presets(sent, template):
    assert create("--template", template, "--yes").exit_code == 0
    assert json.loads(sent[0].content) == {"template": template}


def test_composition(sent, tmp_path, caplog):
    template = tmp_path / "custom.json"
    template.write_text(json.dumps({"base": "node", "env": {"MODE": "old", "B": "old"}, "init": "mkdir -p out"}))
    dotenv = tmp_path / ".env"
    dotenv.write_text("MODE=file\nB=from-file\nLITERAL='${EXAMPLE}'\n")
    script = tmp_path / "init.sh"
    script.write_text("touch out/file")
    cred = tmp_path / "credentials.json"
    cred.write_text(MARK)
    result = create(
        "--template",
        str(template),
        "--env-file",
        str(dotenv),
        "--env",
        "MODE=cli",
        "--init-script",
        str(script),
        "--copy-env",
        "EXAMPLE",
        "--secret-file",
        f"GOOGLE_APPLICATION_CREDENTIALS={cred}",
        "--allow-network",
        "--yes",
    )
    assert result.exit_code == 0
    (request,) = sent
    assert str(request.url) == "https://backend.invalid/api/v1/sandboxes"
    body = json.loads(request.content)
    assert body["env"] == {"MODE": "cli"}
    assert body["secrets"] == {"B": "from-file", "LITERAL": "${EXAMPLE}", "EXAMPLE": MARK}
    assert body["secret_files"] == {"GOOGLE_APPLICATION_CREDENTIALS": MARK}
    assert body["init_scripts"] == ["mkdir -p out", "touch out/file"]
    assert body["allow_network"] and body["template"] == "node"
    assert MARK not in result.output + caplog.text + str(request.headers)


@pytest.mark.parametrize(
    "args",
    [
        ["--env", "X=a", "--env", "X=b"],
        ["--env", "bad-name=x"],
        ["--copy-env", "MISSING"],
        ["--env", "EXAMPLE=value", "--copy-env", "EXAMPLE"],
        ["--copy-env", "OPENONION_API_KEY"],
        ["--secret", "NAME=" + MARK],
        ["--env", "API_TOKEN=" + MARK],
        ["--secret-file", "FILE=missing"],
        ["--init-script", "./missing.sh"],
        ["--template", "nonexistent.json"],
        ["--copy-env", "EXAMPLE", "--copy-env", "EXAMPLE"],
    ],
)
def test_bad_inputs_are_local_and_sanitized(sent, args):
    result = create(*args, "--yes")
    assert result.exit_code != 0 and not sent and MARK not in result.output


@pytest.mark.parametrize(
    "text",
    [
        '{"base":"default","allow_network":true}',
        '{"secret_file":"x"}',
        '{"base":"node","base":"python"}',
        '{"base":"private-image"}',
        MARK,
    ],
)
def test_template_cannot_select_sensitive_inputs(sent, tmp_path, text):
    file = tmp_path / "bad.json"
    file.write_text(text)
    result = create("--template", str(file), "--yes")
    assert result.exit_code != 0 and not sent and MARK not in result.output


def test_http_rejected_before_secret_lookup(sent, monkeypatch):
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", "http://backend.invalid")
    monkeypatch.setattr(environment, "setting", lambda name: pytest.fail("unexpected lookup"))
    result = create("--copy-env", "EXAMPLE", "--yes")
    assert result.exit_code != 0 and "HTTPS" in result.stderr and not sent


def test_secret_prompt(sent, monkeypatch, caplog):
    prompts = []

    def read(prompt):
        prompts.append(prompt)
        return MARK

    monkeypatch.setattr("getpass.getpass", read)
    result = create("--secret", "FIRST", "--secret", "SECOND", "--yes")
    assert result.exit_code == 0 and MARK not in result.output + caplog.text
    assert "FIRST" in prompts[0] and "SECOND" in prompts[1]
    assert set(json.loads(sent[0].content)["secrets"]) == {"FIRST", "SECOND"}


def test_duplicate_dotenv(sent, tmp_path):
    path = tmp_path / "sandbox.env"
    path.write_text("KEY1=a\nKEY1=" + MARK)
    result = create("--env-file", str(path), "--yes")
    assert result.exit_code != 0 and MARK not in result.output and not sent


def test_exec_preview_omits_shell_text(sent):
    result = CliRunner().invoke(app, ["sandbox", "exec", "box", MARK])
    assert result.exit_code == 0 and MARK not in result.output and not sent


def test_inline_command_and_literal_values(sent):
    result = create("--init-script", "cmd:mkdir -p work", "--env", "MODE=a=b", "--yes")
    assert result.exit_code == 0
    assert json.loads(sent[0].content) == {"init_scripts": ["mkdir -p work"], "env": {"MODE": "a=b"}}
