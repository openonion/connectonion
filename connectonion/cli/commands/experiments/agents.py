"""Give a task to a personal agent in someone's cloud: Grok Bot, Muse, Cue (by Manus), a dot (OpenAI).

Each `send` uses what the vendor documents (mail, a webhook, an API) and adds the lines that have the agent
report back with `co report` (handoff/tasks.py). `co handoff status <id> --wait` reads the report. A vendor
that asks its own user to approve a step still does; co neither adds a step nor avoids theirs.
"""

import typer

from .api import ISSUES, ExperimentError, emit, key, request

CONTACT = "aaron@openonion.ai"


def _group(name: str, who: str, setup: str, example: str) -> typer.Typer:
    from ...typer_groups import _OneSuggestion

    return typer.Typer(
        cls=_OneSuggestion, no_args_is_help=True,
        help=f"Experimental: give a task to {who} and get its report back. Sends only with send. Setup: {setup}. "
             f"Problems: {CONTACT} or {ISSUES}.",
        short_help=f"Experimental: give a task to {who} and get its report back.",
        epilog=f"Example: co {name} {example}",
    )


grokbot_app = _group("grokbot", "your Grok Bot",
                     "co env set GROKBOT_EMAIL you+co@mail.grokbot.com, and a routine in Grok that runs on mail from "
                     "this agent's address (docs/cli/personal-agents.md)", 'send "Summarise the open PRs"')
muse_app = _group("muse", "your Muse (Meta)",
                  "co env set MUSE_EMAIL <its @muse.ai address>, and add the address you send from in Muse",
                  'send "Find three dentists open on Saturday"')
cue_app = _group("cue", "your Cue agent (by Manus)", "co env set MANUS_API_KEY <key> --secret",
                 'send agent-default-main_task "Draft the weekly update"')


dots_app = _group("dots", "your dot (OpenAI)",
                  "co env set DOTS_EMAIL <its @dotmail.com address>, and co auth google or co auth microsoft for the "
                  "mailbox you use for ChatGPT", 'send "Compare these two vendors"')


def _new(text: str) -> dict:
    from ....handoff import tasks
    from ..project_cmd_lib import load_api_key

    if not text.strip():
        raise ExperimentError("The task is empty. Next: put what you want done in quotes")
    if not load_api_key():
        raise ExperimentError("This machine has no agent identity for the report to come back to. Next: co init --yes")
    return tasks.new(text)


def _mail(text: str, to: str, via: str, cc: str = "") -> None:
    from ....handoff import tasks

    record = _new(text)
    result = tasks.mail(record, to, via, cc)
    if not result.get("success"):
        raise ExperimentError(f"Not sent: {result.get('error')}")
    _said(record, f"Sent to {to} from {result.get('from')}.")


def _said(record: dict, how: str) -> None:
    from ..command_tips import print_tip

    print(f"{record['id']}  {how} That is not a result yet; the report comes back to this agent.")
    print_tip(f"Next: co handoff status {record['id']} --wait")


def _optional(name: str):
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


@grokbot_app.command("send", epilog='Examples: co grokbot send "Summarise the open PRs"  |  '
                                    'co grokbot send "Check the deploy" --to you+ops@mail.grokbot.com')
def grokbot_send(
    task: str = typer.Argument(..., help="What the Bot should do, in words"),
    to: str = typer.Option(None, "--to", help="Another alias of your Bot address, for another Bot or routine"),
):
    """Sends one task, by mail from this agent's address to GROKBOT_EMAIL.

    When GROKBOT_WEBHOOK_URL and GROKBOT_WEBHOOK_KEY are saved, it goes to that routine's webhook instead,
    unless --to names an address."""
    url = None if to else _optional("GROKBOT_WEBHOOK_URL")
    if not url:
        _mail(task, to or key("GROKBOT_EMAIL"), "agent")   # one fixed sender: the routine's filter names it
        return
    if not url.startswith("https://"):
        raise ExperimentError("GROKBOT_WEBHOOK_URL must be an https:// address.")
    from ....handoff import tasks

    token = key("GROKBOT_WEBHOOK_KEY")
    record = _new(task)
    tasks.save(record, "Grok Bot routine", "webhook")
    request(url, method="POST", token=token, body={"task": tasks.message(record)}, raw=True)
    _said(record, "Accepted by the routine's webhook.")


