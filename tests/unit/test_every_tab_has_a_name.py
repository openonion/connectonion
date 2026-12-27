"""#2297: two agents on one browser could drive one tab, because a command
without -t went to a shared, unnamed main tab. Now every page command names
its tab, so a quoted task without one stops before the model starts."""

from connectonion.cli.browser_agent import client


def test_a_quoted_task_without_a_tab_stops_before_the_model_runs(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(client, "_run_instruction", lambda *a, **k: started.append(a) or (0, ""))

    code = client.send('"find the pricing page"', tab=None)

    assert code == 2
    assert started == []  # nothing billed, no model loop
    err = capsys.readouterr().err
    assert 'co browser tab open my-tab --who <your-name> --for "<what you are doing>"' in err
    assert "co browser -t my-tab 'find the pricing page'" in err


def test_a_quoted_task_in_a_named_tab_runs(monkeypatch):
    started = []
    monkeypatch.setattr(client, "_run_instruction",
                        lambda line, headless, tab, *rest: started.append(tab) or (0, "done"))

    assert client.send('"find the pricing page"', tab="work") == 0
    assert started == ["work"]


def test_no_session_id_stands_in_for_a_name(monkeypatch):
    monkeypatch.delenv("CO_WHO", raising=False)
    monkeypatch.setenv("CLAUDE_JOB_DIR", "/tmp/jobs/abc123")
    assert client._caller() == ""

    monkeypatch.setenv("CO_WHO", " alice ")
    assert client._caller() == "alice"
