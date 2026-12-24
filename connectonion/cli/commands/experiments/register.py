"""Register the experimental connectors in co's normal discovery tree (#2153).

None of these has been run against a real account yet. Each group's help says
so and names where to report a problem, so a user who hits one knows what
they are holding before they rely on it.
"""

from .apple import calendar_app, mail_app, notes_app, reminders_app
from .business import confluence_app, hubspot_app, stripe_app, zendesk_app
from .business_reads import guesty_app, hostaway_app, xero_app
from .google import gdocs_app, gforms_app, gslides_app, gtasks_app
from .maps import maps_app
from .meetings import meet_app, teams_meeting_app
from .media import dropbox_app, figma_app, shopify_app
from .microsoft import excel_app, sharepoint_app, todo_app
from .native import dingtalk_app
from .notes import airtable_app
from .social import bluesky_app, linkedin_app, mastodon_app, reddit_app
from .tasks import todoist_app, trello_app

APPS = {
    "apple-notes": notes_app,
    "apple-reminders": reminders_app,
    "apple-calendar": calendar_app,
    "apple-mail": mail_app,
    "gdocs": gdocs_app,
    "gslides": gslides_app,
    "gforms": gforms_app,
    "gtasks": gtasks_app,
    "meet": meet_app,
    "teams-meeting": teams_meeting_app,
    "maps": maps_app,
    "sharepoint": sharepoint_app,
    "excel": excel_app,
    "todo": todo_app,
    "airtable": airtable_app,
    "todoist": todoist_app,
    "trello": trello_app,
    "hubspot": hubspot_app,
    "stripe": stripe_app,
    "confluence": confluence_app,
    "zendesk": zendesk_app,
    "dropbox": dropbox_app,
    "figma": figma_app,
    "shopify": shopify_app,
    "dingtalk": dingtalk_app,
    "hostaway": hostaway_app,
    "guesty": guesty_app,
    "xero": xero_app,
    "bluesky": bluesky_app,
    "mastodon": mastodon_app,
    "reddit": reddit_app,
    "linkedin": linkedin_app,
}


def register(app):
    from ..agent_index import EXPERIMENTS_PANEL
    from ..command_tips import NEXT

    for name, experiment in APPS.items():
        app.add_typer(experiment, name=name, rich_help_panel=EXPERIMENTS_PANEL)
        NEXT[f"co {name} *"] = f"co {name} --help"
