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


def ensure(root: Path, servers_file: Path = None) -> list[str]:
    """Create the policy file of every agent and device code knows of and nobody wrote. Returns those created."""
    here, made = this_device(), []
    wanted = {here: {'kind': 'device', 'name': _host() or 'this machine', 'this_machine': True,
                     'store_level': 'sensitive', 'reach': ['this machine'], 'edges': [OWNED]}}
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
