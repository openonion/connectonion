# `co wechat` — read your own WeChat history, locally (design)

Status: **working, pending verification against a real WeChat database.** The
command surface, prerequisite checks, key storage, the SQLCipher-4 decryption
engine, and `chats`/`decrypt`/`export` all land here. The decryption engine is
tested against an independent `sqlcipher`-CLI oracle (`tests/fixtures/wechat/`);
what remains unverified until the owner runs it on their own Mac is (a) obtaining
the key, which is a consented manual step, and (b) WeChat 4.1.15's exact table
schema, which `co wechat chats` is built to reveal. Tracks #3146; live
reading/sending is #1215.

## Windows offline exports (#4843)

Use a **private, closed copy you own**. This reader expects the plaintext
SQLite layout below. It cannot read a running client, encrypted databases,
a phone backup or an arbitrary WeChat export. Compatibility with a particular
Windows client version has not been established. The examples use synthetic data.

```powershell
$source = @('--snapshot', 'C:\Chat Export', '--account', '测试 A')
co wechat @source doctor
co wechat @source
co wechat @source contacts --friends --json
co wechat @source read 1
co wechat @source search 合同
```

Both options go before the subcommand. Choose the exact account folder under
the absolute local root each time. Keep the directory private and unchanged
during the entire read. No account guessing, key setup, sending or write-back.
The Mac reader remains the default on macOS when both options are omitted.

Under `C:\Chat Export\测试 A\db_storage` the supported tables are:

| File | Required schema |
| --- | --- |
| `contact/contact.db` | `contact(username, remark, nick_name)`, optional `alias`, `local_type` for friend classification |
| `session/session.db` | `SessionTable(username, summary, is_hidden, sort_timestamp)` |
| `message/message_N.db` | `Name2Id(user_name)` with rowid and per-chat `Msg_<md5 of username>` tables containing `local_id, local_type, create_time, real_sender_id, message_content, WCDB_CT_message_content` |

Use normal tables in standalone rollback-journal SQLite files. Links, junctions,
WAL files and journal sidecars are rejected. Run `doctor` to scan all present
numbered message shards (1–256 files). It cannot tell whether the original
exporter omitted a shard. Missing required files, unreadable shards and empty
message databases exit 2. Pick a fresh, complete copy if the export is locked.
The reader checks each requested data set before printing its results.

Chat numbers follow the exported session order. Duplicate names require a
username. History merges the newest N messages and prints them oldest first.
Search prints newest matches first. Timestamps use UTC from Unix seconds or
milliseconds. The reader supports UTF-8 and Zstandard text, with a 4 MiB
decompression limit. Media have placeholders. There is no attachment or
full-text index recovery. Use a limit from 1 to 1000. Keep terminal output
and JSON private.

## Goal

`co wechat` lets the owner read **their own** WeChat for Mac history on their own
machine. It is read-only and local: it never writes to WeChat's files, never
touches WeChat's network protocol, and nothing leaves the machine. The export is
written as Markdown/JSON under the REM notebook's sources, so REM can admit it the
same way it admits mail — after the owner's consent.

```
co wechat doctor              # are the prerequisites in place? (read-only)
co wechat key --help          # how to obtain the DB key, as a consented local step
co wechat key set x'<hex>'    # save a key you obtained, into ~/.co/keys.env
co wechat chats               # decrypt each DB in memory; show its tables + row counts
co wechat decrypt --out DIR   # write plaintext SQLite copies you can open with any tool
co wechat export --db D --table T [--format json|md] [--out F]   # one table → JSON/Markdown
```

## Where the data lives

WeChat 4.x for Mac keeps SQLite databases under:

```
~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/<account>/db_storage/
```

Reading that container triggers a macOS privacy (TCC) prompt. An unattended `find`
or `ls` there blocks on the prompt — observed twice while researching this, and
once more in the field for 51 minutes during `co rem status`. So the command asks
for access up front (`co wechat doctor` names the folder and tells the owner to
grant the terminal Full Disk Access) and never traverses the container in a way
that can hang a non-interactive run.

Concretely: presence is one `stat`. The account folder is looked at once, shallow,
under a 2 s deadline (`useful_tools/bounded_fs`), and the result is saved in
`~/.co/wechat/account.json`; REM and later commands then only `stat` that path.
A directory read that does not return is recorded and shown with its fix
("… timed out after 2s and was skipped: <path>") instead of waited on, and the
account is never found by walking the tree. A failed look is also remembered in
`~/.co/wechat/blocked.json` for five minutes, so the next commands answer at once
instead of each waiting the deadline again; `co wechat doctor` looks afresh.

## Encryption, and why no new dependency is needed

The databases are encrypted with WCDB, which is SQLCipher 4. Decryption needs only
AES-256-CBC + HMAC-SHA512 + PBKDF2 — all provided by `cryptography`, already present
in our environment as a transitive dependency. The SQLCipher-4 page format
(16-byte salt header, per-page IV, per-page HMAC) is short enough to decrypt
page-by-page ourselves, so **`co wechat` adds no new dependency package.** This
matches the owner's explicit constraint: learn the method, don't pull in a bundle.

The decryptor is ~60 lines, in `useful_tools/wechat.py`. It is tested **against an
independent oracle, not circularly**: `tests/fixtures/wechat/encrypted.db` was
produced by the `sqlcipher` CLI (a different implementation) with a throwaway key;
our code decrypts it and plain `sqlite3` reads it back, `integrity_check=ok`. The
SQLCipher-4-default profile it uses (page 4096, kdf_iter 256000, HMAC-SHA512,
PBKDF2-HMAC-SHA512) is what WeChat 4.x uses. What the oracle cannot confirm is
WeChat 4.1.15's own table schema — so `co wechat chats` reveals the schema rather
than assuming it, and `co wechat export` is schema-agnostic (any table → JSON/MD).

