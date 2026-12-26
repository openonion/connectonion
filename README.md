<div align="center">

<img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/connectonion-logo.png" width="96" height="96" alt="ConnectOnion logo">

# ConnectOnion

**The agent CLI harness. CLI is all you need.**

One command line, `co`, gives your AI agent the accounts and tools it works with:
Gmail and Outlook, a logged-in browser, your files, chat apps and other agents.
**co rem enables decentralized context flow:** connect the context in your
work, keep it on your machine, and carry it into the next task.

[![PyPI](https://img.shields.io/pypi/v/connectonion?style=flat-square)](https://pypi.org/project/connectonion/)
[![Python](https://img.shields.io/pypi/pyversions/connectonion?style=flat-square)](https://pypi.org/project/connectonion/)
[![Tests](https://img.shields.io/github/actions/workflow/status/openonion/connectonion/tests.yml?branch=main&event=push&style=flat-square&label=tests)](https://github.com/openonion/connectonion/actions/workflows/tests.yml?query=branch%3Amain)
[![License](https://img.shields.io/pypi/l/connectonion?style=flat-square)](LICENSE)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/connectonion?period=total&units=international_system&left_color=black&right_color=green&left_text=downloads)](https://pepy.tech/projects/connectonion)

[Website](https://www.connectonion.com) · [Docs](https://docs.connectonion.com) · [Get started](#install-and-start) · [co rem](#co-rem--decentralized-context-flow) · [Releases](https://github.com/openonion/connectonion/releases) · [Discord](https://discord.gg/4xfD9k8AUF)

For enterprise internal development and FDE deployments, ConnectOnion is a new architecture that replaces both MCP and Skills, and the CLI is the gold standard: [CLI vs MCP](https://docs.connectonion.com/guides/cli-vs-mcp).

</div>

<p align="center">
  <img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/co-harness.webp" alt="CLI as your harness. No MCP servers, adapters or glue: a CLI's --help is the prompt, its commands are the tools, and together they are an agent. Any model runs it from Claude Code, Codex or Cursor. All you need is to install the CLI. Only simple things scale." width="100%">
  <br><sub><a href="https://github.com/openonion/connectonion/raw/main/assets/co-harness.mp4">Watch it with sound</a> · illustrative UI</sub>
</p>

<!-- connections: every tile lives in assets/logos/ (88x88, white rounded card,
     official mark, name underneath), so the wall renders without the website.
     Add a connection by adding its tile there and one <a><img></a> line here. -->
<p><b>Mail, calendar &amp; notes</b><br>
<a href="docs/cli/gmail.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gmail.svg" width="80" height="80" alt="Gmail" title="Gmail · co gmail"></a>
<a href="docs/cli/outlook.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/outlook.svg" width="80" height="80" alt="Outlook" title="Outlook · co outlook"></a>
<a href="docs/cli/gcalendar.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gcal.svg" width="80" height="80" alt="Google Calendar" title="Google Calendar · co gcalendar"></a>
<a href="docs/cli/caldav.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/caldav.svg" width="80" height="80" alt="CalDAV" title="CalDAV calendars · co caldav"></a>
<a href="docs/cli/notion.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/notion.svg" width="80" height="80" alt="Notion" title="Notion · co notion"></a>
<a href="docs/cli/gcalendar.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/meet.svg" width="80" height="80" alt="Google Meet" title="Google Meet · co gcalendar meet"></a>
<a href="docs/cli/onenote.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/onenote.svg" width="80" height="80" alt="OneNote" title="OneNote · co onenote"></a>
<a href="docs/cli/obsidian.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/obsidian.svg" width="80" height="80" alt="Obsidian" title="Obsidian · co obsidian"></a>
<a href="docs/cli/outlook.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/teams.svg" width="80" height="80" alt="Teams meetings" title="Teams meetings · co outlook calendar"></a>
<a href="docs/cli/experimental-integrations.md#gtasks"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gtasks.svg" width="80" height="80" alt="Google Tasks" title="Google Tasks · co gtasks"></a>
<a href="docs/cli/experimental-integrations.md#todo"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/todo.svg" width="80" height="80" alt="Microsoft To Do" title="Microsoft To Do · co todo"></a>
<a href="docs/cli/experimental-integrations.md#anki"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/anki.svg" width="80" height="80" alt="Anki" title="Anki · co anki"></a>
<a href="docs/cli/school.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/canvas.svg" width="80" height="80" alt="Canvas" title="Canvas · co school"></a>
<a href="docs/cli/school.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/moodle.svg" width="80" height="80" alt="Moodle" title="Moodle · co school"></a>
<a href="docs/cli/kindle.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/kindle.svg" width="80" height="80" alt="Kindle" title="Kindle · co kindle"></a>
<a href="docs/cli/experimental-integrations.md#ticktick"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ticktick.svg" width="80" height="80" alt="TickTick" title="TickTick · co ticktick"></a>
<a href="docs/cli/health.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/health.svg" width="80" height="80" alt="Apple Health" title="Apple Health · co health"></a>
<a href="docs/cli/granola.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/granola.svg" width="80" height="80" alt="Granola" title="Granola · co granola"></a>
<a href="docs/cli/experimental-integrations.md#meet"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/meet-transcripts.svg" width="80" height="80" alt="Meet transcripts" title="Meet transcripts · co meet"></a>
<a href="docs/cli/experimental-integrations.md#teams-meeting"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/teams-transcripts.svg" width="80" height="80" alt="Teams transcripts" title="Teams transcripts · co teams-meeting"></a></p>

<p><b>Chat apps</b><br>
<a href="docs/cli/whatsapp.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/whatsapp.svg" width="80" height="80" alt="WhatsApp" title="WhatsApp · co whatsapp"></a>
<a href="docs/wechat-read.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/wechat.svg" width="80" height="80" alt="WeChat" title="WeChat · co wechat"></a>
<a href="docs/cli/imessage.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/imessage.svg" width="80" height="80" alt="iMessage" title="iMessage · co imessage"></a>
<a href="docs/cli/telegram.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/telegram.svg" width="80" height="80" alt="Telegram" title="Telegram · co telegram"></a>
<a href="docs/cli/slack.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/slack.svg" width="80" height="80" alt="Slack" title="Slack · co slack"></a>
<a href="docs/cli/discord.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/discord.svg" width="80" height="80" alt="Discord" title="Discord · co discord"></a>
<a href="docs/cli/teams.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/teams.svg" width="80" height="80" alt="Teams chats" title="Teams chats · co teams"></a>
<a href="docs/cli/experimental-integrations.md#line"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/line.svg" width="80" height="80" alt="LINE" title="LINE · co line"></a>
<a href="docs/cli/experimental-integrations.md#qq"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/qq.svg" width="80" height="80" alt="QQ" title="QQ · co qq"></a>
<a href="docs/cli/sms.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/sms.svg" width="80" height="80" alt="SMS" title="SMS · co sms"></a>
<a href="docs/cli/feishu.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/feishu.svg" width="80" height="80" alt="Feishu / Lark" title="Feishu / Lark · co feishu, co lark"></a>
<a href="docs/cli/experimental-integrations.md#dingtalk"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/dingtalk.svg" width="80" height="80" alt="DingTalk" title="DingTalk · co dingtalk"></a>
<a href="docs/cli/experimental-integrations.md#wecom"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/wecom.svg" width="80" height="80" alt="WeCom" title="WeCom · co wecom"></a></p>

<p><b>Social</b><br>
<a href="docs/cli/experimental-integrations.md#bluesky-mastodon-reddit-linkedin"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/linkedin.svg" width="80" height="80" alt="LinkedIn" title="LinkedIn · co linkedin"></a>
<a href="docs/cli/experimental-integrations.md#bluesky-mastodon-reddit-linkedin"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/reddit.svg" width="80" height="80" alt="Reddit" title="Reddit · co reddit"></a>
<a href="docs/cli/experimental-integrations.md#bluesky-mastodon-reddit-linkedin"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/bluesky.svg" width="80" height="80" alt="Bluesky" title="Bluesky · co bluesky"></a>
<a href="docs/cli/experimental-integrations.md#bluesky-mastodon-reddit-linkedin"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/mastodon.svg" width="80" height="80" alt="Mastodon" title="Mastodon · co mastodon"></a></p>

<p><b>Browser &amp; files</b><br>
<a href="docs/cli/browser.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/chrome.svg" width="80" height="80" alt="Your Chrome" title="Your Chrome · co browser"></a>
<a href="docs/cli/youtube.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/youtube.svg" width="80" height="80" alt="YouTube" title="YouTube · co youtube"></a>
<a href="docs/cli/gdrive.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gdrive.svg" width="80" height="80" alt="Google Drive" title="Google Drive · co gdrive"></a>
<a href="docs/cli/experimental-integrations.md#maps"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/maps.svg" width="80" height="80" alt="Google Maps" title="Google Maps · co maps"></a>
<a href="docs/cli/experimental-integrations.md#amap"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/amap.svg" width="80" height="80" alt="Amap 高德地图" title="Amap 高德地图 · co amap"></a>
<a href="docs/cli/experimental-integrations.md#baidumap"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/baidumap.svg" width="80" height="80" alt="Baidu Maps 百度地图" title="Baidu Maps 百度地图 · co baidumap"></a>
<a href="docs/cli/experimental-integrations.md#didi"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/didi.svg" width="80" height="80" alt="Didi 滴滴出行" title="Didi 滴滴出行 · co didi"></a>
<a href="docs/cli/experimental-integrations.md#excel"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/excel.svg" width="80" height="80" alt="Excel" title="Excel · co excel"></a>
<a href="docs/cli/experimental-integrations.md#gdocs"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gdocs.svg" width="80" height="80" alt="Google Docs" title="Google Docs · co gdocs"></a>
<a href="docs/cli/gsheet.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gsheets.svg" width="80" height="80" alt="Google Sheets" title="Google Sheets · co gsheet"></a>
<a href="docs/cli/experimental-integrations.md#gslides"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gslides.svg" width="80" height="80" alt="Google Slides" title="Google Slides · co gslides"></a>
<a href="docs/cli/experimental-integrations.md#figma"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/figma.svg" width="80" height="80" alt="Figma" title="Figma · co figma"></a>
<a href="docs/cli/experimental-integrations.md#blender"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/blender.svg" width="80" height="80" alt="Blender" title="Blender · co blender"></a>
<a href="docs/cli/godot.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/godot.svg" width="80" height="80" alt="Godot" title="Godot · co godot"></a>
<a href="docs/cli/experimental-integrations.md#dropbox"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/dropbox.svg" width="80" height="80" alt="Dropbox" title="Dropbox · co dropbox"></a>
<a href="docs/cli/onedrive.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/onedrive.svg" width="80" height="80" alt="OneDrive" title="OneDrive · co onedrive"></a>
<a href="docs/cli/experimental-integrations.md#sharepoint"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/sharepoint.svg" width="80" height="80" alt="SharePoint" title="SharePoint · co sharepoint"></a>
<a href="docs/cli/experimental-integrations.md#airtable"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/airtable.svg" width="80" height="80" alt="Airtable" title="Airtable · co airtable"></a>
<a href="docs/cli/experimental-integrations.md#elevenlabs"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/elevenlabs.svg" width="80" height="80" alt="ElevenLabs" title="ElevenLabs · co elevenlabs"></a>
<a href="docs/cli/experimental-integrations.md#gforms"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gforms.svg" width="80" height="80" alt="Google Forms" title="Google Forms · co gforms"></a>
<a href="docs/cli/experimental-integrations.md#minimax"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/minimax.svg" width="80" height="80" alt="MiniMax" title="MiniMax · co minimax"></a>
<a href="docs/cli/experimental-integrations.md#jianying"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/jianying.svg" width="80" height="80" alt="JianYing 剪映" title="JianYing 剪映 · co jianying"></a>
<a href="docs/cli/synology.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/syno.svg" width="80" height="80" alt="Synology NAS" title="Synology NAS · co syno"></a>
<a href="docs/cli/experimental-integrations.md#maps"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/kmb.svg" width="80" height="80" alt="Hong Kong buses" title="Hong Kong buses (KMB) · co maps departures"></a>
<a href="docs/cli/experimental-integrations.md#maps"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/tfnsw.svg" width="80" height="80" alt="NSW buses and trains" title="NSW buses and trains · co maps departures"></a>
<a href="docs/cli/minecraft.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/minecraft.svg" width="80" height="80" alt="Minecraft" title="Minecraft · co minecraft"></a>
<a href="docs/cli/radio.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/radio.svg" width="80" height="80" alt="Radio Browser" title="Radio Browser · co radio"></a>
<a href="docs/cli/museum.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/smithsonian.svg" width="80" height="80" alt="Smithsonian" title="Smithsonian · co museum"></a>
<a href="docs/cli/museum.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/met.svg" width="80" height="80" alt="The Met" title="The Met · co museum"></a>
<a href="docs/cli/experimental-integrations.md#planes"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/planes.svg" width="80" height="80" alt="Planes overhead" title="Planes overhead (adsb.lol) · co planes"></a>
<a href="docs/cli/warnings.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/warnings.svg" width="80" height="80" alt="NSW fire warnings" title="Fire warnings in New South Wales · co warnings"></a>
<a href="docs/cli/books.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/books.svg" width="80" height="80" alt="Free books" title="Project Gutenberg and Open Library · co books"></a>
<a href="docs/cli/books.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/internetarchive.svg" width="80" height="80" alt="Internet Archive" title="Internet Archive · co books"></a>
<a href="docs/cli/almanac.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/almanac.svg" width="80" height="80" alt="Sun, moon and tides" title="Sun, moon and tides (OpenTideConstants) · co almanac"></a>
<a href="docs/cli/search.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/search.svg" width="80" height="80" alt="Web search" title="Web search · co search"></a>
<a href="docs/cli/search.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/fetch.svg" width="80" height="80" alt="Web fetch" title="Web fetch · co fetch"></a>
<a href="docs/cli/experimental-integrations.md#screen"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/screen.svg" width="80" height="80" alt="Your screen" title="Your screen · co screen"></a>
<a href="docs/cli/camera.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/camera.svg" width="80" height="80" alt="Camera (gPhoto)" title="Camera over USB, through gPhoto · co camera"></a>
<a href="docs/cli/browser.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/remote.svg" width="80" height="80" alt="Remote browser" title="Remote browser · co remote-browser"></a></p>

<p><b>Issues &amp; feedback</b><br>
<a href="docs/cli/github.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/github.svg" width="80" height="80" alt="GitHub" title="GitHub · co github"></a>
<a href="docs/cli/jira.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/jira.svg" width="80" height="80" alt="Jira" title="Jira · co jira"></a>
<a href="docs/cli/experimental-integrations.md#trello"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/trello.svg" width="80" height="80" alt="Trello" title="Trello · co trello"></a>
<a href="docs/cli/asana.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/asana.svg" width="80" height="80" alt="Asana" title="Asana · co asana"></a>
<a href="docs/cli/experimental-integrations.md#gitlab"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gitlab.svg" width="80" height="80" alt="GitLab" title="GitLab · co gitlab"></a>
<a href="docs/cli/linear.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/linear.svg" width="80" height="80" alt="Linear" title="Linear · co linear"></a>
<a href="docs/cli/experimental-integrations.md#confluence"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/confluence.svg" width="80" height="80" alt="Confluence" title="Confluence · co confluence"></a>
<a href="docs/cli/experimental-integrations.md#zendesk"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/zendesk.svg" width="80" height="80" alt="Zendesk" title="Zendesk · co zendesk"></a>
<a href="docs/cli/experimental-integrations.md#clickup"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/clickup.svg" width="80" height="80" alt="ClickUp" title="ClickUp · co clickup"></a>
<a href="docs/cli/experimental-integrations.md#todoist"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/todoist.svg" width="80" height="80" alt="Todoist" title="Todoist · co todoist"></a>
<a href="docs/cli/experimental-integrations.md#servicenow"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/servicenow.svg" width="80" height="80" alt="ServiceNow" title="ServiceNow · co servicenow"></a>
<a href="docs/cli/canny.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/canny.svg" width="80" height="80" alt="Canny" title="Canny · co canny"></a></p>

<p><b>Business</b><br>
<a href="docs/cli/experimental-integrations.md#shopify"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/shopify.svg" width="80" height="80" alt="Shopify" title="Shopify · co shopify"></a>
<a href="docs/cli/wordpress.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/wordpress.svg" width="80" height="80" alt="WordPress" title="WordPress · co wordpress"></a>
<a href="docs/cli/experimental-integrations.md#stripe"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/stripe.svg" width="80" height="80" alt="Stripe" title="Stripe · co stripe"></a>
<a href="docs/cli/experimental-integrations.md#salesforce"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/salesforce.svg" width="80" height="80" alt="Salesforce" title="Salesforce · co salesforce"></a>
<a href="docs/cli/zapier.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/zapier.svg" width="80" height="80" alt="Zapier" title="Zapier · co zapier"></a>
<a href="docs/cli/experimental-integrations.md#ga4"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ga4.svg" width="80" height="80" alt="Google Analytics" title="Google Analytics · co ga4"></a>
<a href="docs/cli/experimental-integrations.md#hubspot"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/hubspot.svg" width="80" height="80" alt="HubSpot" title="HubSpot · co hubspot"></a>
<a href="docs/cli/gsc.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gsc.svg" width="80" height="80" alt="Google Search Console" title="Google Search Console · co gsc"></a>
<a href="docs/cli/experimental-integrations.md#xero"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/xero.svg" width="80" height="80" alt="Xero" title="Xero · co xero"></a>
<a href="docs/cli/bank.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/bank.svg" width="80" height="80" alt="Bank statements" title="Bank statements · co bank"></a>
<a href="docs/cli/bank.md#up"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/up.svg" width="80" height="80" alt="Up" title="Up · co up"></a>
<a href="docs/cli/experimental-integrations.md#guesty"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/guesty.svg" width="80" height="80" alt="Guesty" title="Guesty · co guesty"></a>
<a href="docs/cli/experimental-integrations.md#hostaway"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/hostaway.svg" width="80" height="80" alt="Hostaway" title="Hostaway · co hostaway"></a></p>

<p><b>Personal agents</b><br>
<a href="docs/cli/personal-agents.md#grokbot"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/grokbot.svg" width="80" height="80" alt="Grok Bot" title="Grok Bot · co grokbot"></a>
<a href="docs/cli/personal-agents.md#muse"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/muse.svg" width="80" height="80" alt="Muse" title="Muse · co muse"></a>
<a href="docs/cli/personal-agents.md#cue"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/cue.svg" width="80" height="80" alt="Cue" title="Cue · co cue"></a>
<a href="docs/cli/personal-agents.md#dots"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/dots.svg" width="80" height="80" alt="dots" title="dots · co dots"></a></p>

<p><b>Models</b><br>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/openai.svg" width="80" height="80" alt="OpenAI" title="OpenAI · gpt-…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/anthropic.svg" width="80" height="80" alt="Anthropic" title="Anthropic · claude-…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/gemini.svg" width="80" height="80" alt="Gemini" title="Gemini · gemini-…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/grok.svg" width="80" height="80" alt="Grok" title="Grok · grok/…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/mistral.svg" width="80" height="80" alt="Mistral" title="Mistral · mistral/…"></a>
<a href="docs/concepts/local-models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ollama.svg" width="80" height="80" alt="Ollama (local)" title="Ollama (local) · ollama/…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/groq.svg" width="80" height="80" alt="Groq" title="Groq · groq/…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/openrouter.svg" width="80" height="80" alt="OpenRouter" title="OpenRouter · openrouter/…"></a>
<a href="docs/concepts/models.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/managed.svg" width="80" height="80" alt="Managed keys" title="Managed keys · co/… ($5 credit)"></a></p>

<p><b>Coding agents</b><br>
<a href="docs/claude-code-plugin.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/claude.svg" width="80" height="80" alt="Claude Code" title="Claude Code · co claude"></a>
<a href="docs/cli/skills.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/cursor.svg" width="80" height="80" alt="Cursor" title="Cursor · co skills discover"></a>
<a href="docs/cli/skills.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/codex.svg" width="80" height="80" alt="Codex" title="Codex · co skills link"></a>
<a href="docs/cli/ai.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/antigravity.svg" width="80" height="80" alt="Antigravity" title="Antigravity · co ai --harness antigravity"></a>
<a href="docs/cli/skills.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/kiro.svg" width="80" height="80" alt="Kiro" title="Kiro · co skills discover"></a>
<a href="docs/cli/ai.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ai.svg" width="80" height="80" alt="co ai" title="co ai · co ai"></a>
<a href="docs/cli/skills.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/skills.svg" width="80" height="80" alt="Your skills" title="Your skills · co skills"></a>
<a href="docs/cli/sub.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/sub.svg" width="80" height="80" alt="Shared skills" title="Shared skills · co sub"></a>
<a href="docs/cli/README.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/eval.svg" width="80" height="80" alt="Evals" title="Evals · co eval"></a>
<a href="docs/cli/audit.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/audit.svg" width="80" height="80" alt="CLI audit" title="CLI audit · co audit"></a></p>

<p><b>Agents &amp; servers</b><br>
<a href="docs/cli/experimental-integrations.md#iphone"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/iphone.svg" width="80" height="80" alt="iPhone" title="iPhone · co iphone"></a>
<a href="docs/cli/experimental-integrations.md#android"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/android.svg" width="80" height="80" alt="Android" title="Android · co android"></a>
<a href="docs/cli/experimental-integrations.md#watch"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/watch.svg" width="80" height="80" alt="Apple Watch" title="Apple Watch · co watch"></a>
<a href="docs/cli/experimental-integrations.md#cloudflare"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/cloudflare.svg" width="80" height="80" alt="Cloudflare" title="Cloudflare · co cloudflare"></a>
<a href="docs/cli/light.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/light.svg" width="80" height="80" alt="Agent lamp" title="Agent lamp · co light"></a>
<a href="docs/cli/sonos.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/sonos.svg" width="80" height="80" alt="Sonos" title="Sonos · co sonos"></a>
<a href="docs/cli/cast.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/cast.svg" width="80" height="80" alt="Google TV" title="Google TV · co cast"></a>
<a href="docs/cli/postgres.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/postgres.svg" width="80" height="80" alt="Postgres" title="Postgres · co postgres"></a>
<a href="docs/cli/experimental-integrations.md#hass"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/hass.svg" width="80" height="80" alt="Home Assistant" title="Home Assistant · co hass"></a>
<a href="docs/cli/experimental-integrations.md#tesla"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/tesla.svg" width="80" height="80" alt="Tesla" title="Tesla · co tesla"></a>
<a href="docs/cli/router.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/unifi.svg" width="80" height="80" alt="UniFi router" title="UniFi router · co router"></a>
<a href="docs/cli/router.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/asus.svg" width="80" height="80" alt="ASUS router" title="ASUS router · co router"></a>
<a href="docs/cli/mqtt.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/mqtt.svg" width="80" height="80" alt="MQTT" title="MQTT devices · co mqtt"></a>
<a href="docs/cli/experimental-integrations.md#ros"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ros.svg" width="80" height="80" alt="ROS 2 robots" title="ROS 2 robots · co ros"></a>
<a href="docs/cli/reachy.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/reachy.svg" width="80" height="80" alt="Reachy Mini" title="Reachy Mini · co reachy"></a>
<a href="docs/cli/server.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/ssh.svg" width="80" height="80" alt="SSH" title="SSH · co server ssh"></a>
<a href="docs/cli/arduino.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/arduino.svg" width="80" height="80" alt="Arduino" title="Arduino · co arduino"></a>
<a href="docs/cli/arduino.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/esp32.svg" width="80" height="80" alt="ESP32" title="ESP32 · co esp32"></a>
<a href="docs/cli/experimental-integrations.md#octoprint"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/octoprint.svg" width="80" height="80" alt="OctoPrint" title="OctoPrint · co octoprint"></a>
<a href="docs/cli/pcb.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/pcb.svg" width="80" height="80" alt="KiCad" title="KiCad · check a circuit board and get it ready to order"></a>
<a href="docs/cli/mujoco.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/mujoco.svg" width="80" height="80" alt="MuJoCo" title="MuJoCo · co mujoco"></a>
<a href="docs/cli/server.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/server.svg" width="80" height="80" alt="Your servers" title="Your servers · co deploy --to"></a>
<a href="docs/cli/proxy.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/proxy.svg" width="80" height="80" alt="Your internet" title="Your internet · co proxy"></a>
<a href="docs/cli/call.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/call.svg" width="80" height="80" alt="Remote agents" title="Remote agents · co call"></a>
<a href="docs/cli/schedule.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/schedule.svg" width="80" height="80" alt="Schedules" title="Schedules · co schedule"></a>
<a href="docs/features/trust.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/trust.svg" width="80" height="80" alt="Trust" title="Trust · co trust"></a></p>

<p><b>Identity &amp; memory</b><br>
<a href="docs/cli/rem.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/memory.svg" width="80" height="80" alt="co rem" title="co rem · co rem"></a>
<a href="docs/cli/init.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/address.svg" width="80" height="80" alt="0x address" title="0x address · co init"></a>
<a href="docs/cli/email.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/mailbox.svg" width="80" height="80" alt="Agent mailbox" title="Agent mailbox · co email"></a>
<a href="docs/cli/env.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/secrets.svg" width="80" height="80" alt="Secrets" title="Secrets · co env"></a>
<a href="docs/cli/README.md"><img src="https://raw.githubusercontent.com/openonion/connectonion/main/assets/logos/credits.svg" width="80" height="80" alt="Credits" title="Credits · co transfer"></a></p>

<p><b>Protocols</b><br>
<a href="docs/cli/http.md"><code>co http</code></a> calls any API, with a saved key that never shows.</p>

<p><a href="docs/cli/README.md">Every command</a> · <code>co commands</code> lists them all.</p>
<!-- /connections -->

<a id="co-rem--your-agents-memory"></a>

## co rem — decentralized context flow

**Your context, connected and ready for the next task.** co rem connects
context from your mail and coding sessions in local, linked Markdown pages.
People, projects, skills and decisions stay connected to their sources, so
you and your agents can follow the evidence and reuse that context.

The context lives on your machine, where your tools and agents can read it.
Memory keeps it available over time; the goal is to keep context flowing
through your work.

[**Explore co rem →**](https://docs.connectonion.com/rem) ·
[Try the sample reader](https://docs.connectonion.com/rem/demo) ·
[Setup and source controls](docs/cli/rem.md)

<a href="https://docs.connectonion.com/rem/demo">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/assets/rem-readme/reader-phone.png">
    <img src="docs/assets/rem-readme/reader-desktop.png" alt="co rem morning brief: one verified change overnight, one thing due soon, and the three most important open threads" width="960">
  </picture>
</a>

*The reader's morning brief with invented example data. The linked sample is a frozen
notebook you can explore without connecting an account.*

<details>
<summary>More of the reader: English and 中文, desktop and phone, light and dark</summary>

| | |
|---|---|
| <img src="docs/assets/rem-readme/tour-en-person-dark-desktop.png" alt="A person's page in dark mode: what is owed in each direction and the facts with their sources" width="480"> | <img src="docs/assets/rem-readme/tour-zh-home-desktop.png" alt="The morning brief with the Chinese interface and cached Chinese page text" width="480"> |
| <img src="docs/assets/rem-readme/tour-en-people-desktop.png" alt="The People table: one line per person with what is open, company and last contact" width="480"> | <img src="docs/assets/rem-readme/tour-en-open-phone-dark.png" alt="Open threads on a phone in dark mode, each with Copy prompt and Mark done" width="240"> <img src="docs/assets/rem-readme/tour-zh-person-phone.png" alt="A person's page on a phone in Chinese" width="240"> |

Captured with `python scripts/capture_rem_reader.py --readme docs/assets/rem-readme`.
</details>

- **Connect scattered context.** Bring mail and coding sessions into linked
  pages about the people, projects and skills involved.
- **Follow the evidence.** Trace facts, decisions and changes back to their
  sources, then carry that understanding into the next task.
- **Keep context in your hands.** Local Markdown pages can be read by you and
  your agents. An approved schedule keeps them current.

### Try co rem · 1.9.8

Start with [the setup guide](https://docs.connectonion.com/rem#start)
for account setup, source choices and model costs. Daily scheduling currently
requires **macOS**. Then run:

```bash
pip install --upgrade 'connectonion==1.9.8'
# build your map and first pages; approve nightly upkeep when prompted
co rem init
# read the local notebook
co rem open
```

Pages stay in `~/.co/rem`. Selected source content is sent to the configured
model during investigation; see [source controls and costs](docs/cli/rem.md).
For access from another device, `co rem open --live` opens your online
`co ai` Host at `https://chat.openonion.ai/<address>/rem`, for the Host owner only.

## Install and start

One line installs `co` and sets it up: your agent identity, an OpenOnion key
with starter credit, and the skills and command index that tell Codex and
Claude Code about `co`.

```bash
curl -fsSL https://raw.githubusercontent.com/openonion/connectonion/main/install.sh | sh
```

It uses [uv](https://docs.astral.sh/uv/) (installing it if needed) to keep `co`
out of your system Python, so you need no Python of your own. Then connect what
you use:

```bash
co auth google      # Gmail and Google Calendar
co auth microsoft   # Outlook
co commands         # everything else; add --help to any
```

<details>
<summary>With pip instead</summary>

```bash
# Python 3.11+
pip install connectonion
co init
```

</details>

The [Quick start guide](docs/quickstart.md) covers Google, the browser, chat
apps and project settings.

## Your tools, one command line

Use Gmail, Outlook, your browser, files and chat apps from the same `co`
command. Your agent discovers each tool through `--help` when it needs it.

<details>
<summary><strong>How the CLI works</strong></summary>

## CLI is all you need

An agent's work lives in many places: your inbox, your calendar, a chat
thread, a web page behind a login, a file on the NAS, an issue tracker, its own
notes, another agent. **ConnectOnion strings all of that context together with
one command line, `co`.** The agent reads a thread with one command, looks
something up with the next, and writes the answer with a third. Every step is
a line in its shell, and the output of one is the input of the next.

### Why a command line, and not MCP or a plugin per tool

- **Every agent already has one.** Claude Code, Codex, Cursor and any agent you
  write can run a shell command. There is no server to start, no client to
  configure and nothing to install into the agent.
- **It costs no context until it is used.** Tool schemas sit in an agent's
  prompt whether it needs them or not. A command line is discovered on demand:
  bare `co` lists the groups, `co gmail --help` explains one, and only the page
  the agent opens enters its context.
- **The help page is the prompt.** Each `--help` says what the command does,
  what it changes (Read-only, Sends, Changes, Deletes…) and gives a real
  example, so there is no separate skill file or schema to keep in step. CI
  fails any page that loses one of those parts ([`co audit`](docs/cli/audit.md)).
- **Every answer names the next step.** A list ends with how to open the first
  item, a missing login ends with `Next: co auth microsoft`, a typo ends with
  the command you meant. The agent recovers without asking you.
- **It composes.** Commands pipe into each other and into scripts, and the
  transcript is the same commands you would type, so you can read exactly what
  the agent did, and run it yourself.

```console
# every command group
$ co
# what it does, what it changes, an example
$ co linear --help
$ co linear issues -n 3
3 open issues
CON-3  Todo  No priority  -  2026-10-01  Import your data
CON-1  Todo  No priority  -  2026-10-01  Get familiar with Linear
CON-4  Todo  No priority  -  2026-10-01  Set up your teams
Next: co linear issue CON-3
```

### MCP becomes a command too

MCP servers are useful; the protocol is not the problem, the interface is.
**`co mcp`** (coming next, [#2048](https://github.com/openonion/connectonion/issues/2048))
puts any MCP server behind the same command line: `co mcp tools <server>`
lists its tools, `co mcp help <server> <tool>` renders a tool as a help page,
and `co mcp call` runs it. The agent finds MCP tools the way it finds
everything else, through `--help`, and none of them sit in its prompt.

Credentials stay on your machine, in `~/.co/keys.env` or encrypted with
`co env set … --secret`. Writes that matter preview until `--yes`, and in
`co ai` a risky tool call waits for your approval.


</details>

## See the CLI in action

[Watch the 43-second film](https://www.connectonion.com/#film) — real runs from co 1.8.10.

<details>
<summary><strong>See search, Linear, Slack, Canny and audit examples</strong></summary>

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://www.connectonion.com/aha-search-mobile-poster.png">
  <source media="(prefers-reduced-motion: reduce)" srcset="https://www.connectonion.com/aha-search-poster.png">
  <source media="(max-width: 600px)" srcset="https://www.connectonion.com/aha-search-mobile.gif">
  <img alt="co search ConnectOnion printing an answer with its GitHub and website sources" src="https://www.connectonion.com/aha-search.gif">
</picture>

`co search ConnectOnion` answers from the web and cites its sources. The default
engine uses your own search key, then ConnectOnion credits;
`--engine ddg` is free.

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://www.connectonion.com/demos/linear-mobile-poster.png?v=2">
  <source media="(prefers-reduced-motion: reduce)" srcset="https://www.connectonion.com/demos/linear-poster.png?v=2">
  <source media="(max-width: 600px)" srcset="https://www.connectonion.com/demos/linear-mobile.gif?v=2">
  <img alt="co linear issues listing three open issues, then co linear create previewing a new issue" src="https://www.connectonion.com/demos/linear.gif?v=2">
</picture>

List your Linear issues, then create one. The create shows a preview and changes nothing until `--yes`.

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://www.connectonion.com/demos/slack-mobile-poster.png?v=2">
  <source media="(prefers-reduced-motion: reduce)" srcset="https://www.connectonion.com/demos/slack-poster.png?v=2">
  <source media="(max-width: 600px)" srcset="https://www.connectonion.com/demos/slack-mobile.gif?v=2">
  <img alt="co slack search finding a message, then co slack thread reading its replies" src="https://www.connectonion.com/demos/slack.gif?v=2">
</picture>

Search Slack, then read the whole thread. Each message carries the id that `co slack send --reply-to` takes.

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://www.connectonion.com/demos/canny-mobile-poster.png?v=2">
  <source media="(prefers-reduced-motion: reduce)" srcset="https://www.connectonion.com/demos/canny-poster.png?v=2">
  <source media="(max-width: 600px)" srcset="https://www.connectonion.com/demos/canny-mobile.gif?v=2">
  <img alt="co canny posts ranked by votes, then co canny status previewing a move to planned" src="https://www.connectonion.com/demos/canny.gif?v=2">
</picture>

Your most-voted Canny requests, and a status change you preview before voters hear about it.

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://www.connectonion.com/demos/audit-mobile-poster.png?v=2">
  <source media="(prefers-reduced-motion: reduce)" srcset="https://www.connectonion.com/demos/audit-poster.png?v=2">
  <source media="(max-width: 600px)" srcset="https://www.connectonion.com/demos/audit-mobile.gif?v=2">
  <img alt="co audit co linear scoring 13 help pages and reporting fit for an agent harness" src="https://www.connectonion.com/demos/audit.gif?v=2">
</picture>

`co audit` scores a CLI's help pages the way an agent reads them. CI runs it on every `co` page, and it works on any other CLI too.

</details>

## Use it from Claude Code, Codex or Cursor

Nothing to install into them: ask your coding agent to "use `co` to check my
Outlook inbox" and it reads `co commands` and `co outlook --help` before it
acts. `co skills link` also links ConnectOnion's skills into Claude Code and
Codex ([`co skills`](docs/cli/skills.md)).

Step-by-step guides:

- **By agent:** [Claude Code](https://docs.connectonion.com/guides/connect-claude-code-to-apps) ·
  [Codex](https://docs.connectonion.com/guides/connect-codex-to-apps) ·
  [OpenCode](https://docs.connectonion.com/guides/connect-opencode-to-apps) ·
  [Hermes Agent](https://docs.connectonion.com/guides/connect-hermes-agent-to-apps)
- **By app:** [Gmail](https://docs.connectonion.com/guides/claude-code-gmail) ·
  [Outlook](https://docs.connectonion.com/guides/claude-code-outlook) ·
  [Google Calendar](https://docs.connectonion.com/guides/claude-code-google-calendar) ·
  [Google Drive](https://docs.connectonion.com/guides/claude-code-google-drive) ·
  [YouTube](https://docs.connectonion.com/guides/claude-code-youtube) ·
  [Notion](https://docs.connectonion.com/guides/claude-code-notion) ·
  [Slack](https://docs.connectonion.com/guides/claude-code-slack) ·
  [WhatsApp](https://docs.connectonion.com/guides/ai-agent-whatsapp) ·
  [Telegram](https://docs.connectonion.com/guides/claude-code-telegram) ·
  [Discord](https://docs.connectonion.com/guides/claude-code-discord) ·
  [Feishu and Lark](https://docs.connectonion.com/guides/claude-code-feishu) ·
  [WeChat](https://docs.connectonion.com/guides/claude-code-wechat) ·
  [Synology NAS](https://docs.connectonion.com/guides/claude-code-synology) ·
  [Obsidian](https://docs.connectonion.com/guides/claude-code-obsidian) ·
  [Linear](https://docs.connectonion.com/guides/claude-code-linear) ·
  [Google Sheets](https://docs.connectonion.com/guides/claude-code-google-sheets) ·
  [Microsoft Teams](https://docs.connectonion.com/guides/claude-code-microsoft-teams) ·
  [all guides](https://docs.connectonion.com/guides) ([中文](https://docs.connectonion.com/zh/guides))
- **By task:** [daily email summary](https://docs.connectonion.com/guides/daily-email-summary-claude-code) ·
  [meeting notes to Linear issues](https://docs.connectonion.com/guides/meeting-notes-to-linear-issues)
- **Already using MCP?** [CLI vs MCP](https://docs.connectonion.com/guides/cli-vs-mcp), and
  [call your Codex MCP servers from the terminal](https://docs.connectonion.com/guides/codex-mcp-from-terminal)

If `co` works in your terminal but fails in Codex with a network error, its
sandbox is blocking it; the Codex guide has the one-line rule that fixes it.

ConnectOnion is also a Python framework for building your own agents on the
same harness; see the [documentation](https://docs.connectonion.com).

### Hand a session to someone · 1.9.2

Say "hand this to Bob" in Codex or Claude Code. You see exactly what would
leave your machine, with private sentences already taken out by your own agent;
Bob pastes one line into his agent, which picks up where yours stopped and sends
the result back as a patch. Neither side gets more than the handoff. See
[openonion/handoff](https://github.com/openonion/handoff) and
[the guide](docs/cli/handoff.md).

### REM does the work · 1.9.3

Overnight, co rem reads your new mail, drafts the replies you owe and runs the
tasks you approved. In the morning every unfinished item in the reader has
"Hand to Codex", "Hand to Claude" and "Talk it over": your own agent does the
work while you watch the row, Stop and Undo stay one click away, and the result
opens in place. Replies to people you trust can go on their own through a
10-minute hold. See [the 1.9.3 notes](docs/releases/1.9.3.md).

## Use with Meta Muse / Muse Code and Manus Cue

These skills require the ConnectOnion CLI (`pip install connectonion`).

**Meta Muse / Muse Code**

Paste a folder link below into Muse chat and ask it to install the skill. Or run the first two commands and the copy command for each skill you want.

```bash
git clone https://github.com/openonion/connectonion.git
mkdir -p ~/.muse/skills
cp -R connectonion/skills/connectonion-cli ~/.muse/skills/
cp -R connectonion/skills/rem-memory ~/.muse/skills/
cp -R connectonion/skills/session-handoff ~/.muse/skills/
cp -R connectonion/skills/wechat-reader ~/.muse/skills/
```

**Manus Cue**

Go to **Settings → Skills → Add → Import from GitHub** and paste one folder URL at a time. Choose the folder containing `SKILL.md` to avoid “SKILL.md not found in zip file”.

- `connectonion-cli` · <https://github.com/openonion/connectonion/tree/main/skills/connectonion-cli>
- `rem-memory` · <https://github.com/openonion/connectonion/tree/main/skills/rem-memory>
- `session-handoff` · <https://github.com/openonion/connectonion/tree/main/skills/session-handoff>
- `wechat-reader` · <https://github.com/openonion/connectonion/tree/main/skills/wechat-reader>

## Project

**Stable 1.9.8** is what `pip install connectonion` installs; previews
remain opt-in ([release channels](docs/releases.md),
[release notes](https://github.com/openonion/connectonion/releases)).
Questions go to [Discussions](https://github.com/openonion/connectonion/discussions)
or the Discord linked above, bugs to [Issues](https://github.com/openonion/connectonion/issues).
[Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) ·
[Security](SECURITY.md) (report vulnerabilities privately) ·
[Apache-2.0](LICENSE).
