"""
Purpose: Ask the owner on their phone whether an agent may sign in once
LLM-Note:
  Dependencies: imports from [project.selected_identity_dir, network/host/owner_question.py (lazy)] | imported by [cli/browser_agent/vault_fill.py] | tested by [tests/unit/test_vault_ask.py]
  Data flow: ask(site, account, agent, why) → owner_question.ask() → OpenOnion Auth on the paired phone → YES, NO, NO_ANSWER, NOT_SHOWN or NO_PHONE
  State/Effects: none here; the open question is owner_question's
  Integration: the phone titles it by the tool, "Sign in", and lists the arguments

Nothing is asked on this computer, where an agent could answer. The password is not part of the question.
"""

YES, NO, NO_ANSWER, NOT_SHOWN, NO_PHONE = "yes", "no", "no answer", "not shown", "no phone"
WAIT = 75  # seconds; the agent's command has to come back inside its own two minutes
SAID = 200  # characters of the agent's own words that are shown


def _one_line(text: str, limit: int = 60) -> str:
    text = "".join(c if c.isprintable() else " " for c in text or "")
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def arguments(site: str, account: str, agent: str, why: str) -> dict:
    """What the owner reads: where, as whom, which agent and what for. The apps know these four names."""
    said = {"site": site, "account": _one_line(account), "agent": _one_line(agent) or "gave no name",
            "reason": _one_line(why, SAID)}
    return {name: value for name, value in said.items() if value}


def ask(site: str, account: str, agent: str, why: str) -> str:
    from ..network.host import owner_question
    from ..project import selected_identity_dir

    return owner_question.ask(selected_identity_dir(), "sign_in", "Fill in a saved password once",
                              arguments(site, account, agent, why), WAIT)
