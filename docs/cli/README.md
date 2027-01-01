# ConnectOnion CLI

The `co` command-line interface lets you create production-ready AI agent projects in seconds.

## The Problem

Setting up AI agent projects is tedious:
- Manual `.env` file configuration
- Copy-pasting boilerplate code
- Setting up authentication and API keys
- Managing cryptographic identity
- Inconsistent project structure

## The Solution

```bash
co create my-agent
cd my-agent
python agent.py
```

Done. You now have a complete, working AI agent.

## Quick Start (60 seconds)

```bash
# Install
pip install connectonion

# Create agent
co create my-agent

# Run it
cd my-agent
python agent.py
```

The CLI automatically:
1. Creates your global identity (`~/.co/`)
2. Guides you through API key setup
3. Generates complete project structure
4. Authenticates for managed keys

## All Commands

### Experimental integrations

Small, new connectors. Each one's `--help` starts with "Experimental:". If one doesn't work for you, write to aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues).

- **Google:** `co gdocs`, `co gslides`, `co gforms`, `co gtasks`, `co meet` (meeting transcripts), `co maps` (places, routes, and live buses in Hong Kong and New South Wales)
- **Maps in China:** `co amap` (高德地图), `co baidumap` (百度地图)
- **Microsoft:** `co sharepoint`, `co excel`, `co todo`, `co teams-meeting` (meeting transcripts)
- **Work tools:** `co airtable`, `co todoist`, `co trello`, `co hubspot`, `co stripe` (read-only), `co confluence`, `co zendesk`, `co dropbox`, `co figma`, `co jianying` (剪映, edit a video in the app on your computer), `co shopify`, `co dingtalk`, `co wecom` (企业微信), `co clickup`, `co servicenow`, `co salesforce`
- **Any other app:** `co zapier` (runs one action through your own [Zapier](zapier.md) account)
- **Developer tools:** [`co sandbox`](sandbox.md) (private command execution through OpenOnion), `co gitlab`, `co cloudflare` (read-only), `co ga4` (read-only)
- **Around you:** `co planes` (which plane is overhead)
- **This computer:** `co screen` (macOS: a picture or a video of the screen, or of one window)
- **Paper:** `co print`, `co scan` ([your own printer and scanner](print.md), macOS and Linux)
- **Chat bots:** `co line`, `co qq`
- **Your phone:** `co android`, `co iphone`, `co watch` (Apple Watch: screenshot and live view)
- **Voice:** `co elevenlabs`, `co minimax` (read text aloud, in a copy of your own voice too)
- **Your home:** `co hass` (Home Assistant)
- **Personal:** `co ticktick`, `co anki`, `co icloud` (iCloud Drive on a Mac), `co kakaotalk` (messages to yourself), `co meituan` (美团, read-only)
- **Robots:** `co ros` (read a ROS 2 robot, move it, stop it)
- **3D printing:** `co octoprint`
- **Business records:** `co hostaway`, `co guesty`, `co xero`, `co quickbooks` (read-only)
- **Social:** `co bluesky`, `co mastodon`, `co reddit` (browse, post, comment and manage subscriptions), `co linkedin`

Setup and every command: [experimental-integrations.md](experimental-integrations.md).

### Jira Cloud

Read your Jira issues and their comments with `co jira`: `co jira changes` lists the issues you
are assignee, reporter or watcher on, and `co jira show KEY-1` gives one issue with its status and comments.
See [Jira setup, scope and JSON commands](jira.md).

This page walks through the commands in prose. The CLI itself is the register,
at three levels, each complete at its own level:

```bash
co                      # every top-level command with a one-line summary
co commands             # every command and subcommand, one per line — grep it
co gmail --help         # the options and subcommands of one command
```