@muse_app.command("send", epilog='Example: co muse send "Find three dentists open on Saturday"')
def muse_send(
    task: str = typer.Argument(..., help="What Muse should do, in words"),
    via: str = typer.Option("auto", "--via", help="Send from: gmail, outlook, agent (this agent's address), or auto: "
                                                  "your own connected mailbox, else the agent's"),
):
    """Sends one task by mail to MUSE_EMAIL. Muse acts only on mail from an address you added and verified there."""
    if via not in ("auto", "gmail", "outlook", "agent"):
        raise ExperimentError("--via is gmail, outlook, agent or auto.")
    _mail(task, key("MUSE_EMAIL"), via)


MANUS = "https://api.manus.ai/v2/"


def _manus(method: str, verb: str = "GET", **kwargs):
    return request(MANUS + method, method=verb, headers={"x-manus-api-key": key("MANUS_API_KEY")}, **kwargs)


@cue_app.command("ls", epilog="Example: co cue ls")
def cue_ls():
    """List your agents, with the task_id that send takes. Read-only."""
    emit(_manus("agent.list"))


@cue_app.command("send", epilog='Example: co cue send agent-default-main_task "Draft the weekly update"')
def cue_send(
    agent: str = typer.Argument(..., help="The agent's task_id from co cue ls, or agent-default-main_task"),
    task: str = typer.Argument(..., help="What the agent should do, in words"),
):
    """Sends one task to an agent's main conversation."""
    from ....handoff import tasks

    key("MANUS_API_KEY")
    record = _new(task)
    tasks.save(record, f"Cue {agent}", "Manus API")
    answer = _manus("task.sendMessage", "POST", body={"task_id": agent, "message": {"content": tasks.message(record)}})
    waiting = answer.get("status") == "pending_owner_review"
    _said(record, "Held by Manus until the agent's owner approves it there; don't send it again."
          if waiting else "Delivered to the agent.")


@cue_app.command("read", epilog="Example: co cue read agent-default-main_task")
def cue_read(
    agent: str = typer.Argument(..., help="The agent's task_id from co cue ls"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="How many messages, newest first"),
):
    """Read an agent's latest messages, for one that could not run co report. Read-only."""
    emit(_manus("task.listMessages", params={"task_id": agent, "order": "desc", "limit": limit}))


@dots_app.command("send", epilog='Example: co dots send "Compare these two vendors"')
def dots_send(
    task: str = typer.Argument(..., help="What your dot should do, in words"),
    via: str = typer.Option("auto", "--via", help="Send from: gmail, outlook, or auto: the first one connected"),
):
    """Sends one task by mail to DOTS_EMAIL. A dot takes tasks only from the address you use for ChatGPT.

    So it goes from your own mailbox, never this agent's. This agent is in Cc: a dot that cannot run co can
    answer everyone on the mail, and that answer is in co email inbox."""
    from ....address import agent_email
    from ....handoff import transport

    if via not in ("auto", "gmail", "outlook"):
        raise ExperimentError("--via is gmail, outlook or auto.")
    to, mailboxes = key("DOTS_EMAIL"), transport.own_mailboxes()
    if not mailboxes or (via != "auto" and via not in mailboxes):
        raise ExperimentError(f"No {via if via != 'auto' else 'Gmail or Outlook'} mailbox is connected, and a dot "
                              "ignores mail from any address but the one you use for ChatGPT. "
                              f"Next: co auth {'microsoft' if via == 'outlook' else 'google'}")
    _mail(task, to, via, cc=_optional("AGENT_EMAIL") or agent_email(transport.my_address()))
