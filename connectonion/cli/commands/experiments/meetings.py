"""Meeting transcripts: Google Meet (Meet REST API) and Microsoft Teams (Graph online meetings).

Both providers keep a transcript only when someone turned transcription on
in the meeting, and both read it back as the signed-in user, so these
commands find nothing for a meeting the user could not open themselves.
`text` prints the transcript as "time  speaker: words" lines, the shape an
agent can quote from; --json keeps the provider's own records.
"""

import re
from typing import Optional

import typer

from .api import emit, google, graph, group, segment

MEET = "https://meet.googleapis.com/v2"
meet_app = group(
    "meet",
    "Google Meet: conference records, their transcripts, and transcript text.",
    "co auth google, but its sign-in does not ask for meetings.space.readonly yet, so this cannot work until it "
    "does; transcription must also have been on",
    "records",
)
teams_meeting_app = group(
    "teams-meeting",
    "Microsoft Teams meetings: find a meeting, list its transcripts, print transcript text.",
    "co auth microsoft on a work or school account, then co auth microsoft --transcripts once (Teams transcripts "
    "need OnlineMeetingTranscript.Read.All, which your organisation's administrator may have to approve; the normal "
    "sign-in never asks for it). find needs only the normal sign-in. Transcription must have been on in the meeting",
    "recent",
)


MEET_SCOPE = {"need": ("meetings.space.readonly", "meetings.space.created"),
              "missing": "Your Google sign-in does not include Google Meet records (meetings.space.readonly), "
                         "and co auth google does not ask for it yet."}
TRANSCRIPTS = {"need": ("OnlineMeetingTranscript.Read.All",),
               "missing": "Reading Teams transcripts needs OnlineMeetingTranscript.Read.All, which the normal Microsoft "
                          "sign-in leaves out. Add it once (your organisation's administrator may have to approve "
                          "it). Next: co auth microsoft --transcripts"}
MEETINGS = {"need": ("OnlineMeetings.Read", "OnlineMeetings.ReadWrite"),
            "missing": "Your Microsoft sign-in does not include Teams meetings (OnlineMeetings.Read); the core "
                       "sign-in leaves it out. Next: co auth microsoft"}


def _record_name(value: str, kind: str) -> str:
    """conferenceRecords/abc from abc or the full name; never a URL."""
    value = value.strip().strip("/")
    if value.startswith(kind + "/"):
        return value
    return f"{kind}/{segment(value)}"


@meet_app.command("records", epilog='Example: co meet records  |  co meet records --filter \'start_time>="2026-12-01T00:00:00Z"\'')
def meet_records(
    filter_: Optional[str] = typer.Option(None, "--filter", help="Meet API filter, e.g. space.meeting_code=\"abc-mnop-xyz\""),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size"),
    page_token: Optional[str] = typer.Option(None, help="nextPageToken from the previous JSON response"),
):
    """Read your recent Meet conference records, newest first. Read-only."""
    emit(google(f"{MEET}/conferenceRecords", params={"filter": filter_, "pageSize": limit, "pageToken": page_token},
                **MEET_SCOPE))


@meet_app.command("transcripts", epilog="Example: co meet transcripts conferenceRecords/<record-id>")
def meet_transcripts(record: str = typer.Argument(..., help="Conference record name or ID from records")):
    """Read the transcripts of one conference record, including their Google Docs copy. Read-only."""
    emit(google(f"{MEET}/{_record_name(record, 'conferenceRecords')}/transcripts", **MEET_SCOPE))


def _meet_entries(transcript: str) -> list:
    entries, token = [], None
    while True:
        page = google(f"{MEET}/{transcript}/entries", params={"pageSize": 100, "pageToken": token}, **MEET_SCOPE)
        entries += page.get("transcriptEntries", [])
        token = page.get("nextPageToken")
        if not token:
            return entries


def _meet_speakers(record: str) -> dict:
    names, token = {}, None
    while True:
        page = google(f"{MEET}/{record}/participants", params={"pageSize": 100, "pageToken": token},
                      **MEET_SCOPE)
        for person in page.get("participants", []):
            who = person.get("signedinUser") or person.get("anonymousUser") or person.get("phoneUser") or {}
            names[person.get("name", "")] = who.get("displayName") or "Unknown speaker"
        token = page.get("nextPageToken")
        if not token:
            return names


@meet_app.command("text", epilog="Example: co meet text conferenceRecords/<record-id>/transcripts/<transcript-id>")
def meet_text(
    transcript: str = typer.Argument(..., help="Full transcript name from transcripts"),
    json_output: bool = typer.Option(False, "--json", help="Print the provider's entries and speakers as JSON"),
):
    """Print a Meet transcript as time, speaker and words, one line per entry. Read-only."""
    if not transcript.startswith("conferenceRecords/") or "/transcripts/" not in transcript:
        raise typer.BadParameter("use the full name, conferenceRecords/<id>/transcripts/<id>, from co meet transcripts")
    record = transcript.split("/transcripts/", 1)[0]
    entries, speakers = _meet_entries(transcript), _meet_speakers(record)
    if json_output:
        emit({"transcriptEntries": entries, "speakers": speakers})
        return
    for entry in entries:
        clock = (entry.get("startTime") or "")[11:19]
        print(f"{clock}  {speakers.get(entry.get('participant', ''), 'Unknown speaker')}: {entry.get('text', '')}")


