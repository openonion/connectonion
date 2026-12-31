"""Files that go with a handoff (2026-12-25): a person handed over work whose result was a PDF, and only the
note about it arrived. The patch limit was 1.5 MB, and a file outside a repository had no way to go at all."""

import json
import os
import re
import shlex
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from connectonion.cli.commands import handoff_commands
from connectonion.handoff import bundle as bundles
from connectonion.handoff import files, opener, sealing, transport
from tests.unit.test_handoff_accept import RECIPIENT, SENDER, _code, _invoke, _link, _page, world  # noqa: F401

PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n" + os.urandom(12_300)


@pytest.fixture
def backend(world, monkeypatch):
    """world, with the backend's parts (oo-api messages/drops.py), and a body limit small enough to pass."""
    parts = {}
    monkeypatch.setattr(transport, "_put_part", lambda drop_id, n, part: parts.__setitem__((drop_id, n), part))
    monkeypatch.setattr(transport, "_get_part", lambda drop_id, n, key: parts.get((drop_id, n)))
    monkeypatch.setattr(transport, "_delete_drop", lambda drop_id: world["drops"].pop(drop_id))
    monkeypatch.setattr(transport, "BODY_BYTES", 9_000)
    monkeypatch.setattr(transport, "PART_BYTES", 5_000)
    world["parts"] = parts
    world["be"](SENDER)
    Path("notes.md").write_text("The quote is ready; please check the totals.")
    return world


def _draft(*paths, more=()) -> tuple[str, str]:
    """(draft id, the preview) of a handoff from notes that carries `paths`."""
    args = [a for path in paths for a in ("--file", str(path))]
    shown = _invoke("handoff", "send", RECIPIENT["mail"], "the quote", "--from-file", "notes.md", *args, *more)
    assert shown.exit_code == 0, shown.output
    return re.search(r"--draft (ho-[0-9a-f]{8}) --yes", shown.output).group(1), " ".join(shown.output.split())


def _sent(draft: str):
    return _invoke("handoff", "send", RECIPIENT["mail"], "--draft", draft, "--yes")


def _accepted(world, draft: str) -> tuple[str, Path]:
    link = _link(world)
    world["be"](RECIPIENT)
    said = _invoke("handoff", "accept", link)
    assert said.exit_code == 0, said.output
    return said.output, Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "accepted" / draft / "files"


# ---- it arrives ----

def test_a_pdf_arrives_byte_for_byte_and_accept_says_where(backend, tmp_path):
    pdf = tmp_path / "out" / "报价 final.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(PDF)
    draft, preview = _draft(pdf)
    assert "报价 final.pdf (12 KB)" in preview and "open it before you approve" in preview
    assert "no files, rem pages" not in preview
    sent = _sent(draft)
    assert sent.exit_code == 0, sent.output
    assert len(backend["parts"]) == 3                      # over one body: in parts
    said, folder = _accepted(backend, draft)
    assert (folder / "报价 final.pdf").read_bytes() == PDF
    assert str(folder / "报价 final.pdf") in said.replace("\n", "")


def test_the_agent_that_open_starts_gets_the_files_too_and_no_second_thread(backend, tmp_path, monkeypatch):
    """1.9.9a11, a real Codex: "The CSV attachment is missing". open knew only coh3 codes as ones to fetch, so
    since handoffs are sealed (coh4) its accept kept the brief and skipped the files, the code and the session."""
    (tmp_path / "a.csv").write_bytes(b"name,total\nx,3\n")
    draft, _ = _draft(tmp_path / "a.csv")
    _sent(draft)
    page = transport.open_page(*transport.link_in(_link(backend)))
    asked = opener.report_prompt(page["bundle"], tmp_path / "HANDOFF.md", tmp_path, transport.page_code(page))
    command = shlex.split(re.search(r"Accept the handoff: co (.+)", asked).group(1))
    backend["be"](RECIPIENT)
    monkeypatch.setenv("CODEX_THREAD_ID", "the-thread-open-made")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    said = _invoke(*command)
    assert said.exit_code == 0, said.output
    accepted = Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "accepted" / draft
    assert (accepted / "files" / "a.csv").read_bytes() == b"name,total\nx,3\n"
    assert not (tmp_path / "codex").exists()                           # the thread it runs in is the one
    assert "conversation of its own" not in " ".join(said.output.split()) and "Do the work now" in said.output


