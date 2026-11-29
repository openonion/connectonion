"""A contact cannot read the owner's mail through the browser, or send for them.

Three holes measured on 1.9.7 before this change (#2506):

- `EXEC_REQUIRES` included `contact`, so an invited stranger ran a whitelisted
  tool with no dialog. The shipped whitelist carries `Bash(co *)`.
- `co browser` was an ordinary command, and it drives the owner's **logged-in
  browser**: opening a page and reading it is reading the owner's mail.
- `co email send` is `external_effect`, not one of #2408's special classes, so a
  contact's session was the one that approved it.

The class gate is what makes the second and third hold even when the contact is
connected and could otherwise answer an approval dialog.
"""

import json
from unittest.mock import MagicMock

import pytest

from connectonion import Agent, approvals
from connectonion.core.tool_executor import execute_single_tool
from connectonion.network.host.server import _make_ws_exec
from connectonion.network.trust import TrustAgent
from connectonion.network.trust.tools import add_admin, promote_to_contact
from connectonion.useful_plugins.tool_approval.policy import special_class
from tests.utils.mock_helpers import MockLLM

CONTACT = "0x" + "3" * 64
ADMIN = "0x" + "1" * 64


def bash(command: str) -> str:
    """Run a command."""
    return "ran"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".co").mkdir()
    return tmp_path / ".co"


def _turn(project, requester, *, plugins=()):
    agent = Agent("t", tools=[bash], plugins=list(plugins), llm=MockLLM(), co_dir=project)
    agent.current_session = {"messages": [], "trace": [], "turn": 1, "iteration": 1,
                             "mode": "full_access", "permissions": {}}
    if requester:
        agent.current_session["requester"] = requester
    return agent


def _call(agent, command):
    return execute_single_tool(tool_name="bash", tool_args={"command": command}, tool_id="c1",
                               tools=agent.tools, agent=agent, logger=agent.logger)


class TestTheBrowserActsAsTheOwner:

    @pytest.mark.parametrize("command", [
        "co browser open example.com",
        'co browser "log in and open my notifications"',
        "co browser get_text",
        "co browser click #submit",
    ])
    def test_a_page_command_is_the_owners_account(self, command):
        assert special_class("bash", {"command": command}) == "as_owner"

    @pytest.mark.parametrize("command", [
        "co browser status",
        "co browser close",
        "co browser tab ls",
    ])
    def test_the_daemons_own_bookkeeping_is_not(self, command):
        assert special_class("bash", {"command": command}) is None

    def test_reading_mail_is_the_owners_account(self):
        assert special_class("bash", {"command": "co gmail search invoice"}) == "as_owner"
        assert special_class("bash", {"command": "co outlook list"}) == "as_owner"

    def test_a_contact_cannot_open_the_browser_even_when_connected(self, project):
        agent = _turn(project, {"address": CONTACT, "level": "contact"})
        agent.io = MagicMock()  # a connected client, previously enough to approve

        entry = _call(agent, "co browser open example.com")

        assert entry["status"] == "error" and "owner" in entry["result"]


class TestMailLeavesTheMachine:

    def test_sending_from_the_agents_mailbox_is_external(self):
        assert approvals.external("bash", {"command": "co email send --to a@b.c"})

    def test_a_search_is_not_external(self):
        assert not approvals.external("bash", {"command": "git status"})

    def test_a_contacts_session_does_not_decide_the_send(self, project):
        agent = _turn(project, {"address": CONTACT, "level": "contact"})
        agent.io = MagicMock()

        entry = _call(agent, "co email send --to a@b.c")

        assert entry["status"] == "error" and "owner" in entry["result"]

    def test_an_admins_session_does(self, project):
        agent = _turn(project, {"address": ADMIN, "level": "admin"})

        assert _call(agent, "co email send --to a@b.c")["status"] == "success"

    def test_the_refusal_is_recorded(self, project):
        agent = _turn(project, {"address": CONTACT, "level": "contact"})

        _call(agent, "co email send --to a@b.c")

        lines = [json.loads(l) for l in (project / approvals.RECORD).read_text().splitlines()]
        assert any(line.get("decision") == "declined" for line in lines)


class TestDirectExecIsAdminOrWhitelisted:

    def test_a_contact_cannot_exec_the_browser(self, project):
        trust = TrustAgent("careful", co_dir=project)
        promote_to_contact(CONTACT, project)
        add_admin(ADMIN, project)
        permissions = {"Bash(co *)": {"allowed": True, "source": "config", "reason": "shipped default"}}
        handle = _make_ws_exec(lambda: Agent("t", tools=[bash], llm=MockLLM()), permissions, trust, project)

        result = handle("bash", {"command": "co browser open example.com"}, CONTACT)

        assert result["status"] == "error"
        assert "whitelisted" in result["error"]

    def test_the_admin_still_reaches_the_whitelist(self, project):
        trust = TrustAgent("careful", co_dir=project)
        promote_to_contact(CONTACT, project)
        add_admin(ADMIN, project)
        permissions = {"Bash(co *)": {"allowed": True, "source": "config", "reason": "shipped default"}}
        handle = _make_ws_exec(lambda: Agent("t", tools=[bash], llm=MockLLM()), permissions, trust, project)

        assert handle("bash", {"command": "co browser status"}, ADMIN)["status"] == "success"