def _teams_join_link(event: dict) -> Optional[str]:
    link = (event.get("onlineMeeting") or {}).get("joinUrl") or ""
    return link if link.startswith("https://teams.microsoft.com/") else None


def _meeting_id(join_url: str) -> Optional[str]:
    quoted = join_url.replace("'", "''")
    found = graph("me/onlineMeetings", params={"$filter": f"JoinWebUrl eq '{quoted}'"}, **MEETINGS).get("value") or []
    return found[0].get("id") if found else None


@teams_meeting_app.command("recent", epilog="Example: co teams-meeting recent  |  co teams-meeting recent --days 30")
def teams_recent(days: int = typer.Option(14, "--days", min=1, max=60, help="How many days back to look")):
    """List your Teams meetings from the last days that have a transcript, newest first, from your calendar:
    meetings you organized and ones you were invited to. Read-only."""
    # Graph's getAllTranscripts takes only an app token, never a signed-in user's,
    # so the meetings come from the calendar and each one's transcripts are listed.
    from datetime import datetime, timedelta, timezone

    from .api import ExperimentError

    end = datetime.now(timezone.utc)
    window = {"startDateTime": (end - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "$select": "subject,start,end,isOnlineMeeting,onlineMeeting", "$orderby": "start/dateTime desc",
              "$top": 50}
    events = graph("me/calendarView", params=window, **TRANSCRIPTS).get("value", [])
    meetings, seen = [], set()
    for event in events:
        link = _teams_join_link(event)
        if not link or link in seen:
            continue
        seen.add(link)
        meeting = _meeting_id(link)
        if not meeting:
            continue
        try:
            transcripts = graph(f"me/onlineMeetings/{segment(meeting)}/transcripts", **TRANSCRIPTS).get("value", [])
        except ExperimentError as error:
            if error.status == 404:   # expired, or not a meeting this account can open
                continue
            raise
        if transcripts:
            meetings.append({"subject": event.get("subject"), "start": event.get("start"), "meetingId": meeting,
                             "transcripts": [{"id": item.get("id"), "createdDateTime": item.get("createdDateTime")}
                                             for item in transcripts]})
    emit({"meetings": meetings, "days": days,
          "next": "co teams-meeting text <meetingId> <transcriptId>" if meetings else
          "No transcript in this window; transcription must have been on in the meeting."})


@teams_meeting_app.command("find", epilog="Example: co teams-meeting find 'https://teams.microsoft.com/l/meetup-join/...'")
def teams_find(join_url: str = typer.Argument(..., help="The meeting's join link, from the invite")):
    """Find an online meeting's ID from its join link. Read-only."""
    if not join_url.startswith("https://teams.microsoft.com/"):
        raise typer.BadParameter("use the https://teams.microsoft.com/... join link from the invite")
    quoted = join_url.replace("'", "''")
    emit(graph("me/onlineMeetings", params={"$filter": f"JoinWebUrl eq '{quoted}'"}, **MEETINGS))


@teams_meeting_app.command("transcripts", epilog="Example: co teams-meeting transcripts <meeting-id>")
def teams_transcripts(meeting: str = typer.Argument(..., help="Online meeting ID from find")):
    """Read the transcripts kept for one online meeting. Read-only."""
    emit(graph(f"me/onlineMeetings/{segment(meeting)}/transcripts", **TRANSCRIPTS))


_VOICE = re.compile(r"<v ([^>]+)>(.*?)(?:</v>|$)", re.S)


def vtt_lines(vtt: str) -> list[str]:
    """WebVTT cues as 'time  speaker: words'; a cue without a voice tag keeps its text."""
    lines, clock = [], ""
    for block in vtt.replace("\r\n", "\n").split("\n\n"):
        for line in block.split("\n"):
            if "-->" in line:
                clock = line.split("-->")[0].strip().split(".")[0]
            elif line.strip() and line.strip() != "WEBVTT" and not line.strip().isdigit() \
                    and not re.fullmatch(r"[0-9a-f-]{8,}(/\d+-\d+)?", line.strip()):
                voiced = _VOICE.search(line)
                text = f"{voiced.group(1)}: {voiced.group(2).strip()}" if voiced else line.strip()
                lines.append(f"{clock}  {text}")
    return lines


@teams_meeting_app.command("text", epilog="Example: co teams-meeting text <meeting-id> <transcript-id>")
def teams_text(
    meeting: str = typer.Argument(..., help="Online meeting ID from find"),
    transcript: str = typer.Argument(..., help="Transcript ID from transcripts"),
    vtt: bool = typer.Option(False, "--vtt", help="Print the provider's WebVTT unchanged"),
):
    """Print a Teams transcript as time, speaker and words, one line per cue. Read-only."""
    content = graph(f"me/onlineMeetings/{segment(meeting)}/transcripts/{segment(transcript)}/content",
                    params={"$format": "text/vtt"}, raw=True, **TRANSCRIPTS)
    if vtt:
        print(content)
        return
    for line in vtt_lines(content):
        print(line)
