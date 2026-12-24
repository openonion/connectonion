# Experimental integrations (#2153)

Small connectors, implemented against each provider's documented API or official CLI. **None has been run against a real account yet.** Their request shapes are tested offline only, and every command's `--help` starts with "Experimental:" and says so. If one does not work for you, please open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command you ran and what it printed; that is how they get fixed and promoted to full commands.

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

`co gtasks lists`, `tasks [LIST_ID]` (default list `@default`; `--completed` includes done ones), `create TITLE [--list ID] [--due YYYY-MM-DD]`, `complete TASK_ID [--list ID]`. Needs the Google sign-in to grant the `tasks` permission, which `co auth google` does not ask for yet, so this cannot work until it does. When the saved sign-in lists its permissions and `tasks` is not among them, the command says so before sending anything.

[Google Tasks API](https://developers.google.com/workspace/tasks/reference/rest).

### meet

Meeting transcripts from Google Meet. `co meet records [--filter ...]` lists recent conference records, `transcripts RECORD` lists a record's transcripts (each also saved as a Google Doc), and `text conferenceRecords/<id>/transcripts/<id>` prints the transcript as `time  speaker: words` lines (`--json` keeps the provider's entries). Needs `meetings.space.readonly`, which `co auth google` does not ask for yet, so this cannot work until it does; the command says so before sending anything. Someone must also have turned transcription on in the meeting.