## The key, as a consented manual step

The SQLCipher key is not on disk. It exists only in the running WeChat process.
On this machine WeChat is 4.1.15, with hardened runtime and SIP enabled.

- **Memory scanning no longer works** from WeChat 4.1.10 on: the raw key no longer
  sits in process memory and SQLCipher symbols are stripped. The older scan-memory
  exporters fail on 4.1.15.
- **The current method does not require disabling SIP.** Make an ad-hoc re-signed
  *copy* of WeChat, launch the copy, and capture the key with Apple's own debugger
  (`lldb`, from the Xcode Command Line Tools) at the moment it opens a database.

`co wechat` does **not** ship a turnkey key extractor. Obtaining the key:

- is driven by the owner, on their own account, with explicit consent each time;
- uses only OS tools (`codesign`, `lldb`, `python3`) — no pip package, no bundled
  binary; `co wechat key --help` prints the procedure and links the open-source
  references below;
- never re-signs or modifies the real `/Applications/WeChat.app`, only a copy;
- never happens automatically, and never because WeChat updated.

Once obtained, `co wechat key set x'<hex>'` stores it (owner-only `0600`) in
`~/.co/keys.env` as `WECHAT_DB_KEY`, and the read commands use it from there.

### Open-source references (read, not yet run or vendored)

- https://github.com/huahan111/wechat-mac-reader — re-sign a copy + `lldb`; author reports 4.1.x on macOS 26, no sudo
- https://github.com/DaneelOlivaw1/macos-wechat-export — re-signed copy + SQLCipher read, Apple Silicon
- https://github.com/robbin/wechat-exporter — a written decryption spec (page format, HMAC, WAL, acceptance)
- https://github.com/huohuoer/wechat-cli — macOS arm64 CLI, closest in shape to `co`
- https://github.com/ppwwyyxx/wechat-dump — long-standing reference implementation

## What `read` and `search` cover

Both read the whole history WeChat for Mac holds, from two places:

1. **The message databases** (`message/message_0.db`, `message_1.db`, …) that a saved
   key opens. One chat is often spread over several of them, so all are read.
2. **WeChat's own full-text index** (`message/message_fts.db`), for the text of a
   database that has no key, such as one written by a phone migration after the last
   key capture. A message found in both places is shown once.

`search` looks at text messages, quoted replies, and the names of links and files. When a
database was not read directly, the last lines say which one, whether the index stood in for
it, and the command that fixes it. Pictures and voice messages from the index show as
`[图片]` or `[语音]`. Chats that are still only on the phone are not on the Mac to be read.

## Message types to cover (export)

Text; quotes and replies; links; files; images (path or thumbnail); voice
(metadata, or ASR via `co asr`); group sender names; timestamps in the owner's
timezone.

## Privacy and account risk

- Local only. Nothing leaves the machine. Never written outside the notebook.
- `[personal]` / `[sensitive]` rules apply before anything reaches a model.
- Third-party access to WeChat data may conflict with WeChat's terms. The command
  must never write to WeChat's files and never touch its network protocol. One
  Windows backup exporter was taken down by a Tencent DMCA complaint — a reason to
  keep this strictly a local read of the owner's own data.
- Re-signing is a reverse-engineering step. It stays an explicit, consented,
  local-only action and never a default `co` behaviour.

## Acceptance (for the follow-up that adds decryption)

- On the owner's Mac, export one named chat for the last 30 days; message count and
  last message match what WeChat shows.
- A second run exports only new messages.
- `co audit "co wechat"` passes.

## Staged plan

1. **This change:** surface + `doctor` + `key set`/`key --help` + the decryption
   engine + `chats`/`decrypt`/`export`, tested against an independent oracle.
   Ships to a preview so the owner can run it on their own Mac.
2. **Consented spike (owner present):** obtain the key via the re-signed copy,
   `co wechat key set` it, `co wechat chats` to see the real schema, and check the
   last messages of one chat against WeChat.
3. **Chat-aware export:** with the real schema known, map tables to chats and
   render quotes, replies, media, voice (via `co asr`), sender names and local
   timestamps — on top of the generic `export` that already works.
4. **Incremental + REM:** re-read on a schedule, append new messages only, admit
   into REM with consent. Determine whether the key survives a WeChat restart,
   re-login or update, and if not, say so plainly instead of exporting nothing.

## What is still unverified

Two things cannot be confirmed until the owner runs it on their own Mac, and both
are surfaced by the tool rather than hidden:

- **Key acquisition** is a consented manual step (`co wechat key --help`); the tool
  stores a key you obtained but does not extract one for you.
- **WeChat 4.1.15's table schema** is unknown to us; `co wechat chats` reveals it,
  and `export` is schema-agnostic, so neither depends on a guess.

## WeChat in co rem (people from your chats)

co rem reads WeChat straight from WeChat for Mac's own databases (read-only), at read time. Nothing is copied to
`~/.co/inbox`; the databases are the only copy. It uses the keys from `co wechat key capture`.

```bash
co rem sources add wechat                 # every one-to-one chat: the people you talk to
co rem sources add wechat --chat <id>@chatroom   # a group too, by its id
co rem start                              # shows what will be read and asks before anything is
```

`*` (the default) means every chat with one person; groups and official accounts are read only when named, so
one community's group never feeds another person's page. Only what WeChat for Mac stores locally is there:
messages since this Mac logged in, plus any history migrated from the phone.
