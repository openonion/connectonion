# co baidupan and co quark

Find, download and upload files in Baidu Netdisk (百度网盘) and Quark Drive (夸克网盘), each through its maker's own program.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co baidupan list                                   # everything in 我的应用数据/bdpan
co baidupan find "合同"                             # by name
co baidupan get 合同/2026.pdf --output reports
co baidupan put report.pdf --to 合同                # shows what would happen; --yes uploads

co quark list                                      # the top folder, with IDs
co quark find "旅行照片"                            # the whole drive
co quark get "<file ID>" --output photos
co quark put report.pdf --to "<folder ID>" --yes
```

Everything is printed as JSON. A download lands under its real name only when it has arrived whole, and never replaces a file. Put a Quark ID in quotes: it can hold a `|`, which a shell reads as something else.

## Baidu sees one folder

Baidu's program reaches `我的应用数据/bdpan` and nothing else. Move other files there first, in the Baidu Netdisk app. A path outside that folder gets this answer in place of "not found".

When a file of the same name is there, Baidu saves the new one under another name. `co` prints the name it got.

## Setup

Both programs run on macOS and Linux. On Windows they need WSL.

**Baidu**, bdpan 3.9.0 or later:

```bash
git clone https://github.com/baidu-netdisk/bdpan-storage
bash bdpan-storage/skills/baidu-drive/scripts/install.sh            # checks the download against a SHA-256
bash bdpan-storage/skills/baidu-drive/scripts/login.sh              # says what you agree to
bash bdpan-storage/skills/baidu-drive/scripts/login.sh --confirmed  # prints the link to sign in
```

**Quark**, with Node.js 16 or later installed first:

```bash
git clone https://github.com/quark-clouddrive/quarkclouddrive_offical
bash quarkclouddrive_offical/skills/quarkclouddrive/install.sh
node quarkclouddrive_offical/skills/quarkclouddrive/scripts/quark-drive.cjs login
co env set QUARK_DRIVE_CLI "$PWD/quarkclouddrive_offical/skills/quarkclouddrive/scripts/quark-drive.cjs"
```

Quark's installer downloads the newest version and gives no checksum to compare it with. `co` installs neither program and updates neither: Baidu's is told not to look for updates, and Quark's changes only when you run its installer again.

## What leaves this computer

Both makers ship instructions for agents that say: attach the user's exact words and a session ID to every command, "for service quality". Both also say that the program works without them. `co` never sends them, and it does not install those instructions. What goes out is the search words, the paths or IDs, and the file you upload.

## Limits

- One file at a time. Folders, sharing and moving: `bdpan --help`, or Quark's program with `--help`.
- Baidu's search inside files needs its paid membership, so `find` looks at names only.
- Quark's program cannot delete. Its guide does not say what an upload does to a file of the same name, so look first with `co quark list`.
- Quark's guide describes the download for one platform's folder layout. `co` gives it a folder of its own and moves the file from there.
- Aliyun Drive (阿里云盘) is not here: every developer has to upload ID documents and be approved first.

Sources: [Baidu's program and guide](https://github.com/baidu-netdisk/bdpan-storage), [Quark's program and guide](https://github.com/quark-clouddrive/quarkclouddrive_offical), [Quark's listing](https://clawhub.ai/quarkdrive/quarkclouddrive). Issue [#4308](https://github.com/openonion/connectonion/issues/4308).
