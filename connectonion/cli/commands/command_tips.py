"""Copyable next commands retain the explicitly selected account in every shell.

Every tip printed by this CLI names a `co` command spelled out, because the
reader is usually an agent that has nothing but this output and will otherwise
invent a command name. tests/unit/test_cli_tips_name_real_commands.py sweeps
the source for tip strings and checks each named command against the register.
"""

import os
import re
import sys
from pathlib import Path
from typing import Sequence

from ...environment import explicit_env_file, selected_command


def selected_tip(message: str) -> str:
    """Apply the selector to CLI-authored tips, never to provider text or content."""
    if explicit_env_file() is None:
        return message
    # A real command, because the tip sweep reads every `co …` string in this
    # package and would flag a made-up one.
    prefix = selected_command("co status").removesuffix("status")
    return re.sub(r"(?<![\w-])co (?!\-\-env-file\b)", lambda _: prefix, message)


# Whether anything in this process has already told the caller what to run.
#
# `_OneSuggestion.main` adds `Next: co <group> --help` to a bare exit 2, because
# Click's own usage errors never reach a handler and "Try --help" names a flag
# rather than a command. But exit 2 is also what a handler raises when it refuses
# on purpose, and those have already named something far better — so the net was
# firing on top of a good tip and printing two. An agent reading `2>&1` sees the
# generic one first and resolves the fork by guessing.
_NEXT_STEP_NAMED = False

# "Next:" is the whole contract — a message without one has named no command, so
# the net must still fire for it.
_NAMES_A_NEXT_STEP = re.compile(r"(?m)^\s*Next:|(?<=[.\s])Next: ")


def next_step_already_named() -> bool:
    """True once something in this run has printed a `Next:` line."""
    return _NEXT_STEP_NAMED


def mark_next_step_named() -> None:
    """Record that a handler named the next step itself, on a stream print_tip
    does not use (stderr, so --json stdout stays parseable). Without it the exit-2
    net adds a second, generic tip under the real one."""
    global _NEXT_STEP_NAMED
    _NEXT_STEP_NAMED = True


def forget_next_step_named() -> None:
    """Reset the flag. For tests, which run many commands in one process."""
    global _NEXT_STEP_NAMED
    _NEXT_STEP_NAMED = False


def _print_styled(line: str, stderr: bool = False) -> None:
    """In a terminal, the line in co's look (#1997); anywhere else the same words, plain, as they always were."""
    from .. import style

    out = style.console(stderr=stderr)
    if out.is_terminal:
        out.print(style.markup(line), emoji=False)
    else:
        print(line, file=out.file, flush=True)


def print_tip(message: str) -> None:
    """Print an unwrapped tip, its command coloured in a terminal; markup in a user-supplied path stays literal."""
    global _NEXT_STEP_NAMED
    message = re.sub(r"\[/?(?:bold|dim|yellow|cyan|red|green)(?: [a-z]+)?\]", "", message)
    if _NAMES_A_NEXT_STEP.search(message):
        _NEXT_STEP_NAMED = True
    _print_styled(selected_tip(message))


def rotating_tip(group: str, tips: Sequence[str]) -> str:
    """The next tip from `tips`, advancing a per-group cursor kept in ~/.co.

    For commands with no single next step — `co status`, or any `co browser`
    verb — where the useful thing to teach is the rest of the surface, one
    tip per run. Rotation was written for the browser and lived there; a
    second caller is what made it a shared helper. The cursor file is
    ~/.co/.<group>_tip, so the browser keeps the path it already had.

    A garbled cursor (two commands racing the write) resets to the first tip
    rather than crashing the command it decorates.
    """
    state = Path.home() / ".co" / f".{group}_tip"
    raw = state.read_text(encoding="utf-8").strip() if state.exists() else ""
    idx = int(raw) if raw.isdigit() else 0
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(str((idx + 1) % len(tips)), encoding="utf-8")
    return selected_tip(tips[idx % len(tips)])


