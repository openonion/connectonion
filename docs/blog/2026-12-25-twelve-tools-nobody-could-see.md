# Twelve tools nobody could see

`co` could read a GitLab merge request, run a Salesforce query and list a Cloudflare zone. The README's logo wall showed none of them, so a visitor had no way to know the commands existed.

The wall was complete on December 20, with 90 tiles. New connections kept arriving after that, and each one shipped its code, its tests and a section in the guide. Twelve were missing five days later: WeCom, LINE, QQ, Anki, TickTick, GitLab, ClickUp, ServiceNow, Salesforce, Google Analytics, Google Search Console and Cloudflare. Search Console arrived the next morning, and the other eleven on December 24.

We found them by comparing two lists: the output of `co commands`, and the command named in each tile's tooltip. That comparison also turned up one name we left out. `co tiktok` checks a video file and a caption on your own computer, then stops. Its other command only checks a browser tab you already have open. Neither can post to TikTok, so a logo there would promise something the command does not do. It can have a tile on the day it posts.

Each new tile follows the existing pattern: an 88x88 file in `assets/logos/`, the product's own mark, its name underneath. They sit beside related tools, so Salesforce is next to HubSpot and GitLab is next to GitHub. They carry no label saying they are experimental; the guide and the help that they open say so.

The wall now has 102 tiles. It will fall behind again unless adding the tile is part of adding the connection.

Then someone looked for LinkedIn, Reddit, Bluesky and Mastodon on that wall and could not find them. All four were there, in the seventh group of ten. A visitor scans the top for a name they know and stops. So the groups stayed, and the order changed: mail, chat and social come first, the pieces that are ours alone come last, and inside each group the names most people know lead.

### December 26

The feature request now asks whether the command connects a new app, service or device. If it does, the pull request checklist asks the contributor to add the tile and its README link with the command. A reviewer can open the link and check that the guide describes what the command actually does.