[Meet REST API](https://developers.google.com/workspace/meet/api/guides/overview).

## Microsoft setup

Run `co auth microsoft` with full consent, rather than `--core`. Existing users must consent again after the broker adds `Files.ReadWrite`; refreshing an existing token does not grant new permissions. SharePoint needs site access and To Do needs `Tasks.ReadWrite`. Tenant policy may require an administrator's approval. Excel's range API needs **Files.ReadWrite even for reads**, and `co auth microsoft` grants files read-only (`Files.Read.All`) today, so `co excel` cannot work yet; it says so before sending anything.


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

Meeting transcripts from Microsoft Teams (work or school accounts). `co teams-meeting recent` lists transcripts of meetings you organized, `find JOIN_URL` turns an invite's join link into a meeting ID, `transcripts MEETING_ID` lists that meeting's transcripts, and `text MEETING_ID TRANSCRIPT_ID` prints `time  speaker: words` lines (`--vtt` prints Teams' WebVTT unchanged). `find` needs `OnlineMeetings.Read`, which `co auth microsoft` grants. `recent`, `transcripts` and `text` need `OnlineMeetingTranscript.Read.All`, which `co auth microsoft` leaves out on purpose because it needs an administrator's consent (see [Microsoft permissions](../integrations/microsoft.md)), so they cannot work yet and say so before sending anything.

[Graph call transcripts](https://learn.microsoft.com/en-us/graph/api/resources/calltranscript?view=graph-rest-1.0).

## Apple apps on this Mac

These four drive Apple's own apps, so they need macOS and no login. Nothing is uploaded. The first command makes macOS ask whether your terminal may control the app. If you said no, turn it on in System Settings > Privacy & Security > Automation. `check` tests exactly this.

IDs and dates come back as JSON; times carry this Mac's UTC offset. Times you type are in this Mac's timezone: `2027-01-05T09:00`, or a date alone for midnight.

### apple-notes

`check`, `folders`, `list [--folder NAME]`, `search TEXT`, `read ID`, `create TITLE [--folder NAME] [--input-file note.txt]`. Notes are read and written as plain text, without formatting or attachments. A locked note is listed with `"locked": true` and its text is `null`. Reading every folder includes Recently Deleted. There is no append: changing a note's text through automation rewrites the whole note, which could lose attachments.

### apple-reminders

`check`, `lists`, `list [--list NAME] [--all]`, `add TITLE [--list NAME] [--due WHEN] [--notes TEXT]`, `complete ID`.

### apple-calendar

`check`, `calendars`, `events [--calendar NAME] [--from DATE] [--to DATE]`, `add TITLE --calendar NAME --start WHEN --end WHEN`. The default range is seven days from today.

Calendar does not expand repeating events for scripts. `events` returns them separately under `recurring`, with the first time and the repeat rule. A weekly meeting is there, not under `events`.

### apple-mail

`check`, `accounts`, `list [--account NAME] [--mailbox NAME]`, `read ID [--account NAME] [--mailbox NAME]`, `draft --to ADDRESS --subject TEXT --input-file message.txt`. An ID belongs to its mailbox, so pass `read` the same `--account` and `--mailbox` as `list`. `draft` opens the draft in Mail for you to send; no command here sends mail.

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

Set a valid `DROPBOX_TOKEN` with file metadata access. `list [--path /Reports]`, `info /Reports/file.pdf`. Use `--cursor` while `has_more` is true. Token renewal is manual in this experiment; there is no daemon or automatic token refresh.

[Dropbox HTTP API](https://www.dropbox.com/developers/documentation/http/documentation).

### figma

Set `FIGMA_TOKEN` with file-content/comments/library read scopes as needed. `read FILE_KEY [--depth 2]`, `comments FILE_KEY`, `components FILE_KEY`. The key is from the Figma file URL. This experiment reads designs; it does not edit the canvas.

[Figma REST API](https://developers.figma.com/docs/rest-api/).

### shopify

Set `SHOPIFY_URL=https://store.myshopify.com` and `SHOPIFY_TOKEN` with product/order read access. `products`, `orders`, with `--limit` and `--after` from `pageInfo.endCursor` when `hasNextPage` is true. Uses Admin GraphQL `2026-07`. Order history and protected customer data depend on the app's approved access; the query reads IDs and status, without customer fields. Token renewal is manual.

[Shopify Admin GraphQL](https://shopify.dev/docs/api/admin-graphql/2026-07).

### maps

Set `GOOGLE_MAPS_API_KEY` (Places API (New) and Routes API enabled; requests bill to that key's project). `co maps place "1A Depot Close, Singapore"` finds places with address, location, rating and whether they are open now; `co maps route ORIGIN DESTINATION --mode drive|transit|walk|bicycle` gives travel time and distance, with traffic when driving (#2643).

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
- `co reddit whoami`, `post SUBREDDIT TITLE --text BODY | --url LINK`: a Reddit "script" app's `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET`, plus `REDDIT_USERNAME` and `REDDIT_PASSWORD`.
- `co linkedin whoami`, `post TEXT`: `LINKEDIN_TOKEN` with `openid`, `profile` and `w_member_social`, from the developer portal's token tool (valid 60 days). Posts go to your own profile.

Facebook Pages, Instagram and Threads (#1826) are not here: Meta's publishing permissions need its app review and business verification first.

## Official CLI adapter


### dingtalk

Install and sign in to the official `dws` CLI. `co dingtalk whoami`, `people NAME`, with optional `--profile NAME`. Uses the installed CLI's `--format json`, returns its result unchanged, and neither selects recipients nor sends messages.

[dws official source](https://github.com/DingTalk-Real-AI/dingtalk-workspace-cli). Consult the installed `dws --help` for authentication and profile support.

## Feedback

Report problems as a [GitHub issue](https://github.com/openonion/connectonion/issues). Offline tests cover one request from each connector, every write's preview/confirmation boundary, pagination, host restrictions and URL/range encoding. They are not a claim that any API was tested with a live account.

## When something fails

A failed request prints one line: the HTTP status, what that status usually means for your own account, the provider's own short reason when it sent one (with any credential it echoed replaced by `[redacted]`), and `Next: co <name> --help`, where the setup line is. The provider's full response body is never printed. A missing or malformed `--input-file` is one line too. Previews name the item a write would change under `target`.

Client-credential tokens (Hostaway, Guesty, Xero, Reddit) are cached per credential, so changing the client ID or username uses the new account at once. A token the provider refuses with 401 is dropped; a read asks for a new one and runs once more. Guesty is the exception, because it allows only a few token requests a day: its next run asks afresh. A Reddit post Reddit refuses (it answers HTTP 200 with reasons in `json.errors`) is reported as an error, not printed as a success.