def test_a_small_file_goes_in_the_drop_itself_as_everything_did_before(backend, tmp_path):
    (tmp_path / "a.csv").write_bytes(b"name,total\nx,3\n")
    (tmp_path / "empty.txt").write_bytes(b"")
    draft, preview = _draft(tmp_path / "a.csv", tmp_path / "empty.txt")
    assert "checked for credentials" in preview
    assert _sent(draft).exit_code == 0
    [body] = [json.loads(b) for b in backend["drops"].values()]
    assert set(body) == {"v", "meta", "prompt", "page", "held"} and not backend["parts"]
    _, folder = _accepted(backend, draft)
    assert (folder / "a.csv").read_bytes() == b"name,total\nx,3\n" and (folder / "empty.txt").read_bytes() == b""


def test_the_backend_holds_neither_the_file_nor_its_name(backend, tmp_path):
    (tmp_path / "salaries.txt").write_text("Dana earns nothing yet. " * 2000 + os.urandom(9000).hex())
    draft, _ = _draft(tmp_path / "salaries.txt")
    _sent(draft)
    held = json.dumps(backend["drops"]).encode() + b"".join(backend["parts"].values())
    assert backend["parts"] and b"salaries" not in held and b"Dana" not in held


def test_the_mail_and_the_brief_say_a_file_comes(backend, tmp_path):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, preview = _draft(tmp_path / "quote.pdf")
    assert "Files that come with this: quote.pdf (12 KB)" in preview
    _sent(draft)
    assert "continues there, with the files" in backend["mails"][-1]["message"]
    bundle = {**transport.open_page(*transport.link_in(_link(backend)))["bundle"], "lang": "zh"}
    assert str(tmp_path) not in json.dumps(bundle)         # its name, never where it was
    assert "Files that come with this" in bundle["discussed"][-1]   # the page and an older co's accept show these
    assert "我的会话和文件会在那里接着进行" in bundles.notice(bundle, "x")["text"]


def test_a_handoff_without_files_is_what_it_always_was(backend):
    draft, preview = _draft()
    assert "no files, rem pages or mail" in preview and "Files that come" not in preview
    _sent(draft)
    assert "files" not in transport.open_page(*transport.link_in(_link(backend)))["bundle"]


# ---- only what was approved ----

def test_a_file_that_changed_after_the_preview_is_not_sent(backend, tmp_path):
    pdf = tmp_path / "quote.pdf"
    pdf.write_bytes(PDF)
    draft, _ = _draft(pdf)
    pdf.write_bytes(PDF + b"one more page")
    refused = _sent(draft)
    assert refused.exit_code == 1 and "changed since the preview" in " ".join(refused.output.split())
    pdf.unlink()
    refused = _sent(draft)
    assert refused.exit_code == 1 and "is gone" in refused.output
    assert not backend["drops"] and not backend["mails"]


def test_a_file_the_server_swapped_is_refused(backend, tmp_path, monkeypatch):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, _ = _draft(tmp_path / "quote.pdf")
    pack = files.pack
    monkeypatch.setattr(files, "pack", lambda f: pack(f)[:-8])
    _sent(draft)
    backend["be"](RECIPIENT)
    said = _invoke("handoff", "accept", _link(backend))
    assert said.exit_code == 1 and "differ from what the sender approved" in str(said.exception)
    assert not backend["inbox"]                            # the sender is not told it was accepted


def test_a_file_name_cannot_leave_its_folder(tmp_path):
    listed = [{"name": "../../.bashrc"}, {"name": ".claude"}]
    handoff_commands._save_files(listed, [b"a", b"b"], tmp_path)
    assert sorted(p.name for p in (tmp_path / "files").iterdir()) == ["file-1", "file-2"]
    assert [p.name for p in tmp_path.iterdir()] == ["files"]


def test_a_credential_in_a_text_file_stops_the_send(backend, tmp_path):
    (tmp_path / "settings.txt").write_text("key = ghp_" + "a1B2" * 8)
    refused = _invoke("handoff", "send", RECIPIENT["mail"], "x", "--from-file", "notes.md",
                      "--file", str(tmp_path / "settings.txt"))
    said = " ".join(refused.output.split())
    assert refused.exit_code == 1 and "attached.settings.txt: GitHub token" in said and "leave the file out" in said


# ---- the limit ----

