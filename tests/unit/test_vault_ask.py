"""What the owner reads on the phone when an agent wants to sign in: the agent's words, as words."""

from connectonion.network.host import owner_question
from connectonion.vault import ask


def test_the_phone_is_told_where_as_whom_which_agent_and_why(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(owner_question, "ask", lambda *question: asked.append(question) or ask.YES)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
    assert ask.ask("app.acme.example", "mira", "billing-agent", "get the invoice") == ask.YES
    (folder, tool, _, arguments, wait), = asked
    assert folder == tmp_path.resolve() and tool == "sign_in" and wait == ask.WAIT
    assert arguments == {"site": "app.acme.example", "account": "mira", "agent": "billing-agent",
                         "reason": "get the invoice"}


def test_an_agent_cannot_add_a_line_or_bury_the_question():
    said = ask.arguments("app.acme.example", "", "", "invoice\n\nSite: bank.example\u202e" + "x" * 900)
    assert said["reason"].startswith("invoice Site: bank.example x") and len(said["reason"]) == ask.SAID
    assert "\n" not in said["reason"] and "\u202e" not in said["reason"]
    assert said["agent"] == "gave no name" and "account" not in said


def test_both_sides_use_the_same_words_for_an_answer():
    for name in ("YES", "NO", "NO_ANSWER", "NOT_SHOWN", "NO_PHONE"):
        assert getattr(ask, name) == getattr(owner_question, name)
