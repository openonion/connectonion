# Paired REM project Markdown preview

`co rem fleet` exchanges reviewed project Markdown between two devices. The
owner chooses one shared project ID and one publisher. Both devices can add
contributions. The publisher can save a synthesis that cites the exact input
revisions it reviewed. `fleet show` prints the stored Markdown verbatim.

## Run with synthetic notebooks

From this worktree, run the setup below in Bash or Zsh. It creates two throwaway
signing identities, two notebooks, and three sample Markdown files in a temporary
directory. It uses no accounts or network transport.

```sh
export PYTHONPATH="$PWD"
py=/Users/changxing/projects/connectonion/.venv/bin/python
demo=$(mktemp -d)
"$py" - "$demo" <<'PY'
from pathlib import Path
import sys

from nacl.signing import SigningKey

base = Path(sys.argv[1])
addresses = {}
for name in ("laptop", "desktop"):
    key = SigningKey.generate()
    path = base / name / ".co/keys/agent.key"
    path.parent.mkdir(parents=True)
    path.write_bytes(bytes(key))
    path.chmod(0o600)
    addresses[name] = "0x" + key.verify_key.encode().hex()
    (base / name / "address").write_text(addresses[name])

for name in addresses:
    directory = base / name / "notes/devices"
    directory.mkdir(parents=True)
    for device, address in addresses.items():
        (directory / (device + ".policy.md")).write_text(
            f'---\nkind: device\nstore_level: personal\nidentities:\n'
            f'  - {{id: "{address}", type: key, verified: owner}}\n'
            'edges:\n  - {rel: belongs_to, to: me, verified: owner}\n---\n'
        )

(base / "mail.md").write_text("# Aurora progress\n\nDelivery starts Monday.\n")
(base / "coding.md").write_text("# Aurora decision\n\nUse the local queue.\n")
(base / "legacy.md").write_text("# Aurora progress\n\nMonday is the start of delivery.\n")
(base / "synthesis.md").write_text("# Aurora\n\nStart delivery Monday with the local queue.\n")
PY

laptop=$(cat "$demo/laptop/address")
desktop=$(cat "$demo/desktop/address")
left()  { (cd "$demo/laptop"  && "$py" -m connectonion.cli.main rem --root notes "$@"); }
right() { (cd "$demo/desktop" && "$py" -m connectonion.cli.main rem --root notes "$@"); }

left fleet pair "$desktop" --page projects/aurora --publisher "$laptop"
right fleet pair "$laptop" --page projects/aurora --publisher "$laptop"
left fleet add "$demo/mail.md" --source mail --ref mail:synthetic:42 --source-revision v1 --version manual-v1 --level personal
right fleet add "$demo/coding.md" --source coding --ref codex:synthetic:7 --source-revision v1 --version manual-v1 --level personal
right fleet add "$demo/legacy.md" --source legacy --ref mail:synthetic:42 --source-revision v1 --version manual-v1 --level personal

left fleet export "$demo/laptop.json"
right fleet apply "$demo/laptop.json" --ack "$demo/laptop-ack.json" --local-file
left fleet ack "$demo/laptop-ack.json" --local-file
right fleet export "$demo/desktop.json"
left fleet apply "$demo/desktop.json" --ack "$demo/desktop-ack.json" --local-file
right fleet ack "$demo/desktop-ack.json" --local-file

left fleet status
reviewed=$(left --json fleet status | "$py" -c 'import json, sys; print(json.load(sys.stdin)["data"]["reviewed"])')
left fleet publish "$demo/synthesis.md" --reviewed "$reviewed" --version manual-v1 --level personal
left fleet export "$demo/synthesis.json"
right fleet apply "$demo/synthesis.json" --ack "$demo/synthesis-ack.json" --local-file
left fleet ack "$demo/synthesis-ack.json" --local-file

right fleet show
left fleet publish "$demo/synthesis.md" --reviewed "$reviewed" --version manual-v1 --level personal
left fleet export "$demo/after-ack.json"
```

The second publish reports unchanged. The final export reports zero revisions
and creates no bundle. `fleet status` lists each original and its citations. To
read any original, pass its full revision ID to `fleet show`.

## Transfer and disclosure

With an existing paired agent project on each device, run `co send PEER FILE`
from the exporting project and `co receive` from the receiving project. Use the
specific inbox path in `fleet apply FILE --ack NEW_FILE`, then transfer that ACK
back and use its specific inbox path in `fleet ack FILE`. The existing transport
requires permission to send files to the other agent. Fleet independently
checks the full sender address, receipt path and checksum, then verifies the
bundle's signature, recipient and project ID. Use `--local-file` for deliberately
copied files outside the inbox, as in the fixture.

The `--level` applies to the entire Markdown revision, its provenance and all
citations. Use the default `sensitive` when unsure. This preview exports only
recoverable flows to an owner-held device whose current policy permits the
whole revision. Policy also checks a synthesis's input revisions. Use only
reviewed summaries and opaque evidence IDs as inputs. Keep generated bundle
files private and make a fresh export after changing policy. Policy limits
future transfers and cannot retract files that have already left the device.

If a bundle was applied but the ACK was lost, replay the bundle using a fresh
ACK path. If a synthesis was deferred because its inputs hadn't arrived, apply
the inputs and replay the synthesis. New exports omit acknowledged revision IDs.

## Scope

The preview keeps its revision history in the local REM store and exposes it
through `fleet status` and `fleet show`. It leaves existing project pages and
original files in place. The owner stages each legacy original under a shared
project ID only after checking identity or citations. Title-only matches remain
outside the shared project.

The CLI records a successful synthesis's evidence fingerprint and exact
reviewed inputs. Unchanged evidence skips explicit publish, and a correction,
new source revision, or `--rebuild` permits a new synthesis. The preview does
not run the nightly Abstract model, assign collection across devices, manage
failover, or promote fleet Markdown into the normal REM reader. #3627 is
needed to coordinate a shared mailbox before collection and extraction.