`co commands` is plain text with no colour codes in a pipe, so
`co commands | grep draft` finds the draft commands without knowing which group
holds them. In a terminal the same lines have the command column coloured:
every `co` command follows one look, written down in [audit.md](audit.md#look-the-standard-co-holds-itself-to-1997).

### Claude Code connector preview

`co claude --cwd /path/to/project --model haiku` opens Claude's native
interactive terminal. On exit it prints the verified session ID; pass
`--resume <id>` to reopen that session. The wrapper installs temporary Hooks
through an authenticated loopback receiver and reads user/assistant messages
from the exact transcript path supplied by `SessionStart`. It skips unknown
transcript records and does not forward thinking or raw tool data.

`co claude run "Fix the tests" --cwd /path/to/project` starts one Claude Code
turn using the same runner as a Host-delegated Claude Work Room. Its JSON output
includes the Claude session ID. Pass `--session <id>` on a later run to continue
that conversation. A failed run prints a JSON error and exits nonzero.

The connector installs a temporary `SessionStart` Hook and checks its session
ID and transcript path. A shared terminal can hand over before its first
prompt: that first browser message starts a new native Claude session, while
later messages resume the session that already has a completed turn. Host/COAI Claude
delegation uses this same path. Every headless run (`co claude run`, `co ai`
delegation, and browser turns in a shared terminal) loads only your user
settings plus the connector's Hooks (`--setting-sources user
--strict-mcp-config`): a repository's `.claude/settings.json`,
`.claude/settings.local.json`, `CLAUDE.md`, and MCP servers do not load, so a
cloned repo cannot add Hooks or allow Bash in a turn nobody is watching. The
interactive `co claude` terminal keeps Claude's normal project settings,
because you are at the keyboard and Claude's own folder-trust prompt applies
there. With sharing enabled, `co claude` hosts a paired OIP Work Room. The
`co claude run` command runs one turn and does not host a Work Room.

Every command ends by naming the next one. Commands whose next step depends on
what they found print it themselves (`Read one with: co gmail read <#>`); every
other command gets a `Next: …` line on stderr after it returns, from one table
in the CLI, so stdout stays the command's data and the line still reaches a
pipe. A test fails when a registered command has no entry, and every tip's
command is checked against this register, so a tip never points at a command
that does not exist. `co --no-tips <command>` drops the line for one run and
`CO_TIPS=off` for every run; error text is never a tip and is never dropped.

### Project Commands

#### `co create [name]` - Create New Project

Creates a new directory with complete agent project.

**Basic usage:**
```bash
co create my-agent              # Interactive
co create my-agent --yes        # Skip prompts
co create my-agent -t browser    # Specify template
```

**Options:**
- `[name]` - Project name (creates directory)
- `--template, -t` - Template: `minimal` (default), `coder`, `browser`, `web-research`, `custom`
- `--key` - API key (auto-detects provider)
- `--description` - For custom templates
- `--yes, -y` - Skip all prompts

**Templates:**
- **minimal** - Basic agent with simple tools
- **coder** - Filesystem + shell access for coding tasks
- **browser** - Browser automation with Playwright
- **web-research** - Web scraping and research
- **custom** - AI-generated from description

**Examples:**
```bash
# Simple
co create my-agent

# With template
co create scraper -t browser

# Custom AI-generated
co create email-bot -t custom --description "Monitor Gmail and respond to urgent emails"

# Non-interactive
co create quick-agent --yes
```

**What it creates:**
```
my-agent/
├── agent.py                 # Main agent
├── .env                     # API keys (from ~/.co/keys.env)
├── .co/
│   ├── host.yaml            # Project config
│   ├── control-center/      # Editable full Web app
│   └── docs/                # Framework docs
├── co-vibecoding-principles-docs-contexts-all-in-one.md
└── .gitignore               # Safe defaults
```

---

#### `co init` - Global Setup

Without a path, `co init` creates or reuses the global identity and authenticates
into `~/.co/keys.env`. It does not create or modify project files, even inside
an existing project. Pass a directory explicitly for project setup.

```bash
co init --yes                 # Global setup only
co init ./ --yes              # This project's config, .env, and docs
co init /path/to/project      # Another existing project directory
```

`--key` explicitly saves a provider key globally in no-path mode; implicitly
loaded project or process keys are not copied there. Project-only `--template`,
`--description`, and `--force` require a path. See [init](init.md) for migration
and offline behavior.

#### `co init ./` - Add to Existing Directory

Adds ConnectOnion to existing project safely.

**Basic usage:**
```bash
cd my-existing-project
co init ./                      # Safe - preserves existing files
```

**What it does:**
- ✅ **Preserves** existing files and `.env`
- ✅ **Appends** only missing API keys
- ✅ **Updates** `.co/docs/` to latest
- ✅ **Adds once** `.co/control-center/` and never overwrites your website
- ✅ **Skips** existing files (like `agent.py`)

**Options:**
An explicit existing directory replaces `co create`'s new project name.
Templates are optional: omit `--template` for configuration only.

**Examples:**
```bash
# Add to existing project
cd my-django-app
co init ./

# With template
co init ./ --template co-ai

# Update docs only
co init ./  # Refreshes .co/docs/ to latest version
```

**Safe for existing projects:**
```bash
# Your existing .env
DATABASE_URL=postgres://localhost/mydb
SECRET_KEY=mysecret

# After co init ./ - preserved and appended
DATABASE_URL=postgres://localhost/mydb    # ← kept
SECRET_KEY=mysecret                        # ← kept

# ConnectOnion API Keys                    # ← appended
OPENAI_API_KEY=sk-proj-xxx                 # ← added
```

---

### Authentication & Account Commands

#### `co auth` - Authenticate for Managed Keys

One-time setup for managed LLM keys.

**Basic usage:**
```bash
co auth
```

**What it does:**
1. Signs message with your Ed25519 key
2. Authenticates with OpenOnion backend
3. Saves `OPENONION_API_KEY` to `~/.co/keys.env`
4. Activates your agent email

**Using managed keys:**
```python
from connectonion import llm_do

# Use co/ prefix
response = llm_do("Hello", model="co/gpt-5")
response = llm_do("Hello", model="co/claude-sonnet-4")
response = llm_do("Hello", model="co/gemini-3.6-flash")
```

**Available models:**
- Paid, once the account has credits (`PAID_MANAGED_MODELS`): `co/gpt-5`, `co/o4-mini`, `co/claude-sonnet-4`
- Free on every account (`FREE_MANAGED_MODELS`): `co/gemini-3.8-flash` (default), `co/llama` (free), `co/gemma` (free), `co/gemini-3.7-flash` (rollback), `co/gemini-3.6-flash`, `co/gemini-3.5-flash`, `co/gemini-2.5-pro`, `co/gemini-2.5-flash`

**Benefits:**
- Free credit for connecting an account: `co credit github`
- No separate API keys needed
- Unified billing
- Automatic rate limiting

**Example output:**
```bash
$ co auth

📂 Using global ConnectOnion keys (~/.co)
✓ Authenticated (Balance: $5.00)
✓ Saved to ~/.co/keys.env
✓ Saved to .env
```

---

#### `co credit <account>` - Free Credit for Connecting an Account

```bash
co credit github
co credit gmail
co credit outlook
```

Sign in once with each to add free credit to your balance. `co` prints the amount before you sign in,
and the page your browser ends on says whether it was added.

- Each GitHub, Gmail or Outlook account counts once, for one OpenOnion account.
- Gmail and Outlook mean personal addresses (gmail.com, outlook.com, hotmail.com, live.com, msn.com). With a work address, use GitHub.
- The sign-in only shows who you are. It cannot read mail or repositories, and your address and username are not kept.
- To connect Gmail or Outlook so your agent can use them, run `co auth google` or `co auth microsoft`.

---

#### `co email` - Send & Read Agent Email

Every agent gets its own address (e.g. `0x7a9f3b2c@mail.openonion.ai`),
activated by `co auth`. Manage it from the terminal.

**Basic usage:**
```bash
co email                                          # show inbox (default)
co email inbox --unread                           # only unread (alias: -u)
co email read 42                                  # read #42, preserve unread state
co email read 42 --mark-read                      # explicitly mark it read
co email send bob@example.com "Hi" "Body text"    # send (HTML auto-detected)
```

**Subcommands:**
- `co email` / `co email inbox` - list received email (`--last/-n`, `--unread/-u`, `--address/-a`)
- `co email read <#>` - print one message's body; add `--mark-read` to consume it
- `co email send <to> <subject> <message>` - send from your agent address
- `co email sent` - list sent email (`--last/-n`, `--to`)
- `co email sent read <#>` - print one sent message's body and status
- `co email name <name> [--buy]` - check or claim a readable address (e.g. `ellis@mail.openonion.ai`), paid from credits
- `co email upgrade <tier>` - raise your monthly send quota (`plus --keep-address` preserves an existing hosted address; `--domain`/`--alias` selects a new one), paid from credits

The same `send_email` / `get_emails` functions also work as agent tools, so
your agent can do everything `co email` does. See [email.md](email.md) for
details and current limitations.

---

#### `co handoff` - Hand a Task to Another Person's Agent (Experimental)

Hand the task you discussed with Codex or Claude Code to a colleague's coding
agent: decisions, rejected options and the discussion itself travel with it.

```bash
co handoff send corin "the login task"          # preview from this session; nothing sent
co handoff send corin --draft <id> --yes        # send: the mail is one prompt to paste into Codex
co handoff status <id>                        # accepted? questions?
co handoff accept <code>                      # recipient's agent runs this from the prompt
```

See [handoff.md](handoff.md).

---

#### `co grokbot`, `co muse`, `co cue`, `co dots`, `co report` - Give a Personal Agent a Task (Experimental)

Send a task to Grok Bot, Muse, Cue or a dot. The agent reports back to yours with `co report`.

```bash
co grokbot send "Summarise today's open PRs"    # by mail, or your routine's webhook
co handoff status <id> --wait                   # the report, when it comes
```

See [personal-agents.md](personal-agents.md).

---

#### `co approvals` - What Your Agent Did, for Whom

Every tool call in a turn, every network EXEC, every Remote Browser request and
every trust-list change is one line in `.co/approvals.jsonl`. The agent's own
write tools cannot edit it.

```bash
co approvals                       # the newest 50 entries
co approvals --who 0x3f5a...c9e1   # one requester: also email or provider:sender
co approvals --json                # for scripts
```

See [approvals.md](approvals.md).

---

#### `co sms` - Pair & Read Encrypted SMS

```bash
co sms pair
co sms inbox --pending
co sms devices
```

Pair an OpenOnion Messages Android phone with an Agent-signed QR and explicit
six-digit device-key comparison. SMS is decrypted inside the current Agent
process; server storage remains ciphertext-only. See [sms.md](sms.md).

---

#### `co telegram` - Your Telegram Bot as a Directory of Files

```bash
co telegram send 123456789 "The deployment needs attention"
co telegram send @my_channel "Version 1.7 is ready for review"
co telegram listen                       # long poll; every message → ~/.co/inbox/telegram/
co telegram receive                      # next message as one JSON line
echo "on it" | co telegram reply -100123.55
```

Uses your own BotFather token from `TELEGRAM_BOT_TOKEN`; no OpenOnion credits
are involved. `send` is unchanged; the inbox verbs are the same as
`co feishu`'s. The same `send_telegram` function is available as an agent tool.
See [telegram.md](telegram.md) for setup, credential handling, and errors.

#### `co feishu` / `co lark` - A Feishu Bot as a Directory of Files

```bash
co feishu listen                      # hold the connection; every message → ~/.co/inbox/feishu/
co feishu receive                     # next message as one JSON line
echo "done" | co feishu reply om_9f8e # back to where it was asked
co feishu reply 21dcf "done"         # the end of a long id is enough (every inbox)
co feishu consume -- claude -p          # one command per message, stdout is the reply
co ai                                 # your own agent answers the channels in ~/.co/host.yaml
```

Uses your own self-built Feishu application over the official long connection:
no public address, no OpenOnion credential, nothing billed. Anything that can
read a file can consume the directory. See [feishu.md](feishu.md).

#### `co whatsapp` - A WhatsApp Number as a Directory of Files

```bash
pip install 'connectonion[whatsapp]'
brew install libmagic                  # also needed; apt install libmagic1 on Debian/Ubuntu
co whatsapp listen                     # scan the QR once; every message → ~/.co/inbox/whatsapp/
echo "on it" | co whatsapp reply 3EB0A1
co whatsapp lookup +61412345678       # on WhatsApp? who? sends nothing
co whatsapp contacts add +61412345678 --name "Alex Example"   # then: co whatsapp send "Alex Example" "Hi"
co whatsapp group ls --search acme     # the groups this number is in; send to one by its name
co whatsapp send "Acme onboarding" "Can you check?" --mention 61411111111   # notifies them
co whatsapp listen --transcribe       # voice notes arrive as text (each one costs credits)
```

The same nine verbs, against a linked companion device — which is the only way
to answer in a group a person created, since the official Cloud API has no
endpoint for joining one. Use a number you have dedicated to this: a linked
device sees every chat the number is in, and automating the consumer client is
against WhatsApp's terms. See [whatsapp.md](whatsapp.md).

#### `co discord` - A Discord Bot as a Directory of Files

```bash
co discord listen                      # Gateway connection; every message → ~/.co/inbox/discord/
co discord receive                     # next message as one JSON line
echo "on it" | co discord reply 123456789012345678
co discord consume -- claude -p
```

The same verbs, over an outbound Gateway WebSocket: no public endpoint, no
OpenOnion credential. Your own bot's token lives in `~/.co/keys.env` as
`DISCORD_BOT_TOKEN`, and the Message Content intent must be on.
Experimental: `co discord link --yes` makes the same verbs act as your own
account (DMs and group DMs only). That is against Discord's terms and can get
the account limited or terminated, so try a throwaway account first. See
[discord.md](discord.md).

#### `co slack` - A Slack App as a Directory of Files (Experimental)

```bash
co slack listen                        # Socket Mode connection; every message → ~/.co/inbox/slack/
co slack receive                       # next message as one JSON line
echo "on it" | co slack reply C0123456789:1727500000.123456
co slack consume -- claude -p
```

Experimental, like `co discord`: the same verbs, over Slack's Socket Mode, an
outbound WebSocket, so no public URL and no port. Your own app's two tokens live
in `~/.co/keys.env` as `SLACK_APP_TOKEN` (`xapp-`) and `SLACK_BOT_TOKEN`
(`xoxb-`). See [slack.md](slack.md).

#### `co github` - GitHub Activity as a Read-Only Inbox (Experimental)

```bash
gh auth login                                   # once; co uses gh's own login
co github watch openonion/connectonion          # name the repository to follow
co github receive -t 60                         # next issue, PR, comment or review as one JSON line
co github consume --once ./route-event.sh       # your program gets the JSON; its output stays local
co github issues openonion/connectonion         # quick read, gh's --json passed through
```

Never writes to GitHub: no send, reply, edit, delete or react, and `consume`
keeps your command's output on this machine. Experimental; for
problems, write to aaron@openonion.ai or open https://github.com/openonion/connectonion/issues.
See [github.md](github.md).

#### `co imessage` - iMessage on a Mac as a Directory of Files (Experimental)

```bash
co imessage recent                     # your chats on this Mac, newest first
co imessage read +61412345678          # one chat's newest messages
co imessage search "invoice"           # every chat on this Mac
co imessage check                      # macOS, Full Disk Access, Messages signed in
co imessage listen                     # poll ~/Library/Messages/chat.db; every message → ~/.co/inbox/imessage/
co imessage receive                    # next message as one JSON line
echo "on it" | co imessage reply 8F1C2A3B-4D5E-4F60-9A7B-1C2D3E4F5A6B
```

Experimental and macOS only: the same verbs, reading the local Messages
database read-only and sending through the Messages app as your own Apple ID.
Needs Full Disk Access for the app `co` runs in. See [imessage.md](imessage.md).

---

#### `co gmail` - Send & Read Gmail

Your personal Gmail account from the terminal, via the Gmail API. Requires
`co auth google` once (Gmail scopes; saved as `GOOGLE_*` in `.env` /
`~/.co/keys.env`).

**Basic usage:**
```bash
co gmail                                            # inbox (10 most recent)
co gmail inbox -n 25 -u                             # last 25, unread only
co gmail read 3                                     # read #3, preserve unread state
co gmail read 3 --mark-read                         # explicitly mark it read
co gmail send bob@example.com "Hi" "Body text"      # send now
co gmail search "from:alice@example.com is:unread"  # full Gmail query syntax
#### [`co gsc` — Google Search Console](gsc.md)

List properties with `co gsc sites`, report search traffic, inspect an indexed URL,
and manage sitemaps. This group uses separate Google Application Default Credentials.

#### `co gdrive` - Google Drive Files

Your Drive from the terminal. Requires `co auth google` once (Drive scope;
saved as `GOOGLE_*` in `.env` / `~/.co/keys.env`).

**Basic usage:**
```bash
co gdrive                             # 20 most recently modified files
co gdrive search report                # find by name (word prefixes)
co gdrive get 3 --listing <listing-id> --to ~/Downloads       # download #3 from the listing
co gdrive put report.pdf               # upload
```

**Subcommands:**

- `co gmail` / `co gmail inbox` - list recent emails (`--last/-n`, `--unread/-u`)
- `co gmail read <#>` - show one email with its Cc and attachment names; `--thread` shows the whole conversation, `--mark-read` consumes it
- `co gmail reply <#> <message>` - threaded reply (`-` reads stdin); `--draft` saves it unsent, `--at +2h` sends it later
- `co gmail forward <#> <to> [message]` - forward with every attachment, with `--cc`, `--bcc`, `--attach` and `--draft`
- `co gmail send <to> <subject> <message>` - send, with `--cc` and `--bcc`; `--draft` saves it unsent, `--at +2h` sends it later
- `co gmail sent` - list recently sent emails
- `co gmail search <query>` - search with Gmail query syntax
- `co gmail label create|rename|delete` - make, rename or delete a label; deleting one keeps its mail
- `co gmail move <#> --to <label>` - file a message under a label; `--to inbox` brings it back, also from the trash
- `co gmail trash <#>` - move a message to the trash (recoverable for 30 days)
- `co gmail contact add <name> <email>` - save a Google contact (an address already saved is left as it is)
- `co gmail contact list` - list saved contacts (`--last/-n`, `--json`)
- `co gmail contact search <query>` - find contacts by name or email, saved ones first, then people you wrote to

The CLI wraps the same `Gmail` tool your agents use. See
[gmail.md](gmail.md) for details.
- `co gdrive` / `co gdrive list` - recent files (`--last/-n`)
- `co gdrive search <query>` - find by file name
- `co gdrive info <full-file-id> --json` - read-only metadata and export format
- `co gdrive get <#>` - download (`--to`); Docs/Sheets/Slides are exported to md/csv/pdf
- `co gdrive put <path>` - upload (`--name`, `--in <folder-id>`)
- `co gdrive rm <#>` - move to trash (recoverable)
- `co gdrive list --all` - every file, filtered by `--type`, `--in <folder-id>`, `--mine`; `--json` carries md5/sha256
- `co gdrive verify <files...>` - is each local file already on Drive, byte for byte (read-only)
- `co gdrive share <id> <email>` / `co gdrive access <id>` - give one person access / list who has it

See [gdrive.md](gdrive.md) for details.

#### `co gsheet` - Google Sheets Row by Row

Uses the `co gdrive` sign-in. Rows are keyed by the header row, so a write
changes only the cells it names:

```bash
co gsheet list                                          # Sheets you can open
co gsheet read "Video tracker" --where status=filming   # JSON rows, each with its _row
co gsheet append <sheet-id> --row '{"topic":"Teaser","status":"to film"}'
co gsheet update <sheet-id> --row 7 --set status=published
```

See [gsheet.md](gsheet.md) for details.

#### Google Calendar and YouTube

The Google-only 1.8.3 candidate adds `co gcalendar` and `co youtube` alongside
Gmail and Drive. Default `co auth google` requests all four supported services;
tokens and granted scopes remain local. See [Google auth](../integrations/google.md).

- [co gcalendar](gcalendar.md): list/read events, find free slots, preview and confirm Calendar writes and Meet creation.
- [co youtube](youtube.md): read channels/videos and preview or confirm uploads and metadata updates.

#### `co tiktok` - TikTok post plans (preview)

- [co tiktok](tiktok.md): seal a local post plan and read login evidence from your own `co browser` tab. Upload and publish are not implemented; `--confirm` refuses to submit.

---

#### `co syno` - Synology NAS

Verified profiles, source-labeled inspections, ordinary file operations and
explicit sharing-link controls. All twenty core leaves support `--json`,
`--nas`, `--non-interactive` and `--timeout`.

```bash
co syno login --name home --url https://nas.example:5001 --username alice
co syno status --json
co syno ls /home/docs --json
co syno search invoice --in /home/docs --json
co syno download /home/docs/report.pdf --to ./Downloads/
co syno upload ./report.pdf /home/docs
co syno share list --json
```

Legacy env-only NAS credentials require verified login. Numeric migration
references require the exact `--listing` ID; downloads and uploads never
overwrite by default. Optional monitoring requires explicit SNMPv3/SSH setup.
Real NAS acceptance is pending. See [synology.md](synology.md) for the complete
command inventory, adapter sources and migration behavior.

---

#### `co mcp` - the MCP servers Codex already has (Experimental)

Call the connectors and MCP servers you enabled in Codex (Gmail, Calendar,
GitHub, your own) straight from the terminal: no second login, no model turn.
Read-only tools run at once; others preview until `--yes`.

```bash
co mcp ls
co mcp tools codex_apps
co mcp call codex_apps gmail.search_emails '{"query": "newer_than:7d"}'
```

See [mcp.md](mcp.md).

---

#### `co linear` - Linear issues

Your Linear issues with a personal API key: list, read, search, and create,
update or comment with a preview first. Issues are `ENG-123`; team, state,
label and assignee names are looked up for you.

```bash
co env set LINEAR_API_KEY lin_api_... --secret
co linear issues --mine
co linear create "Login redirect loops" --team ENG --label bug --yes
co linear update ENG-123 --state Done --yes
```

See [linear.md](linear.md).

---

#### `co asana` - Asana tasks

Your Asana projects, tasks and their comments with a personal access token;
move a due date, mark a task done or open, or comment, with a preview first.
Rows from the last list stand in for long IDs for 15 minutes.

```bash
co auth asana        # or: co env set ASANA_ACCESS_TOKEN <pat> --secret
co asana projects
co asana tasks 1 --assignee me --due-to 2026-11-09
co asana update 1209876543210987 --due-on 2026-11-14 --yes
```

See [asana.md](asana.md).

---

#### `co notion` - Notion pages and databases

Read the Notion pages and databases your key can read (an internal connection:
the pages given to it): list them, search titles, read a page with its completeness, and query a
database by its real columns. `changes` and `show --json` let REM read what changed. Writes
(`create`, `append`, `replace`, `add`, `update`) print a preview and change Notion only with `--yes`.

```bash
co auth notion
co notion check
co notion pages
co notion db <database-link> --where "Status=In progress"
co notion changes --since 2026-12-18T00:00:00Z --json
co notion append <page-link> "Notes from today" --yes
co notion replace <page-link> --old "Due Friday" --new "Due Monday"
co notion update <row-link> --add "Owner=Ann Lee"
co notion comment <page-link> "Done"
co notion trash <page-link>        # to Notion's Trash; co notion restore brings it back
```

See [notion.md](notion.md).

---

#### `co onenote` - Browse OneNote by number

After `co auth microsoft`, run `co onenote ls` to see numbered sections,
`co onenote pages 2` to see numbered pages in section 2, and
`co onenote read 1` to read page 1. Bare `co onenote` shows recent pages.
`co onenote search "week 5"` finds pages by title and
`co onenote append "Week 5" "One more result."` adds to the end of one.
The row list lasts 15 minutes; page and section IDs remain available for
scripts through `co onenote ls --ids` and `co onenote pages --ids`. For REM,
`co onenote changes --since <ISO> --section <id> --json` and
`co onenote show <id> --section <id> --json` read one section live. See
[onenote.md](onenote.md) for creation, listing and source rules.

---

#### `co onedrive` - Your own OneDrive, and a folder someone shared with you by link

- `co onedrive ls [path]` / `co onedrive search <words>` - list a folder / find files by name and content (`--json`)
- `co onedrive get <path>` / `co onedrive put <file> --in <path>` - download / upload (`--replace` for a taken name)
- `co onedrive mkdir <path>` - create a folder
- `co onedrive mv <path>` - move (`--to <folder>`), rename (`--name`), or both
- `co onedrive rm <path>` - move to the recycle bin (recoverable)

The commands that change your OneDrive need `co auth microsoft --excel` once.

After `co auth microsoft`, `co onedrive put signed-letter.pdf --to <share-link>`
uploads into a OneDrive or SharePoint folder shared by link. `co onedrive ls
<share-link>` lists it and `co onedrive get <share-link> <name>` downloads a file.
A personal Microsoft account is enough when the link grants access. See
[onedrive.md](onedrive.md).

---

#### `co teams` - Microsoft Teams chats and joined teams

With a work or school `co auth microsoft` sign-in, run `co teams` (`co teams chats`)
to see numbered 1:1, group and meeting chats with `[UNREAD]` markers,
`co teams read 1` to read chat 1 as plain text in chronological order, and
`co teams send 1 "On my way"` to preview a reply (`--yes` sends it). `co teams teams`
and `co teams channels 1` list joined teams and their channels. Personal
Microsoft accounts are refused up front. See [teams.md](teams.md) for scope
checks and Microsoft Graph limits.

---

#### `co obsidian` - Browse local Obsidian notes

Run `co obsidian` to list registered vaults and `co obsidian ls --vault 1` to
see the folders in the first vault. Choose a folder with `--folder`, then
list, read or search its Markdown notes. `create`, `append` and `replace` preview changes;
writing requires `--yes --expect` from that preview. See the [Obsidian command guide](obsidian.md)
for examples.

---

#### `co outlook` - Manage Outlook Email & Contacts

Your personal Outlook account from the terminal, via Microsoft Graph.
Requires `co auth microsoft` once (Mail/Contacts scopes; saved as `MICROSOFT_*` in
`.env` / `~/.co/keys.env`).

**Basic usage:**
```bash
co outlook                                            # show inbox (default)
co outlook inbox -n 25 -u                             # last 25, unread only
co outlook read 3 --listing <listing-id>              # read #3, preserve unread state
co outlook read 3 --listing <listing-id> --mark-read  # explicitly mark it read
co outlook send bob@example.com "Hi" "Body text"      # send now
co outlook send bob@example.com "Hi" - < body.txt     # body from stdin
co outlook contact add "Nadia Marsh" marsh@example.com  # save contact
co outlook contact search nadia                       # find by name/email
```

**Subcommands:**
- `co outlook` / `co outlook inbox` - numbered inbox table (`--last/-n`, `--unread/-u`)
- `co outlook read <#> --thread` - the whole conversation, oldest first
- `co outlook attachments <#>` - names, sizes and types of what is attached
- `co outlook read <#> --listing <listing-id>` - print one message's body; add `--mark-read` to consume it. Numbers need the token their listing printed (15 minutes, same account); full message IDs need none
- `co outlook mark <#> --read|--unread`, `archive <#>`, `move <#> --to FOLDER`, `trash <#>` - organise your own mail; `trash` moves to Deleted Items and `move <message-id> --to inbox` brings it back
- `co outlook folder create PATH`, `folder rename PATH NEW_NAME`, `folder delete PATH` - mail folders, by the paths `co outlook folders` prints
- `co outlook send <to> <subject> <message>` - send, with `--cc`, `--bcc`, repeatable `--attach FILE` (25MB in total), and `--at` to schedule (`+30m`, `+2h`, or UTC ISO time — Exchange holds delivery)
- `co outlook forward <#> <to> [message]` - forward with every attachment, with `--cc`, `--bcc`, `--attach` and `--draft`
- `co outlook sent` - list recently sent emails
- `co outlook search <query>` - search sender, subject and body (`--last/-n`, `--folder PATH`, `--unread/-u`, `--json`)
- `co outlook contact add <name> <email>` - save a contact
- `co outlook contact list` - list saved contacts (`--last/-n`)
- `co outlook contact search <query>` - find contacts by name or email

The CLI wraps the same `Outlook` tool your agents use. See
[outlook.md](outlook.md) for details.

---

#### `co env` - See, Set and Repair the Selected Env File

Works on global `~/.co/keys.env`, or on the file chosen with `co --env-file PATH`.

```bash
co env                              # every setting, secrets masked, with its source
co env get MODEL                    # one value, bare, for $(...)
co env set OPENAI_API_KEY sk-...    # save one setting (creates the file if needed)
co env unset OPENAI_API_KEY         # remove one setting
co env path                         # the selected file's path
co --env-file ./project.env env     # the same on a project file
```

- Secrets (`*KEY*`, `*TOKEN*`, `*SECRET*`, …) are masked; `co env show --reveal` prints them.
- `GOOGLE_*` / `MICROSOFT_*` account fields are refused by `set` and removed as a whole record by `unset`; use `co auth google` / `co auth microsoft` to connect an account.
- `AGENT_CONFIG_PATH` cannot live in the file it selects; `export` it in your shell.
- When the file has a broken line, every other `co` command exits 2 and says `Next: co env`; `co env` names the line to fix (never its contents).

Full reference: [env.md](env.md).

### `co schedule` — the agent's recurring work

A hosted agent runs the entries in `.co/schedule.yaml` on its own clock.
`co schedule` lists them with next and last run, `co schedule check`
validates the file, and `co schedule run|pause|resume <name>` control one
entry without editing the file. `co schedule machine [--grep TEXT]` lists
everything that runs by itself on this computer, co's or not, and how to stop
it. Full reference: [schedule.md](schedule.md).

### `co project`: where a project stands, and what changed

Experimental. An agent runs `co project show` before it starts, looks up earlier decisions with
`co project find`, and records what it did with `co project update < update.json`. `co project share` lets someone else
read a project, once the owner or their policies say yes.
Full reference: [project.md](project.md).

#### `co status` - Check Credentials and Account

Shows redacted provider credential availability and source paths, followed by your
managed-keys balance and usage. Credential values are hidden by
default and shown in full only when you explicitly pass `--reveal`.

**Basic usage:**
```bash
co status
co status --reveal  # intentionally print full provider credential values
```

**Example output:**
```bash
$ co status

Credential Sources
┏━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Provider   ┃ Credential        ┃ Status                  ┃ Source              ┃
┡━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ Gemini     │ GEMINI_API_KEY    │ discovered · not loaded │ <project>/.env      │
│ OpenAI     │ OPENAI_API_KEY    │ configured              │ process environment │
└────────────┴───────────────────┴─────────────────────────┴─────────────────────┘

ConnectOnion Account Status
============================

Address:  0x7a9f3b2c8d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a
Email:    0x7a9f3b2c@mail.openonion.ai
Balance:  $5.00

Agents on your servers: co server ls
```

**When to use:**
- See which supported provider credentials are configured or discovered
- Find a credential's privacy-safe source path without exposing its value
- Diagnose credentials that exist in `.env` but are not loaded
- Intentionally inspect full values with `co status --reveal` (avoid shared terminals,
  logs, recordings, and screenshots)
- Check remaining credits
- Verify authentication
- See account details

**At a zero balance** `co status` ends with the free ways to keep going:

```
⚠️  No credits left. Add credits at https://o.openonion.ai/purchase
   Or keep going for free:
   • model="co/gemma"            Google's free Gemma on ConnectOnion's GPU (no credits needed)
   • model="ollama/<model>"      a model on your own machine, e.g. ollama/llama3.2
```

---

#### `co reset` - Reset Account

**⚠️ WARNING**: Destructive operation. Deletes all data and creates new account.

**Basic usage:**
```bash
co reset
```

It acts on the identity the other commands use: `~/.co`, or the folder
`AGENT_CONFIG_PATH` names. The warning prints that folder before you confirm.

**What it does:**
- Deletes your account data
- Clears balance and usage history
- Creates new account with new keys
- Generates new address and email

**When to use:**
- Starting completely fresh
- Testing account creation
- Removing old identity

**Example:**
```bash
$ co reset

⚠️  WARNING: This will delete ALL your data
Including:
  - Account balance
  - Usage history
  - Current identity

Continue? (y/N): y

✓ Account reset
✓ New identity created
✓ New address: 0x9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a1b0
```

---

### Utility Commands

#### `co doctor` - Diagnose Issues

Comprehensive diagnostics for your ConnectOnion installation.

**Basic usage:**
```bash
co doctor
```

**What it checks:**
- **System Info**
  - ConnectOnion version
  - Python version and path
  - Virtual environment status
  - Command location (`co` in PATH)
  - Local network access, on a Mac: whether macOS lets `co` reach devices such as a NAS
  - Package installation path

- **Configuration**
  - Config files (`.co/host.yaml`)
  - Keys directory (`.co/keys/`)
  - API keys in `.env` files
  - Agent identity

- **Connectivity**
  - Backend reachability
  - Authentication status
  - Network connectivity

**Example output:**
```bash
$ co doctor

🔍 ConnectOnion Diagnostics

┌─ System ─────────────────────────────────┐
│ Version        ✓ 1.2.1                   │
│ Python         ✓ 3.11.5                  │
│ Python Path    /usr/local/bin/python3    │
│ Environment    ✓ Virtual environment     │
│ Venv Path      /Users/you/venv           │
│ Command        ✓ /Users/you/venv/bin/co  │
│ Package        /Users/you/venv/lib/...   │
└──────────────────────────────────────────┘

┌─ Configuration ──────────────────────────┐
│ Config         ✓ .co/host.yaml           │
│ Keys           ✓ .co/keys/agent.key      │
│ API Key        ✓ Found in environment    │
│ Key Preview    sk-proj-abc123...         │
└──────────────────────────────────────────┘

┌─ Connectivity ───────────────────────────┐
│ Backend        ✓ https://oo.openonion.ai │
│ Authentication ✓ Valid credentials       │
└──────────────────────────────────────────┘

✓ Diagnostics complete — nothing wrong
```

The closing "run 'co auth'" line appears only when this machine is not
authenticated. A `Command` row in yellow means the `co` on your PATH reports
a different version from the package being diagnosed — the `co` you type runs
other code — and the last line then reads `⚠ Diagnostics complete — nothing
broken, 1 warning` and names it (exit 0). A `Command` row with `✗` means that
`co` does not run at all (it crashed on `--version`): a problem, exit 1. A
`Model` row saying "not set" only means neither `MODEL` nor host.yaml names
one, so `Agent()` uses the default. Skills that share one finding are one row
with a count.

**When to use:**
- Installation issues
- Command not found
- API key problems
- Authentication failures
- General troubleshooting

**Common issues it detects:**
- Missing `co` command in PATH, or a `co` on PATH from another version
- Python version incompatibility
- Missing API keys
- Invalid authentication
- Network connectivity problems
- Incorrect file permissions

---

#### `co search` / `co fetch` - Search the Web and Read a Page

```bash
co search "python json module"              # Google via credits; free DuckDuckGo when out
co search "python json module" --engine ddg # free, no key
co fetch https://example.com/page           # the page as Markdown
```

The same tools `co ai` carries. See [search.md](search.md).

---

#### `co copy <name>` - Copy Built-In Tools, Plugins, Skills & Prompts

Copy built-in tools, plugins, prompt templates, trust policies, TUI components, and bundled skills to your project for customization.

**Basic usage:**
```bash
co copy --list              # See available items
co copy Gmail               # Copy to ./tools/
co copy re_act              # Copy to ./plugins/
co copy ship-feature        # Copy to ./.co/skills/
```

**Options:**
- `--list, -l` - List available tools, plugins, skills, prompts, trust policies, and TUI components
- `--path, -p` - Custom destination path
- `--force, -f` - Overwrite existing files

**Examples:**
```bash
# Copy a tool
co copy Gmail
# Creates: ./tools/gmail.py

# Copy a plugin
co copy re_act
# Creates: ./plugins/re_act.py

# Copy a bundled skill
co copy ship-feature
# Creates: ./.co/skills/ship-feature/SKILL.md

# Copy multiple items
co copy Gmail Shell memory

# Custom destination
co copy Gmail --path ./my_tools/
```

**After copying:**
```python
# Before (from package)
from connectonion import Gmail

# After (from your copy)
from tools.gmail import Gmail  # Now customize it!
```

See [copy documentation](copy.md) for full details.

---

#### `co setup` - Global Identity & Skill Library

One command to set up everything in `~/.co/` needed to publish an agent: keypair, `agent.json` profile, and a populated skill library.

**Basic usage:**
```bash
co setup --name my-alias --bio "Concise one-liner"
```

**What it does:**
1. Bootstraps identity (`~/.co/keys/agent.key`) if missing
2. Writes `~/.co/agent.json` with signing address, alias, bio, and skill metadata
3. Runs `co skills discover && co skills copy --all && co skills manifest` → populates `~/.co/skills/` and updates `agent.json.skills`
4. Reports auth status

**No separate bundle directory** — `~/.co/` itself is what `oo-publish` reads at publish time.

**Options:**
- `--name, -n` - Alias for `agent.json` (default `$USER`)
- `--bio, -b` - One-line bio
- `--force, -f` - Overwrite existing `agent.json` (backs up to `.bak`)
- `--no-skills` - Skip the library refresh

See [setup documentation](setup.md) for full details.

---

#### `co skills` - Discover & Import Skills

Scan skill files across Claude Code, Codex, Cursor, Kiro, project `.co/skills/`, and user `~/.co/skills/`, then import selected skills into `~/.co/skills/`.

**Basic usage:**
```bash
co skills discover           # Scan all known agent skill directories
co skills copy ship-feature  # Import into ~/.co/skills/
co skills copy --all         # Import every discovered skill
co skills manifest          # Merge {name, description, publish: false}[] into ~/.co/agent.json
co skills list               # Show what's installed
```

**Options for discover:**
- `--no-save` - Don't write `~/.co/skills/index.json`
- `--json` - Print index as JSON
- `--include-namespaced` - Include plugin-namespaced skills (default filtered)

**Options for copy:**
- `--all, -a` - Copy every discovered skill (dedupe by source priority)
- `--source, -s` - Pick a source: `claude`, `codex`, `cursor`, `kiro`, `co-user`, `co-project`
- `--force, -f` - Overwrite existing skill(s)

**Sources scanned:** `./.co/skills/`, `~/.co/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, `~/.cursor/rules/`, `~/.kiro/steering/`

`co ai` loads `.co/skills/` and `~/.co/skills/` automatically. The runtime `skills` plugin also checks Claude skill directories directly, but `co skills copy` gives publishing one normalized library under `~/.co/skills/`.

See [skills documentation](skills.md) for full details. `co skills` manages
skills; it does not author or test them — for that, see the next section.

---

#### `co benchmark` / `co eval run` - Build a Skill Against a Standard

Write at least five cases before the skill, run the real Agent on them, edit
only the skill, and rerun the identical benchmark:

```bash
co benchmark check reimbursement        # .co/benchmarks/reimbursement.yaml; never runs an Agent
co eval run reimbursement --agent agent.py --skill reimbursement --runs 1
co eval report reimbursement --latest   # case by case, and what changed since the run before
```

Every expectation is PASS, FAIL or UNVERIFIED with its evidence; a forbidden
outcome that happened is a hard FAIL, a skill that did not run fails the case,
and an outside effect the Agent only claimed stays UNVERIFIED. The older
`co eval [name]` over `.co/evals/*.yaml` works unchanged. See
[benchmark.md](benchmark.md).

---

#### `co sub` - Subscribe to & Sync Published Agents

Follow another agent's `0x` address, mirror their published skills into `~/.co/subs/<alias>/`, and fan them out into every coding agent you use (Claude Code, Codex, OpenClaw, Cursor, Kiro). `co sub` is the **sync verb** — record-and-pull are the same operation.

**Basic usage:**
```bash
co sub sync 0xcd92510bb6cc090374ecc345ef8c19b9d3797624fd1fbf7e078a9372fc31bdc1   # sync one (first subscribe or refresh)
co sub                       # sync ALL subscribed publishers
co sub list                  # local view, no relay
co sub remove changxing      # unsubscribe (by alias or address)
```

**What `co sub sync <addr>` does:**
1. `GET /api/agents/<addr>/profile` → write `~/.co/subs/<alias>/agent.json`
2. Pull each `SKILL.md` body → `~/.co/subs/<alias>/skills/<name>/`
3. Append `<address> <alias>` to `~/.co/subscriptions.txt` (deduped)
4. Symlink/copy into every detected `~/.<tool>/` directory

**`co sub` (no subcommand)** walks every entry in `subscriptions.txt` and re-syncs each in order. Stops at the first failure (fail-fast — re-run after fixing).

**Address-only by design** — aliases are mutable and hijackable, so first-time subscriptions require a `0x` address. Once pinned in `subscriptions.txt`, the alias works as a shorthand for refresh and remove.

**Subscriptions file:** `~/.co/subscriptions.txt` (plain text, same shape as `contacts.txt` / `whitelist.txt`).

See [sub documentation](sub.md) for the full fan-out behavior and v1 limitations.

---

#### `co proxy <command>` - Share This Computer's Connection

A browser on a server reaches the internet from a data-centre address. Lend
yours and its traffic arrives from here instead. See [proxy.md](proxy.md).

```bash
co proxy share to 0xHOST     # lend your connection to one agent
co proxy status              # what is shared right now
co proxy stop 0xHOST         # stop lending
```

Then: `co remote-browser 0xHOST start --proxy shared`.

The share applies the same destination policy as the host's own egress gateway,
so a remote agent gets an outbound path to the public web and **not** your
router, your NAS, or anything else on your LAN.

---

#### `co browser <command>` - Browser Automation

Drive one persistent browser from the shell. Call a browser function directly, or give a quoted task to the AI agent. State persists between commands until you `close`. See [browser.md](browser.md).

Every page command needs `-t <tab>`; open the tab once with `--who` and `--for` (both required). A page command without `-t` stops with exit 2 and prints the command that opens a tab.

**Direct function calls:**
```bash
co browser tab open dev --who me --for "check the app"   # your tab for this task
co browser -t dev go_to localhost:3000       # navigate
co browser -t dev take_screenshot shot.png   # screenshot
co browser -t dev get_current_url            # print current URL
co browser -t dev get_links_from_page        # one link per line (pipeable)
co browser tab close dev                     # release your tab
co browser close                             # close browser, stop daemon
```

**Natural language (AI agent on the same browser):**
```bash
co browser -t dev "click the login button and open the dashboard"
```

**Scripting (clean stdout, exit codes):**
```bash
co browser tab open ci --who ci --for "check the deploy"
url=$(co browser -t ci get_current_url)
co browser -t ci get_links_from_page | grep github
co browser --headless -t ci go_to "$DEPLOY_URL"   # --headless for CI
```

**When to use:**
- Scripting exact browser steps (direct calls)
- Letting the agent handle a quoted task (`co browser -t <tab> "<instruction>"`)
- Visual verification and debugging

---

#### `co send <address> <path>...` - Send Files to Another Agent

Files, and folders as the files inside them, to another agent's running Host.
They arrive byte for byte and are checked against their sha256; an interrupted
send continues from where it stopped. Only the receiver's contacts may send.
When the receiver cannot be reached directly, a file of up to 10 MB waits on the
server for 7 days, encrypted to the receiver. `co receive` takes what is waiting
and lists what arrived. See [send.md](send.md).

```bash
co send 0x1e85... ./C2350.MP4        # one file, any size
co send 0x1e85... ./footage/         # a folder
co receive                           # on the receiving machine
```

---

#### `co call <address> <command>` - Run a Command on a Remote Agent

The **remote twin of `co browser`**: run one command on a remote agent and print
the result — no LLM, no session. What `co browser -t shot take_screenshot` does locally,
`co call <address> co browser -t shot take_screenshot` does on a remote agent. See
[call.md](call.md).

```bash
co call 0x3d40... co status                                   # run co status remotely
co call 0x3d40... co browser tab open shot --who me --for "screenshot"   # a tab on its browser
co call 0x3d40... co browser -t shot go_to https://example.com        # drive its browser
co call --out shot.png 0x3d40... co browser -t shot take_screenshot   # save its screenshot
co call 0x3d40... uptime                                      # any whitelisted command
```

Everything after the address runs on the remote, gated by **that agent's**
`.co/host.yaml` whitelist (`co ...` and read-only commands allowed by default).
Options (`--out`, `--timeout`, `--relay`) go before the address; clean stdout and
standard exit codes (`0` ok · `1` failure · `2` usage) make it script- and
agent-friendly.

**When to use:**
- An agent driving another agent with an exact command
- Remote-control browser steps from the shell
- Scripting remote actions (vs. `connect().input()` for LLM-driven tasks)

---

## Global Configuration

### The `~/.co/` Directory

On first use, ConnectOnion creates global configuration:

```
~/.co/
├── keys.env             # Shared API keys and identity
├── keys/                # Master Ed25519 keypair
│   ├── agent.key        # Private key (NEVER share)
│   ├── agent.pub        # Public key
│   └── recovery.txt     # 12-word recovery phrase
└── logs/                # CLI activity logs
```

**Your Global Identity:**
- **Address**: Hex-encoded Ed25519 public key (`0x7a9f3b2c...`)
- **Email**: Derived address (`0x7a9f3b2c@mail.openonion.ai`)
- **Keys**: For authentication and signing

All projects share this identity by default (like using same email for all repos).

---

## API Key Management

### Auto-Detection

The CLI automatically detects providers:

| Provider | Format | Example | Env Variable |
|----------|--------|---------|--------------|
| OpenAI | `sk-...` / `sk-proj-...` | `sk-proj-abc123...` | `OPENAI_API_KEY` |
| Anthropic | `sk-ant-...` | `sk-ant-api03-xyz...` | `ANTHROPIC_API_KEY` |
| Google | `AIza...` | `AIzaSyAbc123...` | `GEMINI_API_KEY` |
| Groq | `gsk_...` | `gsk_abc123...` | `GROQ_API_KEY` |
| OpenOnion | JWT token | `eyJhbGciOiJ...` | `OPENONION_API_KEY` |

### Priority Order

For runtime environment loading, the first source defining a variable wins:

1. Existing process environment (shell, container, or service configuration)
2. The project's `.env`
3. `~/.co/keys.env` (global fallback)

The project is the nearest directory containing `.co/`, bounded by the current
Git repository and home directory. Running `co` from `project/src/` loads
`project/.env`, not `project/src/.env`; Python imports use the same rule.
Outside a project, `.env` in the current directory is still supported. Loading
never searches across another repository or treats `~/.co` as a parent project.

Gmail, Outlook, GDrive, and Synology CLI loaders use this same boundary. A
subdirectory `.env` cannot add missing values behind the project's back.
Explicit API-key arguments remain caller-controlled; setup commands can prompt
for missing credentials. No existing environment value is overwritten.

Use `co status` or `co doctor` for redacted credential diagnostics. Set
`CO_DEBUG_ENV=1` to show the dotenv file path loaded at startup, once, on
stderr. Nothing else prints it, in a terminal or a pipe, so a command's first
line is its own. It does not print secret values.

### Backend selection

Set `CONNECTONION_BACKEND_URL` to point the entire managed ConnectOnion client
at staging or a local API. It applies consistently to authentication, `co/*`
models, deploys and servers, email, OAuth-backed tools, trust checks, image
uploads, transcription, announce, and subscriptions.

```bash
export CONNECTONION_BACKEND_URL=http://localhost:8000
co doctor
```

`OPENONION_API_URL` and `OPENONION_BASE_URL` remain compatibility aliases, but
new configurations should use `CONNECTONION_BACKEND_URL`. An explicit URL takes
precedence over `OPENONION_DEV` and `ENVIRONMENT=development`.

### Sharing Across Projects

Keys in `~/.co/keys.env` are auto-copied to new projects:

```bash
# First project - enter key once
$ co create first-project
✔ Paste API key: sk-proj-xxx
  ✓ Saved to ~/.co/keys.env

# Every project after - automatic
$ co create second-project
✓ Found API keys in ~/.co/keys.env
✓ Copied to project
```

---

## Complete Examples

### First-Time User

```bash
$ pip install connectonion
$ co create my-first-agent

🚀 Welcome to ConnectOnion!
✨ Setting up global configuration...
  ✓ Generated master keypair
  ✓ Your address: 0x7a9f...7f8a
  ✓ Created ~/.co/keys.env

🔐 Authenticating with OpenOnion...
  ✓ Authenticated (Balance: $5.00)

✔ Paste API key (optional): sk-proj-xxx
  ✓ Detected OpenAI
  ✓ Saved to ~/.co/keys.env

✅ Created my-first-agent

cd my-first-agent && python agent.py

💡 Vibe Coding: Use Claude/Cursor with
   co-vibecoding-principles-docs-contexts-all-in-one.md

📚 Resources:
   Docs    → https://docs.connectonion.com
   Discord → https://discord.gg/4xfD9k8AUF
   GitHub  → https://github.com/openonion/connectonion

$ cd my-first-agent
$ python agent.py
```

### Adding to Existing Project

```bash
$ cd my-django-app
$ ls
manage.py settings.py .env

$ cat .env
DATABASE_URL=postgres://localhost/mydb
SECRET_KEY=mysecret

$ co init ./

✓ Using global identity
✓ Found existing .env
✓ Appending API keys

$ cat .env
DATABASE_URL=postgres://localhost/mydb
SECRET_KEY=mysecret

# ConnectOnion API Keys
OPENAI_API_KEY=sk-proj-xxx
```

### Quick Troubleshooting

```bash
# Something not working?
$ co doctor

# Shows:
# - What's installed correctly
# - What's missing
# - Connectivity status
# - Specific error locations
```

---

## Security & Identity

### Ed25519 Cryptographic Identity

Every installation generates master Ed25519 keypair:

**Used for:**
1. Agent addressing (unique identifier)
2. Authentication (passwordless)
3. Message signing (cryptographic proof)
4. Secure communication (encryption)

**Security:**
- Never share `.co/keys/` directory
- Never commit `.env` files
- Backup 12-word recovery phrase
- Keys auto-added to `.gitignore`

### Recovery Phrase

12-word phrase in `~/.co/keys/recovery.txt` can restore your keys if you lose them.

**Store safely:**
- Write down physically
- Use password manager
- Never in git repos
- Never share

---

## Best Practices

### 1. Choose the Right Command

```bash
# New project?
co create my-new-project

# Existing project?
cd my-project && co init ./
```

### 2. Use Templates

```bash
# Learning? Start simple
co create learn -t minimal

# Browser work? Use template
co create scraper -t browser

# Specific needs? AI generates
co create custom -t custom --description "Your needs"
```

### 3. Set Up Keys Once

```bash
# First project - enter key
co create first-project
# (paste key)

# All future projects - automatic
co create second-project --yes  # No prompt!
```

### 4. Use Managed Keys

```bash
# Authenticate once
co auth

# Free credit, once per account
co credit github

# Then in code
agent = Agent("dev", model="co/o4-mini")
```

### 5. Leverage Documentation

```bash
# Every project includes comprehensive docs
# Drag to Cursor/Claude Code:
co-vibecoding-principles-docs-contexts-all-in-one.md
```

---

## Troubleshooting

### Command Not Found

```bash
# Check installation
pip show connectonion

# Reinstall
pip uninstall connectonion
pip install connectonion

# Use full path
python -m connectonion.cli.main create my-agent
```

### Permission Denied

```bash
# Fix global
chmod 700 ~/.co
chmod 600 ~/.co/keys.env

# Fix project
chmod 700 my-agent/.co
chmod 600 my-agent/.env
```

### API Key Issues

```bash
# Check format
cat ~/.co/keys.env

# Test auth
co auth

# Diagnose
co doctor
```

### Directory Exists

```bash
$ co create my-agent
❌ 'my-agent' exists. Try: co create my-agent-2
$ echo $?
1

# Or add to existing
cd my-agent
co init ./
```

---

## Advanced Usage

### Non-Interactive CI/CD

```bash
# Fully automated
export OPENAI_API_KEY=sk-proj-xxx
co create prod-agent --yes --template co-ai
cd prod-agent
python agent.py --test
```

### Batch Creation

```bash
# Multiple projects
for name in agent1 agent2 agent3; do
    co create $name --yes
done
```

### Update Docs Only

```bash
# Refresh to latest
cd my-old-project
co init ./  # Updates .co/docs/ without changing code
```

---

#### `co deploy --to` - Deploy to Your Own Server

```bash
co server add prod --ssh you@1.2.3.4     # once per server
co deploy --to prod
```

**Requirements:**
- `.co/host.yaml` and `agent.py` (created by `co create` or `co init ./ --template co-ai`)
- A server you can ssh into; `co server check prod` names anything it lacks

ConnectOnion Cloud, the hosted deploy, was retired on 2026-12-21. `co deploy` without
`--to` says so and exits 1 before it packages anything. `--template`, `--skills` and
`--name` belonged to it and no longer do anything; the next major version removes them.
See the [Deploy Guide](../network/deploy.md).

#### `co server` - Servers You Own

A server a deploy goes *onto*, so the agent keeps its address, its logs and any fix you
made by hand — and answers on its own https hostname.

```bash
co server new prod                       # have one created (from $30/month; shows how it is charged, then asks)
co server add prod --ssh you@1.2.3.4     # or register one you already have
co server ls                             # reconciled against what you are billed for
co server invoice prod                   # its invoices, where the backend bills monthly
co deploy --to prod
```

`co server forget` drops the local entry and the machine keeps billing;
`co server destroy` tears it down and settles the bill (the used part of the month, or a refund of an
old 12-month term). Two commands on purpose.

See [server.md](server.md).

---

## Command Reference Summary

| Command | Purpose | Interactive | Safe for Existing |
|---------|---------|-------------|-------------------|
| `co create` | New project | Yes | N/A (creates new dir) |
| `co init ./` | Add to existing | Yes | ✅ Yes |
| `co copy` | Copy built-in tools/plugins/skills/prompts | No | ✅ Yes |
| `co skills` | Discover/import skills | No | ✅ Yes |
| `co setup` | Global identity + skill library | No | ✅ Yes (idempotent) |
| `co sub` | Subscribe to a publisher's skills | No | ✅ Yes (idempotent) |
| `co auth` | Get managed keys | No | ✅ Yes |
| `co status` | Check balance and credentials | No | ✅ Yes |
| `co deploy --to` | Deploy to your own server | No | ✅ Yes |
| `co server` | Servers you own, and deploy targets | No | ✅ Yes (except `destroy`) |
| `co reset` | Reset account | Yes | ⚠️ Destructive |
| `co doctor` | Diagnose issues | No | ✅ Yes |
| `co commands` | List every command and subcommand, one per line | No | ✅ Yes |
| `co browser` | Browser command (local) | No | ✅ Yes |
| `co call` | Run a command on a remote agent | No | ✅ Yes |
| `co outlook` | Send/read Outlook email | No | ✅ Yes |
| `co schedule` | See, check, run now, pause and resume `.co/schedule.yaml` entries — [schedule.md](schedule.md) | No | ✅ Yes (writes schedule state only) |
| `co project` | REM's projects for the agents that work on them: show where one stands, find tasks and decisions, record progress, let someone read one — [project.md](project.md) | No | ✅ Yes (`update` and `share` write to the notebook) |
| `co mcp` | The MCP servers and connectors Codex already has: list, list tools, call one — [mcp.md](mcp.md) | No | ✅ Yes (non-read-only tools only with `--yes`) |
| `co linear` | Linear issues: list, read, search, create, update, comment — [linear.md](linear.md) | No | ✅ Yes (writes only with `--yes`) |
| `co asana` | Asana tasks: projects, tasks, one task's comments and activity; move a due date, mark done, comment — [asana.md](asana.md) | No | ✅ Yes (writes only with `--yes`) |
| `co notion` | Notion pages and databases: list what is shared, search titles, read a page, query a database, its columns — [notion.md](notion.md) | No | ✅ Yes (read-only) |
| `co granola` | Personal Granola meeting summaries: check key, list personal folders, browse notes, live `changes`/`show --json` — [granola.md](granola.md) | No | ✅ Yes (read-only) |
| `co vault` | Experimental: sign in with a login from REM's Keys page after your yes on your phone; the agent never sees the password — [vault.md](vault.md) | No | ✅ Yes (`fill`, after your yes) |
| `co mujoco` | Experimental: work on a robot in the MuJoCo physics simulator: load, step, run a controller, look at it, go back — [mujoco.md](mujoco.md) | No | ✅ Yes (its own `.sim` file and pictures) |
| `co canny` | Canny feedback: boards, posts and votes, search, one post's comments; change a status, comment, changelog — [canny.md](canny.md) | No | ✅ Yes (writes only with `--yes`) |
| `co asr` | Transcribe an audio file; Codex default or configured ConnectOnion provider — [ASR](../asr.md) | Audio upload | Yes, explicit invocation |
| `co audit` | Is a CLI (co or any other) fit for an agent harness? Scores its help pages — [audit.md](audit.md) | No | ✅ Yes (read-only) |

---

## See Also

- [Agent Documentation](../concepts/agent.md) - Building agents
- [Tools Documentation](../concepts/tools.md) - Custom tools
- [Interactive Debugging](../debug/auto_debug.md) - `@xray` debugger
- [Trust System](../features/trust.md) - Multi-agent trust
- [Getting Started](../quickstart.md) - Full tutorial

The 1.8.4 Gmail candidate adds `co gmail draft review <draft-id> --json` and
`co gmail draft send <draft-id> --confirm <review-token> --json`. See
[gmail.md](gmail.md) for the MIME-bound send and uncertain-outcome contract.