HANDLER = None   # the handler prints its own, data-dependent tip (e.g. "co gmail read <#>")

# The next step after each command, printed by _OneSuggestion.invoke when the
# command returns normally. A value is the tip; HANDLER means the handler
# already prints one that depends on what it found — a listing that says
# "co gmail read <#>" only when there is something to read — and a static
# line here would be a second, contradicting tip. A key ending in " *"
# covers every command under that group (syno, gmail and the other Google
# surfaces all tip from one shared exit point).
#
# Audited 2026-09-08 over every command: which ended on a URL, a file path,
# `✓ done.` or nothing. Everything below that is not HANDLER was one of those.
NEXT = {
    "co jira verify": HANDLER,
    "co jira changes": HANDLER,
    "co jira show": HANDLER,
    "co jira projects": HANDLER,
    "co jira issues": HANDLER,
    "co jianying status": "co jianying drafts",
    "co jianying drafts": 'co jianying edit "<what to change>" --draft <project_id>',
    "co jianying edit": HANDLER,      # the preview names --yes; a started edit names its task command
    "co jianying task": HANDLER,      # depends on the answer: wait on, answer a question, or export
    "co jianying cancel": HANDLER,
    "co jianying export": HANDLER,    # an unfinished export names the --request-id to repeat
    "co jianying tools": HANDLER,
    "co jianying call": HANDLER,
    "co ros topics": "co ros read <topic>",
    "co ros read": HANDLER,           # the message is the answer
    "co ros look": HANDLER,           # the path stands alone: with a tip under it co ai would not look at the picture
    "co ros actions": "co ros goal <action> '<goal>'",
    "co ros goal": HANDLER,           # the preview names --yes; a goal that failed names what to read or stop
    "co ros drive": HANDLER,
    "co ros stop": HANDLER,           # what was stopped is the answer
    "co screen windows": "co screen shot --window <id>",
    "co screen shot": HANDLER,        # the path stands alone: with a tip under it co ai would not look at the picture
    "co screen record": HANDLER,      # in the background it names co screen stop
    "co screen stop": HANDLER,        # the video is the answer
    # -- top level --
    "co ai": HANDLER,                 # the answer is the output
    "co asr": HANDLER,                # transcript is the answer; failed/partial results name recovery
    "co approvals": "co approvals --who <address> shows one requester",
    "co announce": "Give subscribers the address they follow:  co keys",
    "co auth": HANDLER,               # every path ends "Next: co status" / "co outlook inbox"
    "co browser": HANDLER,            # rotating tip on stderr; `import` names its own go_to check; exits by raise
    "co claude run": 'Continue this Claude session:  co claude run "<next task>" --session <session-id>',
    "co call": HANDLER,               # prints the remote's own output; exits by raise
    "co send": "On the receiving machine:  co receive",
    "co receive": "Another agent sends here with:  co send <this agent's address> <file>",
    "co commands": HANDLER,
    "co audit": HANDLER,              # names --review, or the rerun after a fix           # ends with the --help pointer itself
    "co copy": HANDLER,               # "co copy --list" after a copy; --list ends with usage
    "co create": HANDLER,             # "co deploy" after the resources block
    "co deploy": HANDLER,             # no --to: "co server add"; --to: the journalctl line
    "co host": HANDLER,               # runs until stopped; agent.py's banner is the output, or exits by raise
    "co doctor": HANDLER,             # "run 'co auth'" only when not authenticated
    "co benchmark list": HANDLER,     # empty: the schema and "check"; else "check <first invalid>"
    "co benchmark check": HANDLER,    # valid: "co eval run <name> ..."; invalid: "check <name>" again
    "co eval run": HANDLER,           # "co eval report <name> --latest"
    "co eval report": HANDLER,        # the first failing case, or "add a harder case"
    "co eval legacy": HANDLER,        # the older evals print their own tip (LEGACY_EVAL_TIP in main.py)
    "co fetch": HANDLER,              # the page is the output; a cross-site redirect names "co fetch <target>"
    "co search": HANDLER,             # "co fetch <first result>"; a failure names "--engine ddg"
    "co init": HANDLER,               # global: "co init ./"; project: "co deploy --to <server>"
    "co keys": HANDLER,               # "co keys --reveal" / "co status" / "co keys --ssh --write"
    "co proxy": HANDLER,              # every verb ends with a co proxy command; exits by raise
    "co remote-browser": HANDLER,     # prints the remote's next_actions; exits by raise
    "co reset": "Confirm the new identity:  co status",
    "co setup": "Preview what would be published:  co announce --dry-run",
    "co status": HANDLER,             # rotating STATUS_TIPS
    "co transfer": HANDLER,           # "co transfer list" / "co transfer <address> <amount>"
    # -- groups --
    "co feishu listen": "co feishu receive --timeout 0",
    "co feishu receive": "co feishu reply <message-id>",
    "co feishu download": "co feishu reply <message-id>",
    "co feishu send": "co feishu receive --timeout 0",
    "co feishu reply": "co feishu receive --timeout 0",
    "co feishu done": "co feishu receive --timeout 0",
    "co feishu edit": "co feishu log",
    "co feishu delete": "co feishu log",
    "co feishu react": "co feishu log",
    "co feishu check": HANDLER,  # every branch of _report_connection names its own
    "co feishu ls": "co feishu receive --timeout 0",
    "co feishu chats": HANDLER,
    "co feishu log": "co feishu ls",
    "co feishu consume": "co feishu ls",
    "co feishu lookup": HANDLER,  # names the id it found
    "co feishu groups": HANDLER,
    "co feishu contacts add": HANDLER,
    "co feishu contacts ls": HANDLER,
    "co feishu contacts rm": "co feishu contacts ls",
    "co feishu work *": "co feishu work --help",
    "co lark listen": "co lark receive --timeout 0",
    "co lark receive": "co lark reply <message-id>",
    "co lark download": "co lark reply <message-id>",
    "co lark send": "co lark receive --timeout 0",
    "co lark reply": "co lark receive --timeout 0",
    "co lark done": "co lark receive --timeout 0",
    "co lark edit": "co lark log",
    "co lark delete": "co lark log",
    "co lark react": "co lark log",
    "co lark check": HANDLER,  # every branch of _report_connection names its own
    "co lark ls": "co lark receive --timeout 0",
    "co lark chats": HANDLER,
    "co lark log": "co lark ls",
    "co lark consume": "co lark ls",
    "co lark lookup": HANDLER,  # names the id it found
    "co lark groups": HANDLER,
    "co lark contacts add": HANDLER,
    "co lark contacts ls": HANDLER,
    "co lark contacts rm": "co lark contacts ls",
    "co lark work *": "co lark work --help",
    "co whatsapp listen": "co whatsapp receive --timeout 0",
    "co whatsapp receive": "co whatsapp reply <message-id>",
    "co whatsapp send": "co whatsapp receive --timeout 0",
    "co whatsapp reply": "co whatsapp receive --timeout 0",
    "co whatsapp done": "co whatsapp receive --timeout 0",
    "co wechat *": HANDLER,            # doctor/key/chats/decrypt/export each print their own next step
    "co whatsapp edit": "co whatsapp log",
    "co whatsapp delete": "co whatsapp log",
    "co whatsapp react": "co whatsapp log",
    "co whatsapp group ls": HANDLER,  # names the first group it listed
    "co whatsapp group create": HANDLER,  # names the new chat id in its own tip
    "co whatsapp group add": HANDLER,
    "co whatsapp lookup": HANDLER,  # names the jid to save
    "co whatsapp contacts add": HANDLER,  # names the contact to send to
    "co whatsapp contacts ls": 'co whatsapp send "<name>" "<text>"',
    "co whatsapp contacts rm": "co whatsapp contacts ls",
    "co whatsapp download": "co whatsapp log",
    "co whatsapp check": HANDLER,  # every branch of _report_connection names its own
    "co whatsapp ls": "co whatsapp receive --timeout 0",
    "co whatsapp chats": HANDLER,
    "co whatsapp log": "co whatsapp ls",
    "co whatsapp consume": "co whatsapp ls",
    "co imessage listen": "co imessage receive --timeout 0",
    "co imessage receive": "co imessage reply <message-id>",
    "co imessage send": "co imessage receive --timeout 0",
    "co imessage reply": "co imessage receive --timeout 0",
    "co imessage done": "co imessage receive --timeout 0",
    "co imessage edit": "co imessage log",
    "co imessage delete": "co imessage log",
    "co imessage react": "co imessage log",
    "co imessage check": HANDLER,  # names what is missing: macOS, Full Disk Access, sign-in
    "co imessage ls": "co imessage receive --timeout 0",
    "co imessage chats": HANDLER,
    "co imessage log": "co imessage ls",
    "co imessage consume": "co imessage ls",
    "co imessage recent": HANDLER,  # names the newest chat it listed
    "co imessage read": HANDLER,
    "co imessage search": HANDLER,  # names the chat of the first match
    "co discord backfill": HANDLER,
    "co discord export": HANDLER,
    "co discord doctor": HANDLER,
    "co discord scan": HANDLER,
    "co discord automod list": HANDLER,
    "co discord automod create": HANDLER,
    "co discord automod delete": HANDLER,
    "co discord inbox": HANDLER,
    "co discord search": HANDLER,
    "co discord read": HANDLER,
    "co discord setup": HANDLER,
    "co discord bot": HANDLER,
    "co discord server *": HANDLER,
    "co discord role *": HANDLER,
    "co discord member *": HANDLER,
    "co discord channel *": HANDLER,
    "co discord invite *": HANDLER,
    "co discord listen": "co discord receive --timeout 0",
    "co discord receive": "co discord reply <message-id>",
    "co discord send": "co discord receive --timeout 0",
    "co discord reply": "co discord receive --timeout 0",
    "co discord done": "co discord receive --timeout 0",
    "co discord edit": HANDLER,
    "co discord delete": HANDLER,
    "co discord react": HANDLER,
    "co discord check": HANDLER,  # every branch of _report_connection names its own
    "co discord ls": "co discord receive --timeout 0",
    "co discord chats": HANDLER,
    "co discord log": "co discord ls",
    "co discord consume": "co discord ls",
    "co discord link": HANDLER,  # names listen, or listen --restart when one runs
    "co slack listen": "co slack receive --timeout 0",
    "co slack receive": "co slack reply <message-id>",
    "co slack send": "co slack receive --timeout 0",
    "co slack reply": "co slack receive --timeout 0",
    "co slack done": "co slack receive --timeout 0",
    "co slack edit": "co slack log",
    "co slack delete": "co slack log",
    "co slack react": "co slack log",
    "co slack check": HANDLER,  # every branch of _report_connection names its own
    "co slack ls": "co slack receive --timeout 0",
    "co slack chats": HANDLER,
    "co slack log": "co slack ls",
    "co slack consume": "co slack ls",
    "co github watch": "co github check",
    "co github unwatch": "co github watches",
    "co github watches": "co github check",
    "co github issues": "co github issue <owner/repo> <number>",
    "co github pulls": "co github watch <owner/repo>",
    "co github issue": "co github watch <owner/repo>",
    "co github listen": "co github receive --timeout 0",
    "co github receive": "co github done <message-id>",
    "co github done": "co github receive --timeout 0",
    "co github check": HANDLER,  # every branch of _report_connection names its own
    "co github ls": "co github receive --timeout 0",
    "co github chats": HANDLER,
    "co github log": "co github ls",
    "co github consume": "co github ls",
    # The read verbs (#2051) print their own Next: after the results, naming a
    # real id from them; this table's line would print first in a pipe.
    "co slack channels": HANDLER,
    "co slack history": HANDLER,
    "co slack thread": HANDLER,
    "co slack search": HANDLER,
    "co email open": HANDLER,
    "co email connect": "Read from the terminal:  co email inbox",
    "co email search": "Read a matching message:  co email read <#>",
    "co email mark-read": "Check unread mail:  co email inbox --unread",
    "co email mark-unread": "Check unread mail:  co email inbox --unread",
    "co email reply": "See your reply:  co email sent",
    "co email forward": "See the forwarded message:  co email sent",
    "co email tier": "See owned addresses:  co email addresses",
    "co email status": "Inspect sent mail:  co email sent",
    "co email attachments": "Download a file:  co email download <email-id> <attachment-id> --to ./attachments",
    "co email download": "Read the source message:  co email read <email-id>",
    "co email attachment-text": "Inspect source files:  co email attachments <email-id>",
    "co email raw": "Inspect attached files:  co email attachments <email-id>",
    "co email send": HANDLER,
    "co email inbox": HANDLER,
    "co email read": 'Reply from this address:  co email send <sender> "<subject>" "<body>"',
    "co email sent read": "Back to the list:  co email sent",
    "co email addresses": HANDLER,
    "co email change": "See the current address:  co email addresses",
    "co email quota": "See your mailbox plan:  co email tier",
    "co email delete-history": "Inspect remaining received mail:  co email inbox",
    "co email transfer prepare": "The recipient signs the request:  co email transfer accept <request-file> --out <approval-file>",
    "co email transfer accept": "Preview completion:  co email transfer complete <approval-file>",
    "co email transfer complete": "See owned addresses:  co email addresses",
    "co email domains": HANDLER,
    "co email setup": HANDLER,
    "co email default": "See every address and which is default:  co email addresses",
    "co email name": HANDLER,
    "co email share": HANDLER,
    "co email unshare": "See remaining grants:  co email share --list",
    "co email upgrade": "See the new balance:  co status",
    "co report": 'Only if there is more to add later:  co report <code> "<what changed>"',
    "co handoff send": HANDLER,
    "co handoff status": HANDLER,
    "co handoff contact": HANDLER,
    "co handoff inbox": HANDLER,
    "co handoff show": HANDLER,
    "co handoff open": HANDLER,
    "co handoff thread": HANDLER,      # ends with how to open the thread it wrote
    "co handoff follow": "co handoff status <id>",
    "co handoff accept": HANDLER,
    "co handoff ask": HANDLER,
    "co handoff answer": HANDLER,
    "co handoff withdraw": "co handoff status <id>",
    "co handoff done": HANDLER,
    "co env *": HANDLER,  # path/get intentionally remain bare values
    "co schedule list": "co schedule run <name>",
    "co schedule check": "co schedule list",
    "co schedule machine": HANDLER,
    "co schedule run": "co schedule list",
    "co schedule pause": HANDLER,  # names the resume for this entry
    "co schedule resume": "co schedule list",
    "co obsidian vaults": HANDLER,
    "co obsidian ls": HANDLER,
    "co obsidian read": HANDLER,
    "co obsidian search": HANDLER,
    "co obsidian changes": HANDLER,
    "co obsidian show": HANDLER,
    "co obsidian create": HANDLER,
    "co obsidian append": HANDLER,
    "co obsidian replace": HANDLER,
    "co onenote ls": HANDLER,        # each handler names the next onenote command (#1887)
    "co onenote pages": HANDLER,
    "co onenote read": HANDLER,
    "co onenote search": HANDLER,
    "co onenote append": HANDLER,
    "co onenote create": HANDLER,
    "co onenote changes": HANDLER,
    "co onenote show": HANDLER,
    "co onedrive ls": HANDLER,       # each handler names the next onedrive command (#3679)
    "co onedrive get": HANDLER,
    "co onedrive put": HANDLER,
    "co onedrive search": HANDLER,
    "co onedrive mkdir": HANDLER,
    "co onedrive mv": HANDLER,
    "co onedrive rm": HANDLER,
    "co teams check": HANDLER,       # each handler names the next teams command (#1907)
    "co teams chats": HANDLER,
    "co teams ls": HANDLER,
    "co teams read": HANDLER,
    "co teams send": HANDLER,
    "co teams teams": HANDLER,
    "co teams channels": HANDLER,
    "co outlook calendar *": HANDLER,
    "co gcalendar *": HANDLER,
    "co gsc *": HANDLER,  # JSON is the result. Errors include recovery guidance.
    "co gdrive *": HANDLER,
    "co gsheet list": HANDLER,       # names the first sheet's id
    "co gsheet read": "co gsheet update <sheet> --row <n> --set COLUMN=VALUE",
    "co gsheet append": HANDLER,     # names co gsheet read for the same sheet
    "co gsheet update": "co gsheet read <sheet>",
    "co gmail *": HANDLER,
    # Each co linear handler names the next command from what it found (#2049).
    "co mcp ls": HANDLER,            # names co mcp tools <server>
    "co mcp tools": HANDLER,         # names co mcp call <server> <tool>
    "co mcp call": HANDLER,          # the tool's data is the output; a preview names --yes
    "co linear issues": HANDLER,
    "co linear issue": HANDLER,
    "co linear search": HANDLER,
    "co linear teams": HANDLER,
    "co linear projects": HANDLER,
    "co linear states": HANDLER,
    "co linear labels": HANDLER,
    "co linear users": HANDLER,
    "co linear check": HANDLER,
    "co linear create": HANDLER,
    "co linear update": HANDLER,
    "co linear comment": HANDLER,
    "co asana check": HANDLER,
    "co asana projects": HANDLER,     # names the first row, or what to widen when nothing is listed
    "co asana tasks": HANDLER,
    "co asana task": HANDLER,         # the task's stories
    "co asana stories": HANDLER,
    "co asana changes": HANDLER,      # the first changed task, or where to look when none changed
    "co asana show": HANDLER,         # the task's stories
    "co asana update": HANDLER,       # preview → the same change with --yes; done → co asana task
    "co asana comment": HANDLER,
    # Every co rem command already ends by naming one next command, chosen from what
    # it found: `list` points at the first page, `search` at the first hit, a failed
    # `show` back at the category. A static line here would contradict that.
    "co rem *": HANDLER,
    "co project show": "Record what you did:  co project update --help",
    "co project find": "Read a whole project:  co project show <name>",
    "co project update": HANDLER,  # `attention` in its reply is the next step
    "co project share": HANDLER,  # `do` in its reply is the next step
    "co outlook inbox": HANDLER,
    "co outlook folders": HANDLER,   # names co outlook inbox --folder, with --mailbox when given
    "co outlook folder *": HANDLER,
    "co outlook mark": HANDLER,
    "co outlook archive": HANDLER,   # the way back, with the ID the email has now
    "co outlook move": HANDLER,
    "co outlook trash": HANDLER,     # the way back, with the ID the email has now
    "co outlook accounts default": "co outlook accounts",
    "co outlook accounts remove": "co outlook accounts",
    "co outlook read": HANDLER,
    "co outlook listen": "co outlook receive --timeout 0",
    "co outlook receive": "co outlook reply <message-id> \"<message>\"",
    "co outlook done": "co outlook receive --timeout 0",
    "co outlook check": HANDLER,  # every branch of _report_connection names its own
    "co outlook ls": "co outlook receive --timeout 0",
    "co outlook log": "co outlook ls",
    "co outlook reply": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook send": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook sent": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook search": HANDLER,
    "co outlook attachments": HANDLER,
    "co outlook download": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook scheduled": HANDLER,
    "co outlook drafts": HANDLER,
    "co outlook send-draft": HANDLER,
    "co outlook delete-draft": HANDLER,
    "co outlook cancel": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook contact add": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook contact list": HANDLER,  # 1.8.4 already emits a contextual next step
    "co outlook contact search": HANDLER,  # 1.8.4 already emits a contextual next step
    "co server add": HANDLER,
    "co server ls": HANDLER,
    "co server check": "Deploy to it:  co deploy --to <name>",
    "co server new": HANDLER,
    "co server ssh": "Deploy to it:  co deploy --to <name>",
    "co server fix-key": HANDLER,
    "co server forget": HANDLER,
    "co server destroy": "What you still have:  co server ls",
    "co server invoice": HANDLER,
    "co skills discover": "Copy one into ~/.co/skills:  co skills copy <name from this index>",
    "co skills copy": "What is installed now:  co skills list",
    "co skills manifest": "Preview what would be published:  co announce --dry-run",
    "co skills list": "Link them into Claude Code and Codex:  co skills link",
    "co skills link": "Check each source:  co skills discover --no-save",
    "co skills index": HANDLER,   # Next: co doctor, or co skills index after --remove
    "co sms pair": "Read what the phone uploads:  co sms inbox",
    "co sms inbox": "See paired phones:  co sms devices",
    "co sms devices revoke": "See remaining phones:  co sms devices",
    "co sub sync": HANDLER,
    "co sub list": HANDLER,
    "co sub remove": HANDLER,
    "co syno *": HANDLER,
    "co telegram send": 'Send another:  co telegram send <chat> "<message>"',
    # The inbox verbs beside it: the same table as feishu, lark and whatsapp.
    "co telegram listen": "co telegram receive --timeout 0",
    "co telegram receive": "co telegram reply <message-id>",
    "co telegram reply": "co telegram receive --timeout 0",
    "co telegram done": "co telegram receive --timeout 0",
    "co telegram edit": "co telegram log",
    "co telegram delete": "co telegram log",
    "co telegram react": "co telegram log",
    "co telegram check": HANDLER,  # every branch of _report_connection names its own
    "co telegram ls": "co telegram receive --timeout 0",
    "co telegram chats": HANDLER,
    "co telegram log": "co telegram ls",
    "co telegram consume": "co telegram ls",
    "co qq listen": "co qq receive --timeout 0",
    "co qq receive": "co qq reply <message-id>",
    "co qq reply": "co qq receive --timeout 0",
    "co qq done": "co qq receive --timeout 0",
    "co qq edit": "co qq log",
    "co qq delete": "co qq log",
    "co qq react": "co qq log",
    "co qq check": HANDLER,
    "co qq ls": "co qq receive --timeout 0",
    "co qq chats": HANDLER,
    "co qq log": "co qq ls",
    "co qq consume": "co qq ls",
    "co trust list": HANDLER,  # handler retains the selected trust directory
    "co trust level": HANDLER,  # the next step depends on the level it printed
    "co trust ask": HANDLER,  # a verdict for a script: one line and an exit code, no tip
    "co trust add": HANDLER,  # handler retains the selected trust directory
    "co trust remove": HANDLER,  # handler retains the selected trust directory
    "co trust block": HANDLER,  # handler retains the selected trust directory
    "co trust unblock": HANDLER,  # handler retains the selected trust directory
    "co trust admin add": HANDLER,  # handler retains the selected trust directory
    "co trust admin remove": HANDLER,  # handler retains the selected trust directory
    "co trust phone list": HANDLER,  # handler retains the selected trust directory
    "co trust phone remove": HANDLER,  # handler retains the selected trust directory
    # co vault: the first entry that can be filled, or the tab that was signed in.
    "co vault find": HANDLER,
    "co vault fill": HANDLER,
    # co mujoco: the same command line with the caller's own simulation file in it.
    "co mujoco *": HANDLER,
    # co canny: each handler names its next command from what Canny returned
    # (the first post's id, the exact --yes command after a preview).
    "co canny check": HANDLER,
    "co canny boards": HANDLER,
    "co canny posts": HANDLER,
    "co canny search": HANDLER,
    "co canny post": HANDLER,
    "co canny status": HANDLER,
    "co canny comment": HANDLER,
    "co canny changelog create": HANDLER,
    # co notion: each handler names its next command from what Notion returned
    # (the first row's id, the --cursor command for the next page).
    "co notion check": HANDLER,
    "co notion pages": HANDLER,
    "co notion search": HANDLER,
    "co notion page": HANDLER,
    "co notion db": HANDLER,
    "co notion columns": HANDLER,
    "co notion create": HANDLER,
    "co notion append": HANDLER,
    "co notion replace": HANDLER,
    "co notion add": HANDLER,
    "co notion update": HANDLER,
    "co notion comments": HANDLER,
    "co notion comment": HANDLER,
    "co notion trash": HANDLER,
    "co notion restore": HANDLER,
    # co granola: each handler names its next command from the inspected folder or note.
    "co granola check": HANDLER,
    "co granola folders": HANDLER,
    "co granola notes": HANDLER,
    "co granola changes": HANDLER,
    "co granola show": HANDLER,
    "co notion changes": HANDLER,
    "co notion show": HANDLER,
    "co youtube *": HANDLER,
    "co tiktok *": HANDLER,
    "co zapier *": HANDLER,  # each step names the next with the app filled in; a run prints Zapier's answer
}


