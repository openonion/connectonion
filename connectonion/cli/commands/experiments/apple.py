"""Apple's own apps on this Mac: Notes (#4086), Reminders (#4087), Calendar (#4089) and Mail (#4090).

Apple has no public API for these, so each command runs a short JavaScript for
Automation script through osascript. What the caller typed travels as one JSON
argument and is never pasted into a script.
"""

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation, text_file

SETUP = "macOS only; no login. The first command makes macOS ask whether your terminal may control {app}"
OUTPUT = "JSON on stdout, read from the app on this Mac; nothing is uploaded"


def _apple(name: str, app: str, description: str, example: str) -> typer.Typer:
    return group(name, description, SETUP.format(app=app), example, output=OUTPUT)


notes_app = _apple("apple-notes", "Notes", "Apple Notes: folders, list, search, read and create.", "list -n 10")
reminders_app = _apple("apple-reminders", "Reminders", "Apple Reminders: lists, reminders, add and complete.", "list")
calendar_app = _apple("apple-calendar", "Calendar", "Apple Calendar: calendars, events and new events.", "events")
mail_app = _apple("apple-mail", "Mail", "Apple Mail: accounts, messages and drafts. It never sends.", "list -n 10")

LIMIT = typer.Option(20, "--limit", "-n", min=1, max=200, help="How many to return")
WHEN = ["%Y-%m-%d", "%Y-%m-%dT%H:%M"]

# Runs before every script: `app` is the application, `input` the caller's values.
_PRELUDE = """
const pad = n => String(Math.trunc(Math.abs(n))).padStart(2, '0');
const iso = d => {
  if (!d) return null;
  const off = -d.getTimezoneOffset();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:` +
    `${pad(d.getSeconds())}${off < 0 ? '-' : '+'}${pad(off / 60)}:${pad(off % 60)}`;
};
const named = (items, name, kind) => {
  const at = items.name().indexOf(name);
  if (at < 0) throw new Error(`No ${kind} named ${name}`);
  return items[at];
};
function run(argv) {
  const input = JSON.parse(argv[0]);
  const app = Application(input.app);
  return JSON.stringify(main(app, input));
}
"""


def _run(app: str, script: str, **values):
    """Run one script in an Apple app and return what it answered."""
    osascript = shutil.which("osascript")
    if not osascript:
        raise ExperimentError(f"This needs the {app} app, so it works only on macOS.")
    argument = json.dumps({"app": app, **values})
    try:
        done = subprocess.run([osascript, "-l", "JavaScript", "-e", _PRELUDE + script, argument],
                              capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"{app} did not answer within two minutes. macOS may be waiting for you to allow access "
                              "in a dialog; answer it and run the command again.") from None
    if done.returncode:
        raise ExperimentError(_reason(app, done.stderr.strip()))
    return json.loads(done.stdout)


def _reason(app: str, error: str) -> str:
    if "-1743" in error:
        return (f"macOS does not let this terminal control {app}. Open System Settings > Privacy & Security > Automation, "
                f"turn on {app} under your terminal app, and run the command again.")
    return f"{app} refused: {error}"


def _local(moment: Optional[datetime]) -> Optional[str]:
    return moment.astimezone().isoformat() if moment else None


def _check(app: str, count: str) -> None:
    emit({"app": app, "reachable": True, **_run(app, f"const main = app => ({count});")})


# -- Notes ----------------------------------------------------------------------

_NOTE_ROWS = """
const rows = (notes, limit) => {
  const ids = notes.id(), titles = notes.name(), changed = notes.modificationDate(), locked = notes.passwordProtected();
  return ids.map((id, i) => ({ id, title: titles[i], modified: changed[i], locked: locked[i] }))
    .sort((a, b) => b.modified - a.modified).slice(0, limit)
    .map(row => ({ ...row, modified: iso(row.modified) }));
};
"""


@notes_app.command("check", epilog="Example: co apple-notes check")
def notes_check():
    """Check that Notes answers and this terminal may control it. Read-only."""
    _check("Notes", "{ folders: app.folders.length }")


@notes_app.command("folders", epilog="Example: co apple-notes folders")
def notes_folders():
    """Read the folders in each account. Read-only."""
    emit(_run("Notes", """const main = app => app.accounts().flatMap(account => {
      const names = account.folders.name();
      return account.folders.id().map((id, i) => ({ id, folder: names[i], account: account.name() }));
    });"""))


@notes_app.command("list", epilog='Example: co apple-notes list --folder "Work" -n 10')
def notes_list(folder: Optional[str] = typer.Option(None, help="Folder name from folders; omitted reads every folder"),
               limit: int = LIMIT):
    """Read note titles, last changed first. Every folder includes Recently Deleted. Read-only."""
    emit(_run("Notes", _NOTE_ROWS + """const main = (app, input) =>
      rows(input.folder ? named(app.folders, input.folder, 'folder').notes : app.notes, input.limit);""",
              folder=folder, limit=limit))


