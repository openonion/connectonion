"""The nodes nobody has to write: the agents REM hands work to, this machine, and the servers `co server` knows.

A policy is only useful for a counterpart that exists. People and organisations have pages; the owner's own
agents and machines had nothing, so the Agent and Device lists were empty on a notebook that hands ten tasks
a week to Codex. These are facts code already holds, so code writes them (#3542), once, and never rewrites a
file that exists:

| Node | From | What is written |
| --- | --- | --- |
| `agents/<name>` | the configured runner, its fallback, and every agent a `hand` row in the flow record went to | `audience: private`, acts for the owner, runs on this machine |
| `devices/<host>` | this machine's hostname | belongs to the owner, may hold sensitive material |
| `devices/<name>` | each entry of `~/.co/servers.yaml` | how it is reached (`ssh <target>`), and no owner |

A registered server gets no `belongs_to` on purpose. `co server add` records an ssh target, not whose machine
it is, and a client's box is the common case: until the owner says "mine" or "someone else's" on its page,
storing there asks first (`flow._holds`).

This machine's page itself is #3506's (`rem/devices.py`, PR #3522); this module writes only the policy file,
named from the hostname the same way that page's slug starts.
"""

import re
import socket
from pathlib import Path

import yaml

from ..network.trust import nodes, record

OWNED = {'rel': 'belongs_to', 'to': nodes.OWNER, 'verified': 'owner'}


def _host() -> str:
    """This machine's name as its owner knows it: the hostname without the `.local` the network adds."""
    return socket.gethostname().strip().split('.')[0]


def this_device() -> str:
    return 'devices/' + (_slug(_host()) or 'this-machine')


def runners(root: Path) -> list[str]:
    """The agents REM is set up to hand work to: the configured runner, and the two it starts with or falls
    back to (`config.first_runner`: Codex when it can run, otherwise Claude Code)."""
    from .config import read_config
    return list(dict.fromkeys([read_config(root)['runner'], 'codex', 'claude-code']))


def _slug(name: str) -> str:
    return re.sub(r'[^\w-]+', '-', str(name).strip().lower()).strip('-')[:60]


def servers(servers_file: Path = None) -> dict:
    """{name: ssh target} from the registry `co server` keeps; empty when there is none."""
    path = servers_file or Path.home() / '.co' / 'servers.yaml'
    if not path.is_file():
        return {}
    listed = (yaml.safe_load(path.read_text(encoding='utf-8')) or {}).get('servers') or {}
    return {name: entry.get('ssh', '') for name, entry in listed.items() if isinstance(entry, dict)}


def ensure_this_device(root: Path, node_id: str, name: str) -> bool:
    return nodes.ensure(root, node_id, {'kind': 'device', 'name': name or 'this machine', 'this_machine': True,
                                        'store_level': 'sensitive', 'reach': ['this machine'], 'edges': [OWNED]})


def _local_node(root: Path) -> str:
    """Use the already mapped local identity, including after a rename or a name collision."""
    from .files import Notebook
    book = Notebook(root)
    host = socket.gethostname().strip()
    for page in book.list('devices'):
        text = book.read(page)
        if f'[1] hostname — socket.gethostname() on this machine returned {host}\n' in text and '- Role: owner [4]' in text:
            return page[:-3]
    return this_device()


def ensure(root: Path, servers_file: Path = None) -> list[str]:
    """Create the policy file of every agent and device code knows of and nobody wrote. Returns those created."""
    here, made = _local_node(root), []
    wanted = {}
    if ensure_this_device(root, here, _host()):
        made.append(here)
    handed = [target[7:] for row in record.rows(root) if row.get('flow') == 'hand' for target in row.get('to', [])
              if target.startswith('agents/')]
    # Every agent REM can hand to, not only those it already has: a notebook set up yesterday still lists them.
    for name in dict.fromkeys([*runners(root), *handed]):
        if _slug(name) == name:
            wanted['agents/' + name] = {'kind': 'agent', 'name': name, 'audience': 'private', 'edges': [
                {'rel': 'acts_for', 'to': nodes.OWNER, 'verified': 'owner'},
                {'rel': 'runs_on', 'to': here, 'verified': 'owner'}]}
    for name, target in servers(servers_file).items():
        if _slug(name) and 'devices/' + _slug(name) != here:
            # The name is kept as he typed it in `co server add`; only the file is named by its slug.
            wanted['devices/' + _slug(name)] = {'kind': 'device', 'name': str(name), 'store_level': 'personal',
                                                'reach': [f'ssh {target}' if target else 'ssh']}
    for node_id, fields in wanted.items():
        if nodes.ensure(root, node_id, fields):
            made.append(node_id)
    return made


