"""
Purpose: Ask user a question during agent execution via io, after the Host's Trust Agent when there is one
LLM-Note:
  Dependencies: imports from [typing, core/interrupt.py, approvals.py] | imported by [useful_tools/__init__.py, useful_plugins/tool_approval (may_run)] | tested by [tests/unit/test_ask_user.py, tests/unit/test_ask_user_asks_the_trust_agent_first.py, tests/unit/test_tool_approval_asks_the_trust_agent_first.py]
  Data flow: agent calls ask_user tool → on a Host, in the owner's own session, agent._host_trust.answer() → a rule settled it: that answer, with the rule | otherwise sends ask_user event via io → waits for response → returns answer
  State/Effects: blocks until user responds via io | on a Host appends who answered, and why, to the record (co approvals)
  Integration: requires agent.io to be set | agent parameter injected by tool_executor | agent._host_trust set by network/host/server.py
"""

from pathlib import Path
from typing import List

from ..core.interrupt import UserInterrupt


def ask_user(
    agent,
    question: str,
    options: List[str],
    multi_select: bool = False,
    fields: List[dict] = None
) -> str:
    """Ask the user a question and wait for their response.

    Args:
        question: The question to ask the user
        options: List of choices for the user to select from
        multi_select: If True, user can select multiple options
        fields: Optional structured inputs to collect, e.g.
            [{"name": "username", "label": "Username", "type": "text"},
             {"name": "password", "label": "Password", "type": "password"}]

    Returns:
        The user's answer (or comma-separated answers if multi_select)
    """
    trust = _trust_agent(agent)
    verdict = None
    if trust and options and not multi_select and not fields:
        verdict = trust.answer(question, options)
        if verdict.outcome != 'ask':
            _keep(agent, trust, question, verdict.answer or 'no', f'Trust Agent, {verdict.basis}',
                  by='trust-agent', done=verdict.outcome == 'answered')
            return _settled(verdict)

    if not agent.io:
        # One-shot mode (co ai "prompt", and every deployed agent) has nobody to
        # answer. This used to say "decide from the request context", which read
        # as approval: an agent that correctly stopped to confirm an irreversible
        # or outward-facing action was told to go ahead anyway. Unanswered is not
        # yes — proceed with reversible work, report back on the rest.
        return (
            "NOT ANSWERED — nobody is available to reply. This is not approval. "
            "Do not send, post, publish, delete, overwrite, deploy, or spend "
            "anything that this question was gating. Continue with any part of "
            "the task that does not depend on the answer, then end your turn by "
            "stating the question and what you would have done, so the user can "
            "decide."
        )

    event = {
        "type": "ask_user",
        "question": question,
        "options": options,
        "multi_select": multi_select,
    }
    if fields:
        event["fields"] = fields
    agent.io.send(event)
    response = agent.io.receive()
    if response.get("type") == "INTERRUPT":
        agent.current_session["stop_signal"] = "Interrupted by user"
        raise UserInterrupt()
    answer = response.get("answer", "")
    if trust and not fields:  # a form can hold a password, so what was typed into one is never written down
        why = f' (asked: {verdict.basis})' if verdict else ''
        _keep(agent, trust, question, answer, f'the owner{why}', choices=options if not multi_select else None)
    return answer


def _trust_agent(agent):
    """The Host's Trust Agent, in the owner's own session only.

    A question in someone else's session is put to that person. The owner's policies must not answer for them, or
    tell them what he decided.
    """
    trust = getattr(agent, '_host_trust', None)
    if trust is None:
        return None
    requester = (agent.current_session or {}).get('requester')
    return trust if not requester or requester.get('level') == 'admin' else None


def may_run(agent, tool: str, args: dict) -> bool:
    """Whether one of the owner's rules lets this tool call run now, asked before the owner is. False: ask him.

    Raises ValueError when a rule of his says no.
    """
    if ((agent.current_session or {}).get('pending_tool') or {}).get('ruled'):
        return True   # settled when a guest asked for it (may_have)
    trust = _trust_agent(agent)
    if trust is None:
        return False
    question = _about(tool, args)
    verdict = trust.answer(question, ['Yes', 'No'], call=(tool, args))
    if verdict.outcome == 'ask':
        return False
    yes = verdict.outcome == 'answered' and verdict.answer == 'Yes'
    _keep(agent, trust, question, 'Yes' if yes else 'No', f'Trust Agent, {verdict.basis}',
          by='trust-agent', done=yes, tool=tool)
    if not yes:
        raise ValueError(_refused(verdict))
    return True


def may_have(agent, tool: str, args: dict) -> bool:
    """Whether one of the owner's rules lets the guest who asked have this from his accounts. Nobody is prompted, and
    the guest is not told what the rule says: it is in the record, for the owner."""
    trust = getattr(agent, '_host_trust', None)
    requester = (agent.current_session or {}).get('requester') or {}
    if trust is None or not requester.get('address'):
        return False
    question = _about(tool, args)
    verdict = trust.answer(question, ['Yes', 'No'], who=requester['address'], level=requester.get('level'), call=(tool, args))
    if verdict.outcome == 'ask':
        return False
    yes = verdict.outcome == 'answered' and verdict.answer == 'Yes'
    _keep(agent, trust, question, 'Yes' if yes else 'No', f'Trust Agent, {verdict.basis}',
          by='trust-agent', done=yes, tool=tool)
    return yes


def _about(tool: str, args: dict) -> str:
    from ..network.trust.judge import about_call
    try:
        where = Path.cwd().name
    except OSError:  # the folder was deleted under the agent
        where = ''
    return about_call(tool, args, where)


def _refused(verdict) -> str:
    return (f"NO. Answered by the Trust Agent, not by the owner: {verdict.basis}. Do not do this, and do not try "
            "another way to get the same thing done. Say that it was refused, and why.")


def _settled(verdict) -> str:
    if verdict.outcome == 'refused':
        return _refused(verdict)
    return f"{verdict.answer}\n\nAnswered by the Trust Agent, not by the owner. It goes by {verdict.basis}"


def _keep(agent, trust, question: str, answer: str, reason: str, *, by: str = 'owner',
          done: bool = True, choices=None, tool: str = "ask_user") -> None:
    """One line in the record: the question, the answer, and who or what gave it."""
    from .. import approvals
    from ..network.trust.judge import asks_for_a_secret
    if asks_for_a_secret(question):
        answer = '(not kept)'
    session = agent.current_session or {}
    approvals.append(trust._co_dir, {
        "path": "ask",
        "who": approvals.identity((session.get("requester") or {}).get("address")),
        "session": session.get("session_id"),
        "tool": tool,
        "args": approvals.short(question),
        "choices": approvals.choice_id(choices),
        "decision": "done" if done else "declined",
        "answer": approvals.short(str(answer)),
        "by": by,
        "reason": approvals.short(f"{answer}: {reason}"),
    })