@notes_app.command("search", epilog='Example: co apple-notes search "invoice"')
def notes_search(query: str = typer.Argument(..., help="Text in the title or body"), limit: int = LIMIT):
    """Search titles and text, last changed first. The text of a locked note is not searched. Read-only."""
    emit(_run("Notes", _NOTE_ROWS + """const main = (app, input) => rows(app.notes.whose({ _or: [
      { name: { _contains: input.query } }, { plaintext: { _contains: input.query } }] }), input.limit);""",
              query=query, limit=limit))


@notes_app.command("read", epilog="Example: co apple-notes read <note-id>")
def notes_read(note: str = typer.Argument(..., help="Note ID from list or search")):
    """Read one note as plain text, without formatting or attachments. A locked note has no text. Read-only."""
    emit(_run("Notes", """const main = (app, input) => {
      const note = app.notes.byId(input.note), locked = note.passwordProtected();
      return { id: note.id(), title: note.name(), folder: note.container().name(), created: iso(note.creationDate()),
        modified: iso(note.modificationDate()), locked, text: locked ? null : note.plaintext() };
    };""", note=note))


@notes_app.command("create", epilog='Example: co apple-notes create "Trip plan" --input-file plan.txt --yes')
def notes_create(
    title: str = typer.Argument(..., help="First line of the note"),
    folder: Optional[str] = typer.Option(None, help="Folder name from folders; omitted uses Notes' default"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Plain text as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the note; otherwise preview"),
):
    """Creates a note from plain text only with --yes."""
    body = {"title": title, "folder": folder, "text": text_file(input_file) if input_file else ""}
    if mutation(yes, "Create Apple note", body):
        emit(_run("Notes", """const main = (app, input) => {
          const html = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
          const lines = input.text ? input.text.split('\\n').map(line => `<div>${html(line) || '<br>'}</div>`) : [];
          const folder = input.folder ? named(app.folders, input.folder, 'folder') : app.defaultAccount.defaultFolder;
          const note = app.Note({ body: `<h1>${html(input.title)}</h1>` + lines.join('') });
          folder.notes.push(note);
          return { id: note.id(), title: note.name() };
        };""", **body))


# -- Reminders --------------------------------------------------------------------

@reminders_app.command("check", epilog="Example: co apple-reminders check")
def reminders_check():
    """Check that Reminders answers and this terminal may control it. Read-only."""
    _check("Reminders", "{ lists: app.lists.length }")


@reminders_app.command("lists", epilog="Example: co apple-reminders lists")
def reminders_lists():
    """Read your reminder lists. Read-only."""
    emit(_run("Reminders", """const main = app => {
      const names = app.lists.name();
      return app.lists.id().map((id, i) => ({ id, list: names[i] }));
    };"""))


@reminders_app.command("list", epilog='Example: co apple-reminders list --list "Home" --all')
def reminders_list(
    list_name: Optional[str] = typer.Option(None, "--list", help="List name from lists; omitted reads every list"),
    everything: bool = typer.Option(False, "--all", help="Include completed reminders"),
):
    """Read open reminders, with due times in this Mac's timezone. Read-only."""
    emit(_run("Reminders", """const main = (app, input) => {
      const lists = input.list ? [named(app.lists, input.list, 'list')] : app.lists();
      return lists.flatMap(list => {
        const found = input.all ? list.reminders : list.reminders.whose({ completed: false });
        const name = list.name(), titles = found.name(), notes = found.body(), due = found.dueDate(), done = found.completed();
        return found.id().map((id, i) => ({ id, list: name, title: titles[i], notes: notes[i], due: iso(due[i]), completed: done[i] }));
      });
    };""", list=list_name, all=everything))


@reminders_app.command("add", epilog='Example: co apple-reminders add "Call the bank" --due 2027-01-05T09:00 --yes')
def reminders_add(
    title: str = typer.Argument(..., help="What to be reminded of"),
    list_name: Optional[str] = typer.Option(None, "--list", help="List name from lists; omitted uses the default list"),
    due: Optional[datetime] = typer.Option(None, formats=WHEN, help="When, in this Mac's timezone; a date alone means midnight"),
    notes: Optional[str] = typer.Option(None, help="Text under the title"),
    yes: bool = typer.Option(False, help="Add the reminder; otherwise preview"),
):
    """Creates a reminder only with --yes."""
    body = {"title": title, "list": list_name, "due": _local(due), "notes": notes}
    if mutation(yes, "Add Apple reminder", body):
        emit(_run("Reminders", """const main = (app, input) => {
          const list = input.list ? named(app.lists, input.list, 'list') : app.defaultList;
          const fields = { name: input.title };
          if (input.notes) fields.body = input.notes;
          if (input.due) fields.dueDate = new Date(input.due);
          const reminder = app.Reminder(fields);
          list.reminders.push(reminder);
          return { id: reminder.id(), title: reminder.name(), due: iso(reminder.dueDate()) };
        };""", **body))


@reminders_app.command("complete", epilog="Example: co apple-reminders complete <reminder-id> --yes")
def reminders_complete(reminder: str = typer.Argument(..., help="Reminder ID from list"),
                       yes: bool = typer.Option(False, help="Complete it; otherwise preview")):
    """Changes a reminder to completed only with --yes."""
    if mutation(yes, "Complete Apple reminder", {"completed": True}, {"reminder": reminder}):
        emit(_run("Reminders", """const main = (app, input) => {
          const reminder = app.reminders.byId(input.reminder);
          reminder.completed = true;
          return { id: reminder.id(), title: reminder.name(), completed: reminder.completed() };
        };""", reminder=reminder))


# -- Calendar ---------------------------------------------------------------------

@calendar_app.command("check", epilog="Example: co apple-calendar check")
def calendar_check():
    """Check that Calendar answers and this terminal may control it. Read-only."""
    _check("Calendar", "{ calendars: app.calendars.length }")


@calendar_app.command("calendars", epilog="Example: co apple-calendar calendars")
def calendar_calendars():
    """Read calendar names and whether events can be added. Read-only."""
    emit(_run("Calendar", """const main = app => {
      const writable = app.calendars.writable();
      return app.calendars.name().map((calendar, i) => ({ calendar, writable: writable[i] }));
    };"""))


@calendar_app.command("events", epilog='Example: co apple-calendar events --calendar "Work" --from 2027-01-04 --to 2027-01-09')
def calendar_events(
    calendar: Optional[str] = typer.Option(None, help="Calendar name from calendars; omitted reads all, which is slower"),
    since: Optional[datetime] = typer.Option(None, "--from", formats=WHEN, help="Start; omitted means today"),
    until: Optional[datetime] = typer.Option(None, "--to", formats=WHEN, help="End, not included; omitted means 7 days after --from"),
):
    """Read one-off events, and separately the rules of repeating ones. Read-only.

    Calendar does not expand repeats for scripts: `recurring` lists each repeating
    event that began before --to, with its first time and its rule. Work out from
    the rule whether it falls in your range.
    """
    start = since or datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    end = until or start + timedelta(days=7)
    if end <= start:
        raise typer.BadParameter("--to must be after --from.")
    emit(_run("Calendar", """const main = (app, input) => {
      const from = new Date(input.from), to = new Date(input.to), events = [], recurring = [];
      const calendars = input.calendar ? [named(app.calendars, input.calendar, 'calendar')] : app.calendars();
      for (const calendar of calendars) {
        const name = calendar.name();
        const read = (found, into, repeats) => {
          const ids = found.uid(), titles = found.summary(), starts = found.startDate(), ends = found.endDate(),
            allDay = found.alldayEvent(), places = found.location(), rules = found.recurrence();
          ids.forEach((id, i) => {
            if (Boolean(rules[i]) !== repeats) return;
            const row = { id, calendar: name, title: titles[i], start: iso(starts[i]), end: iso(ends[i]),
              all_day: allDay[i], location: places[i] };
            into.push(repeats ? { ...row, rule: rules[i] } : row);
          });
        };
        read(calendar.events.whose({ _and: [{ startDate: { _lessThan: to } }, { endDate: { _greaterThan: from } }] }), events, false);
        read(calendar.events.whose({ _and: [{ startDate: { _lessThan: to } }, { recurrence: { _beginsWith: 'FREQ' } }] }), recurring, true);
      }
      events.sort((a, b) => new Date(a.start) - new Date(b.start));
      return { from: iso(from), to: iso(to), events, recurring };
    };""", calendar=calendar, **{"from": _local(start), "to": _local(end)}))


@calendar_app.command("add", epilog='Example: co apple-calendar add "Dentist" --calendar Home --start 2027-01-05T09:00 --end 2027-01-05T09:30 --yes')
def calendar_add(
    title: str = typer.Argument(..., help="Event title"),
    calendar: str = typer.Option(..., help="Calendar name from calendars; it must be writable"),
    start: datetime = typer.Option(..., formats=WHEN, help="Start in this Mac's timezone"),
    end: datetime = typer.Option(..., formats=WHEN, help="End in this Mac's timezone"),
    location: Optional[str] = typer.Option(None, help="Place"),
    yes: bool = typer.Option(False, help="Add the event; otherwise preview"),
):
    """Creates an event, without invitees, only with --yes."""
    if end <= start:
        raise typer.BadParameter("--end must be after --start.")
    body = {"title": title, "calendar": calendar, "start": _local(start), "end": _local(end), "location": location}
    if mutation(yes, "Add Apple Calendar event", body):
        emit(_run("Calendar", """const main = (app, input) => {
          const fields = { summary: input.title, startDate: new Date(input.start), endDate: new Date(input.end) };
          if (input.location) fields.location = input.location;
          const event = app.Event(fields);
          named(app.calendars, input.calendar, 'calendar').events.push(event);
          return { id: event.uid(), title: event.summary(), start: iso(event.startDate()), end: iso(event.endDate()) };
        };""", **body))


# -- Mail -------------------------------------------------------------------------

_MAILBOX = """
const box = (app, input) => {
  if (!input.mailbox) return input.account ? named(named(app.accounts, input.account, 'account').mailboxes, 'INBOX', 'mailbox') : app.inbox;
  if (!input.account) throw new Error('Give --account with --mailbox');
  return named(named(app.accounts, input.account, 'account').mailboxes, input.mailbox, 'mailbox');
};
"""
ACCOUNT = typer.Option(None, help="Account name from accounts")
MAILBOX = typer.Option(None, help="Mailbox name from accounts, with --account; omitted means the inbox")


@mail_app.command("check", epilog="Example: co apple-mail check")
def mail_check():
    """Check that Mail answers and this terminal may control it. Read-only."""
    _check("Mail", "{ accounts: app.accounts.length }")


@mail_app.command("accounts", epilog="Example: co apple-mail accounts")
def mail_accounts():
    """Read the accounts and their mailboxes. Read-only."""
    emit(_run("Mail", """const main = app => app.accounts().map(account => ({
      account: account.name(), addresses: account.emailAddresses(), mailboxes: account.mailboxes.name() }));"""))


@mail_app.command("list", epilog='Example: co apple-mail list --account "iCloud" --mailbox "Archive" -n 10')
def mail_list(account: Optional[str] = ACCOUNT, mailbox: Optional[str] = MAILBOX, limit: int = LIMIT):
    """Read the first messages of a mailbox, in Mail's own order. Leaves read and unread as they are. Read-only."""
    emit(_run("Mail", _MAILBOX + """const main = (app, input) => {
      const messages = box(app, input).messages, count = Math.min(messages.length, input.limit), rows = [];
      for (let i = 0; i < count; i++) {
        const m = messages[i];
        rows.push({ id: m.id(), subject: m.subject(), from: m.sender(), received: iso(m.dateReceived()), read: m.readStatus() });
      }
      return rows;
    };""", account=account, mailbox=mailbox, limit=limit))


@mail_app.command("read", epilog="Example: co apple-mail read 12345")
def mail_read(message: int = typer.Argument(..., help="Message ID from list"),
              account: Optional[str] = ACCOUNT, mailbox: Optional[str] = MAILBOX):
    """Read one message as plain text; name the same mailbox as in list. An unread message stays unread. Read-only."""
    emit(_run("Mail", _MAILBOX + """const main = (app, input) => {
      const m = box(app, input).messages.byId(input.message), read = m.readStatus();
      const row = { id: m.id(), message_id: m.messageId(), subject: m.subject(), from: m.sender(),
        to: m.toRecipients.address(), cc: m.ccRecipients.address(), received: iso(m.dateReceived()), read, text: m.content() };
      if (m.readStatus() !== read) m.readStatus = read;
      return row;
    };""", message=message, account=account, mailbox=mailbox))


@mail_app.command("draft", epilog='Example: co apple-mail draft --to alice@example.com --subject "Hello" --input-file note.txt --yes')
def mail_draft(
    to: list[str] = typer.Option(..., help="Recipient address; repeat for more"),
    subject: str = typer.Option(..., help="Subject line"),
    input_file: str = typer.Option(..., "--input-file", help="Plain text as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the draft; otherwise preview"),
):
    """Creates a draft and opens it in Mail only with --yes. There is no command that sends it."""
    body = {"to": to, "subject": subject, "text": text_file(input_file)}
    if mutation(yes, "Create Apple Mail draft", body):
        emit(_run("Mail", """const main = (app, input) => {
          const draft = app.OutgoingMessage({ subject: input.subject, content: input.text, visible: true });
          app.outgoingMessages.push(draft);
          input.to.forEach(address => draft.toRecipients.push(app.Recipient({ address })));
          draft.save();
          return { draft: true, subject: draft.subject(), to: draft.toRecipients.address() };
        };""", **body))