REPOS = 'policy-repos.json'
REPO_DAYS = 7
REPO_CHECKS = 20


def repo_visibility(repo: str) -> str:
    """`PUBLIC`, `PRIVATE` or `INTERNAL`, as GitHub says for a repository this machine's `gh` can see."""
    import subprocess
    done = subprocess.run(['gh', 'repo', 'view', repo, '--json', 'visibility', '-q', '.visibility'],
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15, check=True)
    return done.stdout.strip().upper()


def suggest_public_projects(root: Path, check=None) -> dict:
    """Which projects look public, said as suggestions for the owner to confirm. Code decides, not a model.

    A project page's `Repository:` line names its repository; `check` asks whether that repository is public
    (GitHub through `gh`; the answer is kept for a week in `.state/policy-repos.json`, and one run asks about at
    most twenty). A page that only says "open source" suggests nothing: on a real notebook that wording put a
    build of someone else's open-source code forward as the owner's public project. Public is what was checked.
    A check that cannot be made (no `gh`, no network, a private repository gh cannot see) suggests nothing and
    is returned under `unchecked` with why, so a missing answer is never read as "private".
    """
    from datetime import datetime, timedelta, timezone
    from .files import Notebook, read_json, state_path, write_json
    from .project_tree import identity
    check = check or repo_visibility   # looked up at call time: the test suite replaces it so no test asks GitHub
    book, cache = Notebook(root), read_json(state_path(root, REPOS), {})
    fresh = (datetime.now(timezone.utc) - timedelta(days=REPO_DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    suggested, unchecked, asked = [], [], 0
    for path in book.list('projects'):
        text, node_id = book.read(path), path[:-3]
        repo = identity({'text': text, 'title': ''})['repo']
        why = None
        if repo:
            known = cache.get(repo)
            if not known or known['at'] < fresh:
                if asked >= REPO_CHECKS:
                    unchecked.append({'project': node_id, 'repo': repo, 'why': 'left for the next run'})
                    continue
                asked += 1
                try:
                    known = cache[repo] = {'visibility': check(repo), 'at': record.now()}
                except Exception as failure:   # no gh, no network, not visible to this login: an expected answer
                    unchecked.append({'project': node_id, 'repo': repo, 'why': f'{type(failure).__name__}: could not ask GitHub'})
                    continue
            why = {'repo': repo} if known['visibility'] == 'PUBLIC' else None
        if why and nodes.suggest_public(root, node_id, why):
            suggested.append(node_id)
    write_json(state_path(root, REPOS), cache)
    return {'suggested': suggested, 'unchecked': unchecked}


def owner_devices(root: Path) -> dict | None:
    """Names only for the signed owner settings view. SSH discovery is not ownership."""
    directory = root / "devices"
    if directory.is_symlink():
        return None
    try:
        paths = sorted(p for p in directory.iterdir() if p.name.endswith(nodes.SUFFIX))
    except FileNotFoundError:
        paths = []
    here = _local_node(root)
    primary = _host()[:120]
    others = []
    for path in paths:
        # Never replace a cached directory with an incomplete scan.
        if path.is_symlink() or not path.is_file():
            return None
        key = "devices/" + path.name[:-len(nodes.SUFFIX)]
        try:
            node = nodes._read(path, key, "device")
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
            return None
        if node.kind != "device" or not isinstance(node.edges, list) or not any(
            isinstance(edge, dict) and all(edge.get(k) == v for k, v in OWNED.items()) for edge in node.edges
        ):
            continue
        name = node.extra.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        if key == here:
            primary = name.strip()[:120]
        elif not node.extra.get("this_machine"):
            others.append(name.strip()[:120])
    return {"primary": primary, "others": others}