def next_step_for(path: str):
    """The NEXT entry for a command path: exact key first, then the nearest
    `<group> *` wildcard. Missing → KeyError, which the coverage test turns
    into a named failure."""
    if path in NEXT:
        return NEXT[path]
    words = path.split()
    for n in range(len(words) - 1, 0, -1):
        key = " ".join(words[:n]) + " *"
        if key in NEXT:
            return NEXT[key]
    raise KeyError(path)


def tips_enabled() -> bool:
    """False when the user asked for no tips: `co --no-tips <command>` for one
    run, or CO_TIPS=off (also 0/false/no) in the environment for every run.
    Covers the Next: line and the rotating status/browser tips alike; error
    text is never a tip and is never suppressed."""
    if _SUPPRESSED:
        return False
    return os.environ.get("CO_TIPS", "").strip().lower() not in ("0", "off", "false", "no")


def success_tips_enabled() -> bool:
    """Whether a tip after a command that worked may go to stderr.

    Windows PowerShell 5.1 turns every captured stderr line into a red
    NativeCommandError, so there a success tip reads as a failure (#3113).
    On Windows it reaches only a terminal; a failure's own Next line is not a
    success tip and still goes to stderr beside the error.
    """
    return tips_enabled() and (sys.platform != "win32" or sys.stderr.isatty())


