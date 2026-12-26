# Experimental integrations (#2153)

Small connectors, implemented against each provider's documented API or official CLI. They are new, and every command's `--help` starts with "Experimental:". If one does not work for you, write to aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command you ran and what it printed; that is how they get fixed and promoted to full commands.

Services that already have full commands are not here: `co gsheet`, `co onedrive`, `co notion`, `co asana`, `co jira`.

Read commands print the provider's JSON to stdout, including its pagination fields. `Next:` and feedback channels go to stderr, so redirecting stdout still produces valid JSON. A listing reads one page unless noted below: pass its returned cursor to the corresponding next-page option. IDs stay complete. Text and JSON writes accept `--input-file file` or `--input-file -` for stdin.

Writes **preview locally by default**, without authenticating or making a request. Repeat with `--yes` to apply once. There are no automatic mutation retries. If a write times out, inspect the service before repeating it.

Google and Microsoft reuse the selected local OAuth account, including refresh. Other API connectors use token settings from `co env` (global `~/.co/keys.env` by default, or `co --env-file file …`). Store secrets using `co env set NAME value --secret`. `dws` manages its own login and account/profile selection.

## Google setup

Run `co auth google` (the same sign-in as `co gdrive`). The Docs, Slides and Forms APIs must be enabled in the broker's Google Cloud project. Users of ConnectOnion's hosted OAuth broker cannot enable its APIs themselves; maintainers must enable them before live rollout. Drive access is accepted by the native document APIs; an old read-only grant cannot write. Listing uses the Drive API and filters by document type. Use `--page-token` with `nextPageToken`. Accepts document IDs and edit URLs; published Forms `/d/e/` URLs are not API form IDs.

### gdocs

`co gdocs list`, `read ID`, `create TITLE`, `append ID --input-file body.txt`. Read includes all document tabs; append writes plain text to the first tab. It does not replace or style the entire document.

