"""Register the experimental connectors in co's normal discovery tree (#2153).

Each group's help says it is experimental and names who to write to, so a user
who hits a problem reaches a person who can fix it.
"""

from .accounts import kakaotalk_app, quickbooks_app
from .agents import cue_app, dots_app, grokbot_app, muse_app
from .apple import calendar_app, mail_app, notes_app, reminders_app
from .business import confluence_app, hubspot_app, stripe_app, zendesk_app
from .business_reads import guesty_app, hostaway_app, xero_app
from .china_maps import amap_app, baidumap_app
from .developer import cloudflare_app, gitlab_app
from .enterprise import clickup_app, ga4_app, salesforce_app, servicenow_app
from .google import gdocs_app, gforms_app, gslides_app, gtasks_app
from .hass import hass_app
from .icloud import icloud_app
from .jianying import jianying_app
from .maps import maps_app
from .media import dropbox_app, figma_app, shopify_app
from .meituan import meituan_app
from .meetings import meet_app, teams_meeting_app
from .microsoft import excel_app, sharepoint_app, todo_app
from .native import dingtalk_app
from .notes import airtable_app
from .octoprint import octoprint_app
from .personal import anki_app, line_app, qq_app, ticktick_app
from .phone import android_app, iphone_app, watch_app
from .planes import planes_app
from .printer import print_app
from .ros import ros_app
from .sandbox import sandbox_app
from .scanner import scan_app
from .screen import screen_app
from .social import bluesky_app, linkedin_app, mastodon_app, reddit_app
from .tasks import todoist_app, trello_app
from .voice import elevenlabs_app, minimax_app
from .wecom import wecom_app
from .zapier import zapier_app

APPS = {
    "apple-notes": notes_app,
    "apple-reminders": reminders_app,
    "apple-calendar": calendar_app,
    "apple-mail": mail_app,
    "sandbox": sandbox_app,
    "gdocs": gdocs_app,
    "gslides": gslides_app,
    "gforms": gforms_app,
    "gtasks": gtasks_app,
    "meet": meet_app,
    "teams-meeting": teams_meeting_app,
    "maps": maps_app,
    "meituan": meituan_app,
    "amap": amap_app,
    "baidumap": baidumap_app,
    "android": android_app,
    "iphone": iphone_app,
    "watch": watch_app,
    "screen": screen_app,
    "print": print_app,
    "scan": scan_app,
    "hass": hass_app,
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
    "jianying": jianying_app,
    "shopify": shopify_app,
    "elevenlabs": elevenlabs_app,
    "minimax": minimax_app,
    "dingtalk": dingtalk_app,
    "wecom": wecom_app,
    "hostaway": hostaway_app,
    "guesty": guesty_app,
    "xero": xero_app,
    "bluesky": bluesky_app,
    "mastodon": mastodon_app,
    "reddit": reddit_app,
    "linkedin": linkedin_app,
    "cloudflare": cloudflare_app,
    "gitlab": gitlab_app,
    "clickup": clickup_app,
    "servicenow": servicenow_app,
    "salesforce": salesforce_app,
    "ga4": ga4_app,
    "planes": planes_app,
    "line": line_app,
    "qq": qq_app,
    "ros": ros_app,
    "anki": anki_app,
    "octoprint": octoprint_app,
    "ticktick": ticktick_app,
    "grokbot": grokbot_app,
    "muse": muse_app,
    "cue": cue_app,
    "dots": dots_app,
    "zapier": zapier_app,
    "quickbooks": quickbooks_app,
    "kakaotalk": kakaotalk_app,
    "icloud": icloud_app,
}


def register(app):
    from ..agent_index import EXPERIMENTS_PANEL
    from ..command_tips import NEXT

    for name, experiment in APPS.items():
        app.add_typer(experiment, name=name, rich_help_panel=EXPERIMENTS_PANEL)
        NEXT.setdefault(f"co {name} *", f"co {name} --help")