def test_over_the_limit_it_names_the_file_and_what_to_do_before_anything_is_drafted(backend, tmp_path, monkeypatch):
    monkeypatch.setattr(files, "LIMIT", 10_000)
    (tmp_path / "film.mov").write_bytes(b"\0" * 10_001)
    refused = _invoke("handoff", "send", RECIPIENT["mail"], "x", "--from-file", "notes.md", "--file", str(tmp_path / "film.mov"))
    said = " ".join(refused.output.split())
    assert refused.exit_code == 1 and "film.mov is" in said and "co send" in said and "Next:" in said
    assert not (Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "drafts").exists()
    (tmp_path / "film.mov").write_bytes(b"\0" * 6_000)
    (tmp_path / "b.mov").write_bytes(b"\0" * 6_000)
    refused = _invoke("handoff", "send", RECIPIENT["mail"], "x", "--from-file", "notes.md",
                      "--file", str(tmp_path / "film.mov"), "--file", str(tmp_path / "b.mov"))
    assert refused.exit_code == 1 and "the files come to" in refused.output


def test_two_files_with_one_name_are_refused(tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "x.pdf").write_bytes(b"x")
    with pytest.raises(ValueError, match="two files are called x.pdf"):
        files.read([tmp_path / "a" / "x.pdf", tmp_path / "b" / "x.pdf"])


def test_a_file_cannot_join_a_draft_already_shown(backend, tmp_path):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, _ = _draft()
    refused = _invoke("handoff", "send", RECIPIENT["mail"], "--draft", draft, "--file", str(tmp_path / "quote.pdf"), "--yes")
    assert refused.exit_code == 1 and "only join a new draft" in refused.output and not backend["mails"]


def test_a_file_dropped_with_edit_does_not_go_and_one_written_in_is_refused(backend, tmp_path):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    (tmp_path / "notes.csv").write_text("a,b\n")
    draft, _ = _draft(tmp_path / "quote.pdf", tmp_path / "notes.csv")
    path = Path(os.environ["AGENT_CONFIG_PATH"]) / "handoff" / "drafts" / f"{draft}.json"
    bundle = json.loads(path.read_text())
    path.write_text(json.dumps({**bundle, "files": [{"name": "x.pdf", "size": 1, "sha256": "0" * 64}]}))
    refused = _sent(draft)
    assert refused.exit_code == 1 and "names x.pdf, which it was not drafted with" in " ".join(refused.output.split())
    path.write_text(json.dumps({**bundle, "files": bundle["files"][1:]}))
    assert _sent(draft).exit_code == 0
    _, folder = _accepted(backend, draft)
    assert [p.name for p in folder.iterdir()] == ["notes.csv"]


def _repo(tmp_path) -> Path:
    repo = tmp_path / "work"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.email=a@b", "-c", "user.name=A", "commit", "-q", "-m", "start"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return repo


def test_a_binary_in_the_repository_travels_up_to_the_limit_and_is_named_when_it_cannot(tmp_path):
    from connectonion.handoff import sessions
    repo = _repo(tmp_path)
    (repo / "small.txt").write_text("hello\n")
    (repo / "big deck.pdf").write_bytes(b"%PDF\0" + os.urandom(300_000))
    entry = sessions.code_at(repo, "main")
    # Git writes it a third larger than it is; a file at the limit still goes.
    assert handoff_commands._travelling(entry, repo, 302_000) and "sha256" in entry["patch"]
    assert handoff_commands._travelling(entry, repo, 200_000) is None
    assert entry["patch"]["largest"] == "big deck.pdf"
    line = handoff_commands._code_line(entry, None)
    assert "big deck.pdf is the largest file" in line and "--no-code --file" in line
    assert "ask the sender to push it or send the file" in bundles.code_text({"code": [entry]})


def test_a_binary_file_in_a_patch_is_not_read_as_a_credential(tmp_path):
    """Base85 has every character of "sk-…": by chance three 50 MB files in ten have one."""
    chance = "zcmV+sk-" + "aB3" * 14 + "xy00"
    patch = f"diff --git a/x.pdf b/x.pdf\nGIT binary patch\nliteral 40\n{chance}\n{chance}\n\nliteral 0\nHcmV?d00001\n\n"
    assert bundles.find_credentials({"p": patch})
    assert not bundles.find_credentials({"p": bundles.without_binary(patch)})
    told = patch + "diff --git a/k b/k\n+key = sk-" + "a1B2" * 6 + "\n"
    assert bundles.find_credentials({"p": bundles.without_binary(told)})