_SUPPRESSED = False


def suppress_tips() -> None:
    global _SUPPRESSED
    _SUPPRESSED = True


def print_next_step(path: str) -> None:
    """After a command returns normally, name the next command.

    Called from _OneSuggestion.invoke with the leaf's full path. Prints on
    stderr: stdout stays the command's data (a `--json` caller parses it),
    and stderr survives `| cat` and reaches a capturing agent all the same.
    Styled like every co Next line only when stderr is a terminal, so a log
    file gets plain text (#1997).

    A path mapped to HANDLER prints nothing here — the handler already
    printed a tip that depends on what it found, which this table cannot
    know. A path missing from the table also prints nothing, and the test
    in tests/unit/test_every_command_has_a_next_step.py fails on it.
    """
    if not success_tips_enabled():
        return
    try:
        tip = next_step_for(path)
    except KeyError:
        return          # the coverage test, not the user, reports this
    if tip:
        say_next(tip)


def say_next(tip: str) -> None:
    """A handler's own `Next:` line, on stderr like the table's: stdout stays one JSON object."""
    if success_tips_enabled():
        _print_styled(f"Next: {selected_tip(tip)}", stderr=True)


# What `co status` teaches, one per run. Each names a command, not a page:
# the purchase URL stays on the low-balance warning, where it is the fix.
STATUS_TIPS = [
    "Token expired or account changed? Re-authenticate:  co auth",
    "Something off with the install? Diagnose it:  co doctor",
    "See every command and subcommand, one per line:  co commands",
    "Show the keys behind this identity:  co keys",
    "Put an agent on a server you own:  co server ls",
]
