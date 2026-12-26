"""Register the experimental connectors in co's normal discovery tree (#2153).

Each group's help says it is experimental and names who to write to, so a user
who hits a problem reaches a person who can fix it.
"""

from .agents import cue_app, dots_app, grokbot_app, muse_app
from .blender import blender_app
from .books import books_app
from .almanac import almanac_app
from .boards import arduino_app, esp32_app
from .bank import bank_app, up_app
from .business import confluence_app, hubspot_app, stripe_app, zendesk_app
from .business_reads import guesty_app, hostaway_app, xero_app
from .caldav import caldav_app
from .camera import camera_app
from .cast import cast_app
from .china_maps import amap_app, baidumap_app
from .developer import cloudflare_app, gitlab_app
from .didi import didi_app
from .enterprise import clickup_app, ga4_app, salesforce_app, servicenow_app
from .godot import godot_app
from .footage import footage_app
from .google import gdocs_app, gforms_app, gslides_app, gtasks_app
from .hass import hass_app
from .http import http_app
from .health import health_app
from .jianying import jianying_app
from .light import light_app
from .lan import lan_app
from .kindle import kindle_app
from .maps import maps_app
from .meetings import meet_app, teams_meeting_app
from .media import dropbox_app, figma_app, shopify_app
from .microsoft import excel_app, sharepoint_app, todo_app
from .minecraft import minecraft_app
from .mqtt import mqtt_app
from .museum import museum_app
from .native import dingtalk_app
from .notes import airtable_app
from .phone import android_app, iphone_app, watch_app
from .octoprint import octoprint_app
from .pcb import pcb_app
from .personal import anki_app, line_app, qq_app, ticktick_app
from .planes import planes_app
from .reachy import reachy_app
from .radio import radio_app
from .postgres import postgres_app
from .printer import print_app
from .ros import ros_app
from .router import router_app
from .school import school_app
from .scanner import scan_app
from .screen import screen_app
from .social import bluesky_app, linkedin_app, mastodon_app, reddit_app
from .sonos import sonos_app
from .tasks import todoist_app, trello_app
from .tesla import tesla_app
from .voice import elevenlabs_app, minimax_app
from .warnings import warnings_app
from .wecom import wecom_app
from .wordpress import wordpress_app
from .zapier import zapier_app

APPS = {
    "gdocs": gdocs_app,
    "gslides": gslides_app,
    "gforms": gforms_app,
    "gtasks": gtasks_app,
    "caldav": caldav_app,
    "meet": meet_app,
    "teams-meeting": teams_meeting_app,
    "maps": maps_app,
    "amap": amap_app,
    "baidumap": baidumap_app,
    "didi": didi_app,
    "android": android_app,
    "iphone": iphone_app,
    "watch": watch_app,
    "screen": screen_app,
    "blender": blender_app,
    "camera": camera_app,
    "footage": footage_app,
    "print": print_app,
    "scan": scan_app,
    "hass": hass_app,
    "light": light_app,
    "sonos": sonos_app,
    "router": router_app,
    "minecraft": minecraft_app,
    "mqtt": mqtt_app,
    "cast": cast_app,
    "lan": lan_app,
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
    "godot": godot_app,
    "jianying": jianying_app,
    "shopify": shopify_app,
    "wordpress": wordpress_app,
    "elevenlabs": elevenlabs_app,
    "minimax": minimax_app,
    "dingtalk": dingtalk_app,
    "wecom": wecom_app,
    "hostaway": hostaway_app,
    "guesty": guesty_app,
    "xero": xero_app,
    "bank": bank_app,
    "up": up_app,
    "bluesky": bluesky_app,
    "mastodon": mastodon_app,
    "reddit": reddit_app,
    "linkedin": linkedin_app,
    "cloudflare": cloudflare_app,
    "gitlab": gitlab_app,
    "postgres": postgres_app,
    "clickup": clickup_app,
    "servicenow": servicenow_app,
    "salesforce": salesforce_app,
    "ga4": ga4_app,
    "planes": planes_app,
    "warnings": warnings_app,
    "radio": radio_app,
    "books": books_app,
    "almanac": almanac_app,
    "health": health_app,
    "line": line_app,
    "qq": qq_app,
    "reachy": reachy_app,
    "ros": ros_app,
    "anki": anki_app,
    "kindle": kindle_app,
    "octoprint": octoprint_app,
    "pcb": pcb_app,
    "tesla": tesla_app,
    "museum": museum_app,
    "arduino": arduino_app,
    "esp32": esp32_app,
    "ticktick": ticktick_app,
    "school": school_app,
    "grokbot": grokbot_app,
    "muse": muse_app,
    "cue": cue_app,
    "dots": dots_app,
    "zapier": zapier_app,
    "http": http_app,
}


def register(app):
    from ..agent_index import EXPERIMENTS_PANEL
    from ..command_tips import NEXT

    for name, experiment in APPS.items():
        app.add_typer(experiment, name=name, rich_help_panel=EXPERIMENTS_PANEL)
        NEXT.setdefault(f"co {name} *", f"co {name} --help")