[Docs get/create/batchUpdate](https://developers.google.com/workspace/docs/api/reference/rest/v1/documents).


### gslides

`co gslides list`, `read ID`, `create TITLE`, `replace ID '{{NAME}}' Alice`. Create makes an empty presentation; replace edits matching text in an existing presentation, case-sensitively. It does not generate slide layouts.

[Slides API](https://developers.google.com/workspace/slides/api/reference/rest/v1/presentations).

### gforms

`co gforms list`, `read ID`, `responses ID`, `create TITLE`, `update ID --input-file questions.json`. Forms are created unpublished; update accepts the official batchUpdate body. For example:

```json
{"requests":[{"createItem":{"item":{"title":"How was your experience?","questionItem":{"question":{"textQuestion":{}}}},"location":{"index":0}}}]}
```

[Forms API](https://developers.google.com/workspace/forms/api/reference/rest/v1/forms). Publishing and respondent access need explicit provider settings outside this experiment.

### gtasks

`co gtasks lists`, `tasks [LIST_ID]` (default list `@default`; `--completed` includes done ones), `create TITLE [--list ID] [--due YYYY-MM-DD]`, `complete TASK_ID [--list ID]`. Needs the `tasks` permission, which the normal Google sign-in leaves out: add it once with `co auth google --tasks` (see [Google permissions](../integrations/google.md#add-one-permission-later)). When the saved sign-in lists its permissions and `tasks` is not among them, the command says so before sending anything.

[Google Tasks API](https://developers.google.com/workspace/tasks/reference/rest).

### meet

Meeting transcripts from Google Meet. `co meet records [--filter ...]` lists recent conference records, `transcripts RECORD` lists a record's transcripts (each also saved as a Google Doc), and `text conferenceRecords/<id>/transcripts/<id>` prints the transcript as `time  speaker: words` lines (`--json` keeps the provider's entries). Needs `meetings.space.readonly`, which the normal Google sign-in leaves out: add it once with `co auth google --meet` (see [Google permissions](../integrations/google.md#add-one-permission-later)). Without it the command says so before sending anything. Someone must also have turned transcription on in the meeting.

[Meet REST API](https://developers.google.com/workspace/meet/api/guides/overview).

## Microsoft setup

Run `co auth microsoft` with full consent, rather than `--core`. SharePoint needs site access and To Do needs `Tasks.ReadWrite`. Tenant policy may require an administrator's approval. Excel's range API needs **Files.ReadWrite even for reads**, and `co auth microsoft` grants files read-only (`Files.Read.All`): add it once with `co auth microsoft --excel` (see [Microsoft permissions](../integrations/microsoft.md#excel-added-on-its-own)). Without it `co excel` says so before sending anything.


### sharepoint

`co sharepoint sites 'Project'`, `drives SITE_ID`, `files DRIVE_ID [--folder ID]`. Document-library paging uses `--skip-token` from `@odata.nextLink`. Site and drive discovery print Graph's paging information; this first experiment does not follow every discovery page automatically.

[Site API](https://learn.microsoft.com/en-us/graph/api/resources/site?view=graph-rest-1.0).

### excel

`co excel sheets FILE_ID`, `read FILE_ID Sheet1 'A1:D20'`, `update FILE_ID Sheet1 'A1:B2' --input-file rows.json`. Optional `--drive DRIVE_ID` selects a business drive or SharePoint library. Requires a supported `.xlsx` workbook in OneDrive for Business or SharePoint; personal OneDrive workbooks are unsupported. Excel interprets its `values` according to the workbook API; Sheets' `RAW` mode does not apply here.

[Excel overview](https://learn.microsoft.com/en-us/graph/api/resources/excel?view=graph-rest-1.0), [range permissions](https://learn.microsoft.com/en-us/graph/api/worksheet-range?view=graph-rest-1.0).

### todo

`co todo lists`, `tasks LIST_ID`, `create LIST_ID TITLE`, `complete LIST_ID TASK_ID`. Task paging supports `--skip` and `--limit`; lists return Graph's pagination metadata.

[Microsoft To Do API](https://learn.microsoft.com/en-us/graph/api/resources/todo-overview?view=graph-rest-1.0).

### teams-meeting

Meeting transcripts from Microsoft Teams (work or school accounts). `co teams-meeting recent [--days 14]` lists the Teams meetings on your calendar in that window that have a transcript (meetings you organized and ones you were invited to), `find JOIN_URL` turns an invite's join link into a meeting ID, `transcripts MEETING_ID` lists that meeting's transcripts, and `text MEETING_ID TRANSCRIPT_ID` prints `time  speaker: words` lines (`--vtt` prints Teams' WebVTT unchanged). `find` needs `OnlineMeetings.Read`, which `co auth microsoft` grants. `recent`, `transcripts` and `text` need `OnlineMeetingTranscript.Read.All`, which the normal sign-in leaves out because it needs an administrator's consent: add it once with `co auth microsoft --transcripts` (see [Microsoft permissions](../integrations/microsoft.md#teams-meeting-transcripts-added-on-their-own)). Without it the commands say so before sending anything. Someone must have turned transcription on in the meeting, and the meeting must not have expired.

[Graph call transcripts](https://learn.microsoft.com/en-us/graph/api/resources/calltranscript?view=graph-rest-1.0).

## Token-based integrations


### airtable

Set `AIRTABLE_TOKEN` with access to the chosen base and the required record/schema scopes. `bases`, `tables BASE_ID`, `records BASE_ID TABLE_ID`, `create BASE_ID TABLE_ID --input-file records.json`, `update BASE_ID TABLE_ID --input-file records.json`. Paging uses `--offset`; records accept `--formula`. Write bodies are provider JSON, e.g. `{"records":[{"fields":{"Name":"Alice"}}]}`. Updates require record IDs. Airtable permits up to 10 records per write.

[Airtable Web API](https://airtable.com/developers/web/api/introduction).

### todoist

Set `TODOIST_TOKEN`. `projects`, `tasks [--project ID]`, `create TITLE [--project ID]`, `complete TASK_ID`. Uses current `/api/v1`, with `--cursor` from `next_cursor`.

[Todoist API](https://developer.todoist.com/api/v1/).

### trello

Set `TRELLO_API_KEY` and `TRELLO_TOKEN`. `boards`, `lists BOARD_ID`, `cards LIST_ID`, `create LIST_ID TITLE`, `move CARD_ID LIST_ID`. Lists/cards read the provider's collection response; this experiment does not support historical card paging or attachments.

[Trello REST API](https://developer.atlassian.com/cloud/trello/rest/api-group-cards/).


### hubspot

Set `HUBSPOT_TOKEN` from an app with contacts/deals access. `contacts`, `contact ID`, `deals`, `create --input-file contact.json`. Paging uses `--after` from `paging.next.after`. Create takes the provider body, e.g. `{"properties":{"email":"alice@example.com","firstname":"Alice"}}`.

[HubSpot CRM contacts](https://developers.hubspot.com/docs/api-reference/crm-contacts-v3/guide).

### stripe

Set `STRIPE_API_KEY`, preferably a restricted read key. `customers`, `invoices`, `subscriptions`, with `--limit` and `--after LAST_OBJECT_ID` when `has_more` is true. Read-only: this experiment cannot charge, refund or change subscriptions. The account's API version applies.

[Stripe API](https://docs.stripe.com/api).


### confluence

Uses the same `JIRA_URL`, `JIRA_EMAIL` and `JIRA_API_TOKEN` as `co jira`, so one Atlassian API token serves both. Scoped tokens that need the `api.atlassian.com` gateway are not supported. `spaces`, `pages SPACE_ID`, `read PAGE_ID`, `create SPACE_ID TITLE --input-file body.html`. Paging uses `--cursor` from `_links.next`. Create publishes a page in Confluence storage-format HTML. This experiment does not edit existing pages.

[Confluence v2 API](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/).

### zendesk

Set `ZENDESK_URL=https://example.zendesk.com`, `ZENDESK_EMAIL` and `ZENDESK_TOKEN`; enable API token access. `tickets`, `read TICKET_ID`, `comments TICKET_ID`, `reply TICKET_ID --input-file reply.txt`. Cursor paging uses `--after` from `meta.after_cursor`. Reply defaults to an **internal note**. `--public --yes` posts a customer-visible reply.

[Zendesk ticket API](https://developer.zendesk.com/api-reference/ticketing/tickets/tickets/).

### dropbox

Create an app at dropbox.com/developers/apps with the `files.metadata.read` permission, and save its `DROPBOX_APP_KEY` and `DROPBOX_APP_SECRET`. `co dropbox connect` prints the approval link, and `co dropbox connect CODE` saves the sign-in encrypted; from then on it renews itself. A `DROPBOX_TOKEN` generated on the app's page still works without that step, but Dropbox ends it after a few hours. `list [--path /Reports]`, `info /Reports/file.pdf`. Use `--cursor` while `has_more` is true.

[Dropbox HTTP API](https://www.dropbox.com/developers/documentation/http/documentation).

### figma

Set `FIGMA_TOKEN` with file-content/comments/library read scopes as needed. `read FILE_KEY [--depth 2]`, `comments FILE_KEY`, `components FILE_KEY`. The key is from the Figma file URL. This experiment reads designs; it does not edit the canvas.

[Figma REST API](https://developers.figma.com/docs/rest-api/).

### jianying

Hand a video edit to JianYing (剪映), the editor by the makers of CapCut, on the computer where it is installed. The result is a draft with separate tracks that you can open and change by hand.

Setup: a Mac or a 64-bit Windows PC, JianYing 11.9.1 or later from [jianying.com](https://www.jianying.com/), signed in, and Node.js 18.17 or later. The first command downloads JianYing's own connector with `npx`; `co` does not include it. It does not reach CapCut, which is a different app.

```bash
co jianying status                                                    # is JianYing here? does not open it
co jianying edit "去掉停顿和口误，加中文字幕" --file talk.mp4            # preview
co jianying edit "去掉停顿和口误，加中文字幕" --file talk.mp4 --yes      # start; prints taskId and projectId
co jianying task <taskId> --wait 600                                  # wait for the end, or for a question
co jianying edit "字幕大一点" --draft <projectId> --yes                 # change the same draft again
co jianying export <projectId> --out final.mp4 --resolution 1080P --yes
co jianying drafts 口播                                               # find a draft made earlier
co jianying cancel <taskId> --yes
```

- **Who does the edit:** JianYing's own agent, from your words. Send what the user asked for and leave the method to it. It works in the app, so it goes on after the command returns.
- **Cost:** edits use JianYing points (积分), and JianYing does not say how many beforehand. If it stops to confirm an amount, `task` shows it. What was used is listed on the points page in JianYing, and points already used are not returned after `cancel`. An export can need a membership when the draft uses paid material.
- **Questions:** when `task` shows a question, or points to confirm, `co jianying tools respond_interaction` prints the inputs for the answer and `co jianying call respond_interaction '<json>' --yes` sends it. JianYing's rule is that `confirmed: true` means the user agreed to what it showed. The same `call` runs a `resumeAction` from any answer, for example after switching drafts.
- **No answer:** `edit --yes` and `export --yes` print a request ID before they start. Repeat the same command with `--request-id` and JianYing continues that work instead of starting it twice.
- **Drafts:** `--draft` changes the draft itself, and JianYing's connector has no command that copies one. To keep the old version, copy it in JianYing first.
- **Files:** up to 10 for each request, sent as paths on this computer. Drafts that are only in JianYing's cloud have to be downloaded in the app first.
- **What JianYing receives:** the request, the files it needs, and account and device details. It asks agents to tell the user this before the first task; the preview has its wording under `tell_the_user`. The connector also sends its own error and usage reports to ByteDance.
- **Terms:** JianYing's user agreement gives a personal, non-commercial licence. Ask JianYing before you offer this to other people as a service.
- **Same program each time:** JianYing's connector keeps its task list for each app it is started from. Run `task` from the same terminal or agent that ran `edit`.

[JianYing for your agent](https://www.jianying.com/?page=mcp), [setup guide](https://jianying.com/jianying-pc-mcp.md) (Chinese).

### shopify

Set `SHOPIFY_URL=https://store.myshopify.com` and `SHOPIFY_TOKEN` with product/order read access. `products`, `orders`, with `--limit` and `--after` from `pageInfo.endCursor` when `hasNextPage` is true. Uses Admin GraphQL `2026-07`. Order history and protected customer data depend on the app's approved access; the query reads IDs and status, without customer fields. Token renewal is manual.

[Shopify Admin GraphQL](https://shopify.dev/docs/api/admin-graphql/2026-07).

### maps

Set `GOOGLE_MAPS_API_KEY` (Places API (New) and Routes API enabled; requests bill to that key's project). `co maps place "1A Depot Close, Singapore"` finds places with address, location, rating and whether they are open now; `co maps route ORIGIN DESTINATION --mode drive|transit|walk|bicycle` gives travel time and distance, with traffic when driving (#2643).

#### Live buses and when to leave

`co maps` also says when the next bus comes and when to leave for an appointment (#4322).

```bash
co maps stops "Star Ferry" --provider kmb                      # stops with that name, their lines and IDs
co maps departures C88E34E485B43EFB --provider kmb --line 1    # the next buses there
co maps stops "Railway Square" --provider nsw
co maps departures 200060 --provider nsw                       # Central Station, Sydney
co maps route "UNSW" "Town Hall" --mode transit --provider nsw --arrive 15:00
```

| `--provider` | Where | Key | Terms |
|---|---|---|---|
| `kmb` | Hong Kong: KMB and Long Win buses | none | free to reuse, also commercially, with credit to DATA.GOV.HK and the bus companies |
| `nsw` | New South Wales: buses, trains, metro, ferries, light rail | `TFNSW_API_KEY`, free | Creative Commons Attribution; 60,000 requests a day, 5 a second |
| `google` | `route` only, many cities | `GOOGLE_MAPS_API_KEY` | billed to that key's project |

For `TFNSW_API_KEY`, make an account at [opendata.transport.nsw.gov.au](https://opendata.transport.nsw.gov.au), add an application that includes Trip Planner APIs, and save its key with `co env set TFNSW_API_KEY <key> --secret`.

- **Live or scheduled:** every time says which it is. `live` is an estimate for a vehicle that is being tracked. `scheduled` is only the timetable. Google does not say whether its times are live, so they are all marked `scheduled`.
- **When to leave:** `leave_at` counts the walk to the stop. With `--arrive` it is the latest departure that can still be caught and is in time. If there is none, the answer says so and gives the first arrival when leaving now.
- **Whose 15:00:** `nsw` reads `--arrive 15:00` as Sydney time, wherever this computer is. `google` reads it in this computer's time zone. A time that has passed today means tomorrow. `2027-01-05T15:00+08:00` is never misread.
- **The end of a line:** KMB also lists buses that end at the stop you ask about. `to` is then the stop itself.
- **Not here yet:** where a bus is on the map, and other cities' live buses.

[KMB data](https://data.gov.hk/en-data/dataset/hk-td-tis_21-etakmb), [Trip Planner APIs](https://opendata.transport.nsw.gov.au/dataset/trip-planner-apis), [Google transit routes](https://developers.google.com/maps/documentation/routes/transit-route).

### planes

Which plane is that? `co planes` answers from what volunteers' receivers hear, through [adsb.lol](https://www.adsb.lol). No key and no sign-in.

```bash
co planes overhead --lat 22.308 --lon 113.918   # the plane highest in the sky there, and its likely route
co planes near --lat -33.87 --lon 151.21 --km 40 # every plane in the air around a place, closest first
co planes overhead "Bondi Beach"                 # a place name, looked up with co maps
```

- **Where to look:** `look` is the compass direction and `angle_up` how high, from 0 at the horizon to 90 straight up. The angle counts height from sea level, so on high ground the plane stands a little lower than it says.
- **Likely route:** a plane sends its flight number, not where it is going. The route is a lookup by that number. It is `null` when adsb.lol does not know it, or when the plane is nowhere near that route.
- **An empty answer** means no volunteer's receiver heard a plane, not that none is there. Coverage is good around cities such as Sydney and Hong Kong and thin in others: it heard nothing around Shanghai when this was written.
- **Parked planes** are left out and counted in `on_the_ground`.
- **Limits and terms:** adsb.lol answers 500 requests a day for each internet address without a key. Each command uses one. A key from adsb.lol raises that: save it as `ADSBLOL_API_KEY`. Its data is free to reuse, also commercially, under the Open Database License, which asks you to credit adsb.lol.

[adsb.lol API](https://www.adsb.lol/docs/open-data/api/), #4304.

### amap

高德地图, for mainland China: places nearby, routes and weather (#4243).

```bash
co amap place 羽毛球馆 --near 望京SOHO --city 北京
co amap place 电竞馆 --near 31.2304,121.4737 --radius 2000 -n 5
co amap route 北京南站 首都机场T3航站楼 --mode transit
co amap weather 北京朝阳区
```

**Key.** On [Amap's console](https://console.amap.com), verify your identity, make an application, and add a key whose service platform is **Web服务**. Then run `co env set AMAP_MAPS_API_KEY <value> --secret`. Amap's own MCP server reads the same name. Without identity verification Amap issues no key.

**What Amap allows.** A verified individual gets 5,000 place searches, 5,000 weather calls and 150,000 basic calls (routes and addresses) a month, at 3 calls a second, [for personal study and research](https://lbs.amap.com/pages/terms/). Companies and commercial use need [a licence from Amap](https://lbs.amap.com/faq/advisory/authorization/43168) first. Its terms also forbid storing or caching what it returns and training models on it, so `co` keeps no copy. Past the allowance Amap [charges the account's balance](https://lbs.amap.com/pages/base_service_price) if it holds one; otherwise the command says the allowance is used up. A place name in `--near`, or at either end of a route, costs one extra place search; coordinates cost none, except on a transit route, where each costs one address call.

**Output.** One JSON object, the same for `co amap` and `co baidumap`, built from the provider's answer rather than passed through:

- `place`: each place has `name`, `address`, `district`, `city`, `distance_m`, `type`, `status`, `hours_today`, `hours`, `phone`, `rating`, `price_yuan`, `location` and `id`. A `null` is something the map does not say. Results come in the map's order, 20 a page (`--page`), so sort by `distance_m` for the nearest.
- `route`: `distance_m`, `duration_min`, `toll_yuan`, `fare_yuan` and `taxi_yuan` for each option, plus `legs` for transit and `steps` with `--steps`. `--mode` is `drive`, `transit`, `walk` or `bicycle`.
- `weather`: `now`, and `forecast` for the coming days.

`near`, `from` and `to` repeat the place each name was taken to mean, so an agent can see when a common name landed in the wrong city. `--city` narrows it.

**Coordinates** are GCJ-02 in both directions, the system that maps in mainland China use, a few hundred metres off GPS. Either order works, `39.99,116.48` or `116.48,39.99`. For a position read from a GPS device, add `--gps` and it is converted first.

[Places](https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch), [routes](https://lbs.amap.com/api/webservice/guide/api/newroute), [weather](https://lbs.amap.com/api/webservice/guide/api/weatherinfo). Report problems to aaron@openonion.ai.

### baidumap

百度地图, with the commands, options and output of [`co amap`](#amap), so either can stand in for the other.

**Key.** On [Baidu's console](https://lbsyun.baidu.com/apiconsole/key), make an application of type **服务端** and give it an IP whitelist, because `co` does not send an SN signature. Then run `co env set BAIDU_MAPS_API_KEY <value> --secret`.

**What Baidu allows.** An individual gets [100 place searches a day](https://lbs.baidu.com/solutions/privilege) and 5,000 address lookups and driving routes, at 3 calls a second, for non-commercial use. Commercial use needs [a licence, sold to companies only](https://lbsyun.baidu.com/cashier/auth). [Its terms](https://lbsyun.baidu.com/index.php?title=open/law) also forbid storing or caching map data. Names in `--near` and in a route use the address allowance, not the place one.

Baidu's own coordinates are BD-09. Every request here asks for GCJ-02 instead, so a `location` from one command works in the other.

[Places](https://lbs.baidu.com/docs/webapi?title=placev3%2Fguide%2Fwebservice-placeapiV3%2Fuse), [transit](https://lbs.baidu.com/docs/webapi?title=directionlite%2Fguide%2Fwebservice-lwrouteplanapi%2Ftransit), [weather](https://lbs.baidu.com/docs/webapi?title=weatherinquiry%2Fweather%2Fbase). Report problems to aaron@openonion.ai.

### didi

滴滴出行, for mainland China: price a ride, call the car, follow the driver, cancel (#4238). It talks to Didi's own MCP server, so there is nothing of Didi's to install.

Setup: open [mcp.didichuxing.com/claw](https://mcp.didichuxing.com/claw), scan the code with the Didi app to get a key, then run `co env set DIDI_MCP_KEY <key> --secret`. The key can call cars on your account, so keep it private. `co` never prints it, or the server address that carries it.

```bash
co didi price 北京南站 首都机场T3航站楼 --city 北京     # every kind of car with its price; prints estimate_id
co didi order <estimate-id> --car 快车                # preview: pickup, destination, car, price
co didi order <estimate-id> --car 快车 --yes          # a real driver sets off
co didi status <order-id>                             # state, driver, plate, minutes away, where the car is
co didi cancel <order-id> --yes                       # stops and says so if Didi charges a fee
co didi link <estimate-id>                            # or: open the same trip in the Didi app and call it there
```

- **Paying:** Didi [takes orders only from an account with password-free payment (免密支付)](https://github.com/didi/didi-ride-skill/blob/main/references/error_handling.md) switched on for its MCP service, which Didi reviews first. After that a ride is charged to the account with no further step. Without it `price` works, `order --yes` says what is missing, and `link` hands the trip to a person in the Didi app.
- **Which place:** `from` and `to` show what each name was taken to mean, and `other_places` lists the runners-up. To choose one, write it as `name@latitude,longitude`, such as `望京SOHO@39.9959,116.4811`. Locations from [`co amap place`](#amap) fit as they are. A raw GPS position is a few hundred metres off a Chinese map.
- **Cars:** `--car` takes the name or the number from `price`, and repeats: `--car 快车 --car 特惠快车` takes whichever comes first.
- **Estimates:** the price is an estimate, and it expires. Then `order` says to price the trip again. The last 20 are kept in `~/.co/didi-estimates.json`, readable only by you, so `order` can show the trip it is about to call.
- **Cancelling:** after a driver accepts, Didi may charge a fee. `cancel --yes` asks Didi first: a free ride is cancelled at once, and one with a fee is left alone until you add `--accept-fee`.
- **Didi's rule on ordering:** its [tool docs](https://mcp.didichuxing.com/api) want the user to have seen the car and the price and clearly said yes before each order, and forbid ordering automatically. The preview says so too.
- **No answer:** if Didi does not answer an order, a car may still be coming. `co didi status` without a number reads the unfinished orders. Look there before ordering again. Each estimate is sent as an order once: a repeat is refused, and a new `price` allows a new order.
- **Not covered:** rides booked for later, and finished rides, which are in the Didi app.

[Didi's tool docs](https://mcp.didichuxing.com/api) (Chinese).

### hostaway

Set `HOSTAWAY_ACCOUNT_ID` and `HOSTAWAY_API_KEY`. `listings`, `reservations [--from DATE] [--to DATE] [--listing ID]`, `reservation ID`; pages with `--limit` and `--offset`. Read-only (#1897).

### guesty

Set `GUESTY_CLIENT_ID` and `GUESTY_CLIENT_SECRET` from a Guesty Open API application. `listings`, `reservations`, `reservation ID`; pages with `--limit` and `--skip`. Guesty allows only a few token requests a day, so the token is kept in `~/.co/experimental-tokens.json` (mode 0600) until shortly before it expires. Read-only (#1898).

### xero

Uses a Xero custom connection: set `XERO_CLIENT_ID` and `XERO_CLIENT_SECRET`. `invoices [--status AUTHORISED]`, `contacts [--search TEXT]`, `pnl FROM TO`; Xero pages by `--page`. Read-only scopes only. A standard (non-custom) Xero app with a browser sign-in is not supported yet (#1899).

### bluesky, mastodon, reddit, linkedin

Posting through each network's official API (#1819–#1822, #2005). Every post previews first and is published only with `--yes`.

- `co bluesky feed`, `post TEXT`: `BLUESKY_HANDLE` and an app password as `BLUESKY_APP_PASSWORD`; `BLUESKY_PDS` for a server other than bsky.social.
- `co mastodon whoami`, `post TEXT [--visibility public|unlisted|private|direct]`: `MASTODON_URL` (your instance) and `MASTODON_TOKEN` with `write:statuses`.
- `co reddit` supports browsing, posting, comments and subscriptions. See [Reddit setup and commands](#reddit-setup-and-commands).
- `co linkedin whoami`, `post TEXT`: `LINKEDIN_TOKEN` with `openid`, `profile` and `w_member_social`, from the developer portal's token tool (valid 60 days). Posts go to your own profile. Text is published as typed, a `#hashtag` stays one, and the new post's ID is printed as `id`. @mentions are not supported.

Facebook Pages, Instagram and Threads (#1826) are not here: Meta's publishing permissions need its app review and business verification first.

#### Reddit setup and commands

Under Reddit's [Responsible Builder Policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy), you must request API access and get explicit approval. Commercial use requires Reddit's written approval.

The experimental connector uses your approved script app and an account without 2FA. Save `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME` and `REDDIT_PASSWORD` with `co env set NAME VALUE --secret`. Run `co reddit whoami` to check the account.

```bash
co reddit search "cli tools" --subreddit Python --sort top --time week --limit 5
co reddit sub Python --sort new
co reddit read t3_abc123 --comments 20 --depth 3
co reddit user spez
co reddit user spez --posts
co reddit user spez --comments
co reddit inbox
co reddit subscriptions
```

Listings accept `--limit` and `--after CURSOR`. Use the previous response's `data.after` until it is null. For `read`, pass a post ID, a Reddit permalink or a redd.it link. The first JSON listing contains the post and the second contains its comment tree.

These commands preview without contacting Reddit. Check the target, community rules and content before repeating a command with `--yes`.

```bash
co reddit post test "Hello" --text "First post"
co reddit post test "Example" --url https://example.org
co reddit comment t3_abc123 --text "Thanks for sharing"
co reddit reply t1_def456 --input-file reply.txt
co reddit subscribe Python
co reddit unsubscribe Python
```

Post IDs can omit `t3_` and comment IDs can omit `t1_`. For either comment or reply, use `--text BODY`, `--input-file FILE` for UTF-8 text, or `--input-file -` for stdin.

## Developer tools

### cloudflare

Set `CLOUDFLARE_API_TOKEN` to a user API token with Zone:Read, DNS:Read and Workers Scripts:Read. `check`, `zones`, `dns example.com`, `workers [--account ID]`, `deployments WORKER [--account ID]`. When the token sees one account, `--account` is optional. `check` confirms that a user token is active; Cloudflare's endpoint does not list permissions, and account-owned tokens need a different endpoint. Read-only: Wrangler remains the tool for deploying.

[Cloudflare API](https://developers.cloudflare.com/api/).

### gitlab

Set `GITLAB_TOKEN` to a personal access token: `read_api` to read, `api` to write. For a self-hosted instance, set `GITLAB_HOST=https://gitlab.example.com`. A project is its path (`group/project`) or number.

- `projects list`, `projects get PROJECT`
- `mr list|get|diff|comments PROJECT [NUMBER]`, `mr comment PROJECT NUMBER --input-file review.md`, `mr create PROJECT BRANCH TITLE [--target main]`
- `issue list|get PROJECT [NUMBER]`, `issue create PROJECT TITLE`, `issue comment PROJECT NUMBER --input-file reply.md`
- `pipeline list PROJECT`, `pipeline status PROJECT PIPELINE_ID` (its jobs), `pipeline logs PROJECT JOB_ID` (plain text)

Lists take `-n` and `--page`. Nothing here merges or closes. A private certificate authority must be trusted by Python.

[GitLab REST API](https://docs.gitlab.com/api/rest/).

### ga4

Uses Google Application Default Credentials with `analytics.readonly`, as `co gsc` does with its own scope. This replaces your saved default login, so ask for both scopes at once:

```sh
gcloud auth application-default login --scopes=https://www.googleapis.com/auth/analytics.readonly,https://www.googleapis.com/auth/webmasters.readonly,https://www.googleapis.com/auth/cloud-platform
```

The Google Analytics Admin API and Data API must be enabled in the project that login bills. `properties`, `report PROPERTY_ID --metrics sessions,totalUsers --dimensions date`, `pages PROPERTY_ID`, `sources PROPERTY_ID`, with `--since` and `--until`. The default range is the last 28 full days. Read-only.

[GA4 Data API](https://developers.google.com/analytics/devguides/reporting/data/v1).

## More work tools

### clickup

Set `CLICKUP_TOKEN` to a personal token (`pk_...`). `workspaces`, `spaces WORKSPACE_ID`, `lists SPACE_ID`, `tasks LIST_ID [--closed]`, `task ID`, `comments ID`, `create LIST_ID TITLE`, `update ID --status "in progress"`, `comment ID --input-file reply.txt`. The v2 API has no text search, so there is no `search` command.

[ClickUp API](https://developer.clickup.com/).

### servicenow

Set `SERVICENOW_URL=https://<instance>.service-now.com`, `SERVICENOW_USER` and `SERVICENOW_PASSWORD`. `incidents [--query active=true^priority=1]`, `incident NUMBER`, `changes`, `change NUMBER`, `cmdb TEXT`, `kb TEXT`, `create --input-file incident.json`, `update SYS_ID --input-file fields.json`. In an update, `comments` is visible to the caller and `work_notes` is internal. Instances that allow only OAuth or single sign-on are not supported yet.

[ServiceNow Table API](https://www.servicenow.com/docs/bundle/zurich-api-reference/page/integrate/inbound-rest/concept/c_TableAPI.html).

### salesforce

Set `SALESFORCE_URL` to your My Domain address, and `SALESFORCE_CLIENT_ID` and `SALESFORCE_CLIENT_SECRET` of an app with the client credentials flow enabled and a run-as user. That user's permissions apply. A sandbox uses its own address. `query "SELECT Id, Name FROM Account" [-n 50]`, `objects`, `record TYPE ID`, `create TYPE --input-file fields.json`, `update TYPE ID --input-file fields.json`. Browser sign-in is not supported yet.

[Salesforce REST API](https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/).

## Chat bots and personal tools

### line

An Official Account through the Messaging API, not your personal LINE. Set `LINE_CHANNEL_ACCESS_TOKEN`. `bot`, `webhook`, `profile USER_ID`, `push ID --input-file message.txt`, `reply REPLY_TOKEN --input-file message.txt`. User IDs and reply tokens come from your webhook's events; this connector does not receive them. Pushes count toward the account's monthly limit.

[LINE Messaging API](https://developers.line.biz/en/reference/messaging-api/).

### qq

Tencent's official bot platform, not a personal QQ account. Set `QQ_BOT_APP_ID` and `QQ_BOT_SECRET`. `bot`, `guilds`, `channels GUILD_ID`, `send channel|group|user ID --input-file message.txt [--reply-to MSG_ID]`. Group and user IDs are the openids in your bot's events. QQ restricts messages that do not answer one, so pass `--reply-to` when you can.

[QQ bot API](https://bot.q.qq.com/wiki/develop/api-v2/).

### anki

Open Anki on this computer with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on. No login. `decks`, `stats DECK`, `search "deck:Japanese is:due"`, `add DECK FRONT BACK [--tag TAG]`, `sync`. The note type defaults to `Basic`; a non-English Anki names it in its own language, so pass `--model`.

### octoprint

Sends a sliced file to a 3D printer through [OctoPrint](https://octoprint.org), prints it, and watches the job. Set `OCTOPRINT_URL`, such as `http://octopi.local`, and `OCTOPRINT_API_KEY`, a key you create under Application Keys in OctoPrint's user settings. OctoPrint is removing its old global key, so do not use that one.

```bash
co octoprint status                      # state, file, percent done, seconds left
co octoprint upload bracket.gcode        # send the file; it does not print yet
co octoprint print bracket.gcode         # preview: what will happen, and how to stop it
co octoprint print bracket.gcode --yes   # print, and check that the job really started
co octoprint pause                       # and resume
co octoprint cancel --yes                # end the job for good
```

It takes sliced `.gcode` files made for your printer. A 3D model such as an `.stl` must be sliced first. `upload` keeps an existing file of the same name unless you pass `--yes`.

OctoPrint can accept a command that the printer then does not follow. `print`, `pause`, `resume` and `cancel` wait up to 15 seconds for the printer to get there, and fail with the state it reports if it does not.

`OCTOPRINT_URL` may use `http` only for an address inside your home network. Anything on the internet needs `https`, so the key is not sent in the clear.

Bambu Lab printers do not go through OctoPrint and are not covered.

[OctoPrint REST API](https://docs.octoprint.org/en/main/api/).

### ticktick

Works with TickTick and 滴答清单. Set `TICKTICK_TOKEN` from Settings > Account > API Token; for 滴答清单 also `co env set TICKTICK_HOST dida365.com`. `projects`, `tasks PROJECT_ID`, `create TITLE --project ID [--due 2027-01-05T09:00:00+0000]`, `complete PROJECT_ID TASK_ID`. `projects` does not list the Inbox.

[TickTick Open API](https://developer.ticktick.com/docs/openapi.md).

## Your phone

`co android` and `co iphone` take the same commands. Reading runs at once. `open`, `tap`, `type`, `swipe`, `back` and `home` preview until `--yes`. All but `home` then print the screen that came of them, so an agent sees what its tap did without a second command.

```bash
co android devices                                # real phones first, then simulators
co android open com.android.settings --yes
co android screen                                 # each item with a ref, such as @e10
co android tap @e10 --yes                         # or the exact words: tap "Network & internet"
co android type "拿铁" --into @e7 --enter --yes
co android screenshot ./now.png                   # for what the text leaves out: photos, maps, games
co android live                                   # the same screen in a window, for the person watching
co android close                                  # let go of the phone
```

A ref is good until the screen changes, so use the ones in the latest output. With several phones connected, add `--device` and the name from `devices`.

**A tap is real.** It can send a message, place an order or delete a photo, as the phone's owner, and `co` cannot take it back.

[agent-device](https://github.com/callstack/agent-device), an open source tool by Callstack, does the reading and tapping. Install it with `npm install -g agent-device` (Node 22.12 or later). `co` passes it only its own `AGENT_DEVICE_` settings, not the keys saved in `co env`.

### android

1. On the phone, turn on USB debugging in Developer options, connect the cable and allow the computer.
2. Install `adb`: `brew install --cask android-platform-tools`.
3. For `live`, install [scrcpy](https://github.com/Genymobile/scrcpy): `brew install scrcpy`. Clicks and keys in its window reach the phone too.

Android's own limits: an app can mark a screen as private, such as a bank's, and then the picture is black. Xiaomi phones need a second switch, "USB debugging (Security settings)", before a computer can tap.

### iphone

1. You need a Mac with Xcode. Pair the iPhone in Device Hub, or in Devices and Simulators before Xcode 27.
2. On the iPhone, turn on Developer Mode in Settings > Privacy & Security.
3. Give your Apple team ID: `co env set AGENT_DEVICE_IOS_TEAM_ID ABCDE12345`. It signs a small helper app that Apple's test system needs on the phone. The first `open` builds and installs it, which takes a few minutes, so keep the phone unlocked.

On an iPhone, `screen` reads the app you opened with `co iphone open`, so start with that. When a tap leads into another app, open that one the same way.

`live` opens Device Hub, part of Xcode 27, on iOS 27 or later. The iPhone shows which Mac is in control, and its owner can end it there. Apple's limits: apps cannot use the camera or microphone while Device Hub shows the phone, and a call stops the picture.

### watch

`co watch devices`, `co watch screenshot ./watch.png` and `co watch live`, for an Apple Watch paired with a Mac in Device Hub. `live` needs Xcode 27 and watchOS 27. Wake the watch first: asleep, it can take a while to answer. Apple gives no way to tap on a real watch from a command. In the live window, a person can.

[Device Hub](https://developer.apple.com/documentation/xcode/interacting-with-your-app-in-device-hub).

## Your own voice

`co elevenlabs` and `co minimax` turn text into an mp3, in a voice from the service or in a copy of your own. Both are paid services.

```bash
co elevenlabs clone "My voice" --sample me.m4a          # preview
co elevenlabs clone "My voice" --sample me.m4a --yes    # upload, prints voice_id
co elevenlabs say <voice-id> --input-file script.txt --output voice.mp3 --yes
```

**Only copy a voice whose owner agreed.** That is your own voice, or a person who said yes to this use. ElevenLabs asks for the owner's [explicit and informed consent](https://elevenlabs.io/use-policy). MiniMax asks for [the right holder's authorization](https://platform.minimax.cn/protocol/user-agreement) (3.18). `clone --yes` uploads the recording to that service. ElevenLabs may ask the owner to verify the voice before use; the command says so when it does.

**A recording opens by saying it is AI-made.** `say` adds one spoken sentence at the start: "以下声音由人工智能合成。" for Chinese text, "The following voice was generated by AI." for any other. `--label "your words"` changes the sentence and `--label none` leaves it out. The JSON result repeats it as `ai_label`. The sentence is part of the text, so it is charged with it.

With or without the sentence, say that the voice is AI-made where you publish it. MiniMax's China terms require a clear label on anything published (1.7), and China's [labelling rules](https://www.news.cn/politics/20250314/a1b951d7fc3145deaa6c0f3410ef5aff/c.html) ask the person posting to declare it, for example with the platform's own AI-content switch. ElevenLabs also puts an [inaudible watermark](https://elevenlabs.io/docs/help-center/legal/audio-detector/what-is-watermarking-and-why-is-eleven-labs-using-it) in its audio, and forbids removing it.

`say` writes a new file and never replaces one. If a request times out it may still have been charged, so look at your account before running it again.

### elevenlabs

Set `ELEVENLABS_API_KEY`. Copying a voice needs a [plan with Instant Voice Cloning](https://elevenlabs.io/pricing), Starter or above. One to two minutes of clear speech is enough, and `--sample` can be given more than once.

`voices [--category cloned]`, `clone NAME --sample FILE [--clean]`, `say VOICE_ID --input-file script.txt --output voice.mp3 [--model eleven_v4]`.

[Create a voice](https://elevenlabs.io/docs/api-reference/voices/ivc/create), [text to speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert), [models](https://elevenlabs.io/docs/overview/models).

### minimax

MiniMax runs two platforms with separate accounts and keys. Set `MINIMAX_API_KEY`. For a key from [platform.minimax.cn](https://platform.minimax.cn/docs/api-reference/voice-cloning-clone), also run `co env set MINIMAX_REGION china`. That one asks for identity verification before copying a voice, and its terms (3.16) limit it to use inside mainland China. The default is [platform.minimax.io](https://platform.minimax.io/docs/api-reference/voice-cloning-clone).

`voices [--kind system]`, `clone VOICE_ID --sample FILE [--clean]`, `say VOICE_ID --input-file script.txt --output voice.mp3 [--model speech-2.8-turbo]`. You choose the voice ID when you copy it. The recording is 10 seconds to 5 minutes, 20 MB at most, and one `say` reads fewer than 10,000 characters.

MiniMax charges for the copy the first time `say` uses it, and deletes a copy that `say` has not used within 7 days. `voices` shows a copy only after that first use.

[Text to speech](https://platform.minimax.io/docs/api-reference/speech-t2a-http), [prices](https://platform.minimax.io/docs/guides/pricing-paygo), [prices in China](https://platform.minimax.cn/docs/pricing/overview).

## This computer

### screen

Pictures and video of your Mac's screen, or of one window, with macOS's own `screencapture`. macOS only for now. No login, nothing to install, and nothing is uploaded.

```bash
co screen windows                                        # what can be captured: id, app, title, size
co screen shot --window Terminal --output term.png       # one window
co screen shot                                           # the main display, as screen-<time>.png in this folder
co screen record --window Terminal --output demo.mp4     # starts, and gives the terminal back
co screen stop                                           # ends it, saves it, prints the path
co screen record --seconds 20 --clicks -o demo.mp4       # record 20 seconds and wait for the file
```

- **Permission:** macOS asks a person once to allow Screen Recording for the app that runs `co`: System Settings > Privacy & Security > Screen & System Audio Recording, then quit and reopen that app. Until then `co screen` stops and names this setting. Recent versions of macOS ask again from time to time.
- **What it shows:** a screen can show passwords and private messages. `--window` keeps to one window. It takes an ID from `windows`, or words from the app or title when only one window matches.
- **A window's video before macOS 26:** the system records the part of the screen where the window was at the start, so keep the window in front and do not move it. From macOS 26 it records the window itself. The command prints which one you get.
- **Ending:** a recording always ends: at `--seconds`, at `--limit` (10 minutes unless you say otherwise, 2 hours at most) or on `co screen stop`. There is one recording at a time. Stopping one that already ended prints where it was saved.
- **Files:** `.png` or `.jpg` for pictures, `.mp4` or `.mov` for video. A file that is already there is never replaced.
- **Sound:** `--mic` records the microphone, which macOS asks about separately. The sound the Mac plays is not recorded. On macOS 15 the video can start a few seconds late with `--mic`, so wait a moment before you begin.
- **Displays:** `--display 2` captures the second display.

`co ai` sees the picture that `shot` takes, as it does with `co browser take_screenshot`.

### blender

Look into a Blender file, change it with a script, and render it, with the Blender on this computer and without opening its window. No login, and nothing is uploaded.

Setup: Blender 4.0 or later from [blender.org](https://www.blender.org/download/). `co` finds it on `PATH`, in Applications on a Mac and in Program Files on Windows. If yours is somewhere else: `co env set BLENDER_PATH <path>`.

```bash
co blender inspect scene.blend                                   # objects, cameras, lights, materials, as JSON
co blender run add_chair.py --file scene.blend --save new.blend  # change it with your script
co blender render new.blend --output chair.png                   # see what the script made
co blender render new.blend --percent 25 --samples 16 -o quick.png   # a fast look first
co blender run make_table.py --save table.blend                  # start without a file
```

- **`inspect`:** gives each object's place, turn and `bounds`, the box it fills with its modifiers applied, in world units with Z up. It also lists pictures and linked files that are missing. Up to 100 objects and 100 materials unless you pass `--limit`.
- **`run`:** the script uses `bpy`, Blender's own Python module, and has full access to this computer. The answer lists the objects it added and removed and what it printed. When the script fails, `co` names the line and saves nothing. Without `--file` it starts from Blender's default scene: a cube, a light and a camera.
- **Scripts inside a file:** a `.blend` file can carry scripts and driver expressions, and `co` never runs them. Some rigs need theirs, so such a file can look different here; `inspect` shows `scripts_not_run`, and `render` says so.
- **Files:** a file that is already there is replaced only with `--yes`. `render` leaves the `.blend` as it is, and does not write the extra pictures that a File Output node in the file asks for.
- **Other formats:** import them in a script, for example `bpy.ops.wm.stl_import(filepath="part.stl")`, and save a `.blend`.
- **Engine:** `render` uses the file's own. EEVEE and Workbench need a graphics driver. On a server without one, use `--engine cycles`. In Blender 5 a file's compositing nodes can need the driver too; turn them off in a copy with a script that sets `bpy.context.scene.render.use_compositing = False`.
- **Unsaved work:** if the file is open in Blender, `co` sees the version that was last saved.

`co ai` sees the picture that `render` makes, as it does with `co browser take_screenshot`.

To work together with a person in an open Blender window, use Blender Lab's own [MCP server](https://projects.blender.org/lab/blender_mcp).

## Servers in your home

### hass

Home Assistant puts the lights, air conditioning, sensors and locks of a home behind one local API. Set `HASS_URL`, such as `http://homeassistant.local:8123`, and `HASS_TOKEN`, a long-lived access token you create on your Home Assistant profile's Security page.

```bash
co hass states --domain light                  # every light: ID, on or off, name
co hass state climate.bedroom                  # one device and its attributes
co hass call light.turn_off light.study        # preview
co hass call light.turn_off light.study --yes  # do it, then print the new state
echo '{"temperature": 21}' | co hass call climate.set_temperature climate.bedroom --input-file - --yes
```

`states` keeps the ID, state and name of each device, because a whole home with every attribute is too long to read. `state` prints everything about one. `call` names one device and one service. `--input-file` takes the service's fields and refuses anything that would add a second device or a whole room. Home Assistant's Developer tools > Actions page lists each service and its fields.

After a call, `changed` is false when Home Assistant accepted it but reported nothing new: the device was already that way, or it is slow to answer.

**Locks, alarms and garage doors use the same `call`.** `co hass call lock.unlock lock.front_door --yes` opens a real door, so read the preview. The token can do whatever its Home Assistant user can.

`HASS_URL` may use `http` only for an address inside your home network. Anything on the internet needs `https`, so the token is not sent in the clear.

[Home Assistant REST API](https://developers.home-assistant.io/docs/api/rest/).

## Cars

### tesla

Checks a Tesla and runs a few commands on it, through your own Tesla developer app. Nothing passes through ConnectOnion.

```bash
co tesla status                       # battery, range, charging, climate, lock, open doors
co tesla climate on --temp 21 --yes   # warm it up; climate off undoes it
co tesla charge limit 80 --yes        # also charge start and charge stop
co tesla lock --yes
co tesla wake --yes                   # a sleeping car takes no commands
```

**Reading never wakes the car.** `data` is `live` when the car is awake and `saved` when it sleeps: then it is what the car last reported, and `seconds_old` says when. A field the car did not send is `null`.

**Commands** preview until `--yes`, run once, and then read the car back. `confirmed` is true only when the car itself shows the change. There is no command that unlocks, opens or starts the car, or that gives another key access to it.

**Set it up once.** You need a web domain you can put a file on.

1. Make a key pair. Keep the private one on this computer:

   ```bash
   openssl ecparam -name prime256v1 -genkey -noout -out tesla-private-key.pem
   openssl ec -in tesla-private-key.pem -pubout -out com.tesla.3p.public-key.pem
   ```

2. Put the public one at `https://<your domain>/.well-known/appspecific/com.tesla.3p.public-key.pem`.
3. Create an app at [developer.tesla.com](https://developer.tesla.com) with your domain as an allowed origin, `https://<your domain>/` as the redirect URI, and the vehicle information, vehicle commands and vehicle charging permissions. Then save its settings:

   ```bash
   co env set TESLA_CLIENT_ID <id>
   co env set TESLA_CLIENT_SECRET <secret> --secret
   co env set TESLA_DOMAIN example.com
   co env set TESLA_KEY_FILE ~/tesla-private-key.pem
   co env set TESLA_REGION na     # North America, Asia, Australia; or eu, or cn
   ```

4. Register the domain and sign in. `connect` prints a link; approve, then give it the address you land on, in quotes:

   ```bash
   co tesla register --yes
   co tesla connect
   co tesla connect 'https://example.com/?code=...'
   ```

5. For commands, open `https://tesla.com/_ak/<your domain>` on the phone with the Tesla app and approve the key. Then install Tesla's own [tesla-control](https://github.com/teslamotors/vehicle-command), which signs each command. It needs Go, on macOS or Linux:

   ```bash
   git clone https://github.com/teslamotors/vehicle-command
   cd vehicle-command && go install ./cmd/tesla-control
   ```

With several cars on the account, set `TESLA_VIN` or pass `--vin`.

**Cost.** Tesla bills your app, not ConnectOnion: $1 buys 1,000 commands, 500 reads or 50 wake-ups, and each account gets $10 a month free. A command here is followed by one to three reads.

**Limits.** Model S and X from before 2021 do not take signed commands; `status` still reads them. China is a separate service: a tesla.cn account and an app at developer.tesla.cn. The car's location is not asked for. The range is converted from the miles Tesla sends.

[Fleet API](https://developer.tesla.com/docs/fleet-api), [vehicle endpoints](https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints), [keys](https://developer.tesla.com/docs/fleet-api/virtual-keys/developer-guide).

## Robots

### ros

Any robot or simulator that runs [ROS 2](https://docs.ros.org). `co ros` uses the ROS 2 that is already there; nothing is added to the robot.

```bash
co ros topics                                       # what the robot tells, and what it listens to
co ros read /odom --field pose.pose.position        # the next message, as JSON
co ros look /camera/image_raw --output view.png     # the camera's next picture
co ros actions                                      # what it can be asked to do, with an empty goal to fill in
co ros goal /turtle1/rotate_absolute '{theta: 1.57}' --yes
co ros drive /cmd_vel --seconds 2 --forward 0.2 --yes
co ros stop
```

**Setup.** In a shell where `ros2` works, there is none. When ROS 2 lives somewhere else, `ROS_SHELL` is the command that reaches it:

```bash
co env set ROS_SHELL 'docker exec -i my_container /ros_entrypoint.sh'
co env set ROS_SHELL 'ssh pi@robot.local source /opt/ros/jazzy/setup.bash &&'
```

A robot on another domain needs its number there too, such as `docker exec -i -e ROS_DOMAIN_ID=5 …`. `read` and `goal` need the robot's own message types, so load its workspace as well if it has one.

**Moving.** `goal` and `drive` print a preview until `--yes`. The preview holds what the robot's own files say about the goal's fields, such as radians or metres, or how far the speed would take it. With `--yes` the robot moves only while the command runs. The command ends the goal, or sends zero speed, when it is interrupted, killed, or out of touch with the robot for 3 seconds. `goal` also cancels after `--limit` seconds (60 by default), and `drive` always has an end.

**Stopping.** `co ros stop` needs no `--yes`. It cancels every goal and sends zero speed to every `cmd_vel` topic, on every robot this ROS 2 can see. The robot hears it after one to three seconds, because ROS 2 first has to find it. It is not an emergency stop.

**Answers.** One JSON value on stdout. A list longer than 100 items is cut and says how long it was; `--full` prints it. `inf` and `nan` come as strings. `goal` exits with 1 when the goal was not reached. `co ros stop` exits with 1 when something did not confirm.

`ros2` still does the rest: services, parameters, launch files and recordings.

## Official CLI adapters


### dingtalk

Install and sign in to the official `dws` CLI. `co dingtalk whoami`, `people NAME`, with optional `--profile NAME`. Uses the installed CLI's `--format json`, returns its result unchanged, and neither selects recipients nor sends messages.

[dws official source](https://github.com/DingTalk-Real-AI/dingtalk-workspace-cli). Consult the installed `dws --help` for authentication and profile support.

### wecom

Install the official CLI with `npm install -g @wecom/cli`, version 1.2.1 or later, and sign in once with `wecom-cli auth init` (QR code). Older versions use different command names and will refuse these calls.

`co wecom check`, `contacts NAME`, `todos [--search WORDS] [--status finished]`, `todo-create TITLE [--due 2027-01-05] [--assign USER_ID] [--input-file details.txt]`. Your company's administrator decides whether the bot may search contacts.

[wecom-cli official source](https://github.com/WecomTeam/wecom-cli).

### zapier

Install Zapier's own CLI with `npm install -g @zapier/zapier-sdk-cli`, version 0.88.0 or later, and sign in with `zapier-sdk login`. `co zapier apps NAME`, `actions APP`, `show APP TYPE ACTION`, `connections APP`, `connect APP`, `run APP TYPE ACTION INPUTS --connection ID`. Unlike the other connectors, it adds one field to a listing: `actions` marks each action `reads` or `acts`. Each successful run uses a Zapier task. See [co zapier](zapier.md).

## Feedback

Write to aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues). Automated tests cover one request from each connector, every write's preview/confirmation boundary, pagination, host restrictions and URL/range encoding, using stand-ins for the providers.

## When something fails

A failed request prints one line: the HTTP status, what that status usually means for your own account, the provider's own short reason when it sent one (with any credential it echoed replaced by `[redacted]`), and `Next: co <name> --help`, where the setup line is. The provider's full response body is never printed. A missing or malformed `--input-file` is one line too. Previews name the item a write would change under `target`.

Client-credential tokens (Hostaway, Guesty, Xero, Reddit) are cached per credential, so changing the client ID or username uses the new account at once. A token the provider refuses with 401 is dropped; a read asks for a new one and runs once more. Guesty is the exception, because it allows only a few token requests a day: its next run asks afresh. Reddit can refuse a post, comment or reply with HTTP 200. The CLI reports the reasons in `json.errors` as a failure.