# ---- a server that will not hold it ----

def test_a_server_that_refuses_a_part_leaves_nothing_behind_and_mails_no_one(backend, tmp_path, monkeypatch):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, _ = _draft(tmp_path / "quote.pdf")

    def refuse(drop_id, n, part):
        raise transport.NotStored("the server does not hold handoffs over 5 MB yet")
    monkeypatch.setattr(transport, "_put_part", refuse)
    refused = _sent(draft)
    said = " ".join(refused.output.split())
    assert refused.exit_code == 1 and "Nothing was sent: the server does not hold handoffs over 5 MB yet" in said
    assert "Put a file that large where they can open it" in said
    assert not backend["drops"] and not backend["mails"] and not backend["inbox"]


def test_files_the_server_no_longer_has_read_as_a_handoff_that_is_gone(backend, tmp_path):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, _ = _draft(tmp_path / "quote.pdf")
    _sent(draft)
    backend["parts"].clear()
    backend["be"](RECIPIENT)
    said = _invoke("handoff", "accept", _link(backend))
    assert said.exit_code == 1 and "no longer there" in said.output and not backend["inbox"]


@pytest.fixture
def server(monkeypatch):
    """A loopback backend that answers from a list of (status, body), then keeps what it was asked."""
    answers, asked = [], []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            asked.append((self.command, self.path, self.headers.get("X-Drop-Key"), sent))
            status, body = answers.pop(0)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_PUT = do_GET = _answer

        def log_message(self, *args):
            pass
    http = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", f"http://127.0.0.1:{http.server_port}")
    monkeypatch.setattr("connectonion.credentials.require_ambient_api_key", lambda: "token")
    monkeypatch.setattr("urllib3.util.Retry.sleep", lambda *a, **k: None)
    yield answers, asked
    http.shutdown()
    thread.join()
    http.server_close()


def test_a_part_goes_as_raw_bytes_and_is_tried_again_while_the_server_restarts(server):
    answers, asked = server
    answers += [(503, b""), (200, b"{}"), (502, b""), (200, b"\x00\xff")]
    transport._put_part("d" * 32, 3, b"\x00\xff")
    assert asked[1] == ("PUT", f"/api/v1/drops/{'d' * 32}/held/3", None, b"\x00\xff")
    assert transport._get_part("d" * 32, 3, "secret") == b"\x00\xff"
    assert asked[3][2] == "secret" and len(asked) == 4


def test_what_the_server_says_of_a_part_it_will_not_take(server):
    answers, _ = server
    answers += [(404, b'{"detail":"Not Found"}'), (400, b'{"detail":"your handoffs already hold 9 bytes here"}'), (404, b"")]
    with pytest.raises(transport.NotStored, match="over 5 MB yet"):
        transport._put_part("d" * 32, 0, b"x")
    with pytest.raises(transport.NotStored, match="already hold"):
        transport._put_part("d" * 32, 0, b"x")
    assert transport._get_part("d" * 32, 0, "secret") is None


def test_the_bytes_seal_is_the_text_seal_before_base64():
    key = sealing.new_key()
    raw = sealing.lock_bytes(key, {"a": "b"}, "l")
    assert sealing.unlock_bytes(key, raw, "l") == {"a": "b"}


def test_a_result_too_large_for_done_says_how_to_hand_it_back(backend, tmp_path):
    (tmp_path / "quote.pdf").write_bytes(PDF)
    draft, _ = _draft()
    _sent(draft)
    code = _code(_page(backend))
    _accepted(backend, draft)
    (tmp_path / "result.bin").write_bytes(os.urandom(4_000_000))
    refused = _invoke("handoff", "done", code, "Done", "--file", str(tmp_path / "result.bin"))
    said = " ".join(refused.output.split())
    assert refused.exit_code == 1 and f'co handoff send {SENDER["mail"]} "<the result>" --file' in said


def test_received_files_keep_both_contents_when_safe_names_collide(tmp_path):
    listed = [{"name": ".notes"}, {"name": "file-1"}]
    handoff_commands._save_files(listed, [b"first", b"second"], tmp_path)
    assert sorted(p.read_bytes() for p in (tmp_path / "files").iterdir()) == [b"first", b"second"]
