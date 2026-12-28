"""
Purpose: Deploy an agent onto a server you own — converge the setup, sync the code, restart the unit
LLM-Note:
  Dependencies: imports from [hashlib, json, shlex, subprocess, pathlib, yaml, rich, server_commands, project_cmd_lib] | imported by [cli/main.py via handle_deploy_to] | tested by [tests/unit/test_deploy_to_server.py]
  Data flow: handle_deploy_to(server, project_dir) → load_server() resolves the ssh target → _read_provision() reads /srv/<agent>/.co/provision.json → _ensure_setup() runs only the missing steps → _sync_code() rsyncs excluding .co/ → _install_deps() only when requirements.txt changed → _remote_agent_account() authenticates the key that actually lives on the server → _write_unit() on change → systemctl restart
  State/Effects: on the server creates /srv/<agent>/{,.venv,.co} and /etc/systemd/system/<agent>.service | rsyncs code | NEVER writes inside /srv/<agent>/.co except provision.json | locally reads .co/host.yaml and the project files
  Integration: exposes handle_deploy_to(server, project_dir) | requires a server registered by `co server add` (#311) reachable with the key from `co keys --ssh` (#310)
  Performance: one ssh round trip to read provision.json, one rsync, one restart | setup steps are skipped entirely once the schema matches
  Errors: an unreachable or unprepared server fails before anything is changed | a failed unit start surfaces journalctl output rather than a bare exit code
"""

import base64
import hashlib
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import yaml
from rich.console import Console

from ...address import agent_email
from .env_inheritance import is_operator_identity
from .server_commands import SSH_TIMEOUT_SECONDS, derived_agent_identity, load_server

console = Console()

# Bumped when a setup step is added or changes shape. A server reporting an
# older schema runs the missing steps; one reporting this schema goes straight
# to rsync and restart.
PROVISION_SCHEMA = 3

# Secrets live outside the rsync root on purpose. Inside `/srv/<agent>/` the
# next deploy's `--delete` would overwrite them with the laptop's copy, so a key
# rotated in production could not stay rotated.
ENV_FILE_TEMPLATE = "/etc/connectonion/{agent}.env"

# How long a unit has to stay up before we call the deploy good, and how long we
# are willing to wait for it. A single sleep-then-look is not enough: `systemctl
# restart` resets NRestarts, and an agent that fails on import can take ten
# seconds to get there — long enough to look healthy to a probe that only waits
# eight. So we watch, fail the moment it restarts itself, and otherwise wait for
# it to have been continuously up.
STARTUP_STABLE_SECONDS = 15
STARTUP_TIMEOUT_SECONDS = 45

SRV = "/srv"


def _ssh(target: str, command: str, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run one command on the server. Longer default timeout than a preflight:
    apt and pip are slow, and killing them halfway leaves a half-installed box."""
    from .server_commands import _identity

    argv = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", f"ConnectTimeout={SSH_TIMEOUT_SECONDS}",
        "-o", "StrictHostKeyChecking=accept-new",
        *_identity(target),
        target,
        command,
    ]
    try:
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    except subprocess.TimeoutExpired:
        # A hung resolver or a box that stops answering mid-deploy raises here.
        # Uncaught it printed a Python traceback, which tells the operator we
        # crashed — when what happened is that their server went quiet.
        #
        # Returned as a failed CompletedProcess rather than raised, because every
        # caller already treats a non-zero return as a failed step and reports it
        # with the server name. One shape of failure, one place that renders it.
        return subprocess.CompletedProcess(
            argv, returncode=124,          # the conventional exit code for a timeout
            stdout="",
            stderr=f"ssh to {target} timed out after {timeout}s — the server did "
                   f"not answer. Check it is running and reachable: "
                   f"co server check <name>",
        )


def _read_project(project_dir: Optional[Path] = None) -> Optional[dict]:
    """Read the agent name and entrypoint from .co/host.yaml.

    Same contract as the cloud deploy, so a project does not need a second
    config to be deployable both ways.

    The project is the directory that owns `.co/`, found by walking up -- the
    rule the rest of the codebase settled on in #660/#661/#663. Resolved against
    the bare cwd, `co deploy` from a subdirectory said "Not a ConnectOnion
    project. Run 'co init' first." while `load_host_config` from the same place
    read the project's own `trust: strict`. Following that advice created a
    second `.co` there, which downgraded the real project to `careful` and made
    deploy report success against the subdirectory.
    """
    from ...project import project_root

    project_dir = Path(project_dir) if project_dir else project_root()
    host_yaml = project_dir / ".co" / "host.yaml"
    if not host_yaml.exists():
        console.print("[red]Not a ConnectOnion project. Run 'co init ./' first.[/red]")
        return None

    config = yaml.safe_load(host_yaml.read_text(encoding="utf-8")) or {}
    from .project_cmd_lib import DEPLOY_NAME_PATTERN, normalize_deploy_name

    name = str(config.get("name") or "unnamed-agent")
    if not DEPLOY_NAME_PATTERN.match(name):
        console.print(f"[red]Invalid agent name: {name}[/red]")
        # The name becomes a directory and a systemd unit name, so the same rule
        # the cloud path enforces applies here.
        suggestion = normalize_deploy_name(name)
        if suggestion:
            console.print(f"[dim]Try:  name: {suggestion}[/dim]")
        return None

    return {
        "name": name,
        "entrypoint": str(config.get("entrypoint") or "agent.py"),
        # host() defaults to 8000; a project that moved it has to say so here, or
        # Caddy would proxy to a port nothing is listening on.
        "port": int(config.get("port") or 8000),
    }


def _warn_about_skills_left_behind(project_dir: Path) -> None:
    """Name the skills that work here and will not exist on the server.

    The rsync carries the project tree, so ~/.co/skills and ~/.claude/skills — usually
    symlinks into a separate repo — are simply absent there. The agent then behaves
    differently for a reason nothing in its output explains.
    """
    from ...useful_plugins.skills import skills_that_will_not_travel

    staying = skills_that_will_not_travel(project_dir=project_dir)
    if staying:
        console.print(
            f"  [yellow]![/yellow] {len(staying)} skill(s) stay on this machine: "
            + ", ".join(s.name for s in staying[:5])
            + (f" (+{len(staying) - 5} more)" if len(staying) > 5 else "")
        )
        console.print("    [dim]co skills copy <name> --to-project   to ship one[/dim]")

    from .deploy_commands import _print_deploy_skill_problems
    _print_deploy_skill_problems(
        project_dir, console, payload_roots=(project_dir.absolute(),)
    )


def _read_provision(target: str, agent: str) -> dict:
    """Read the convergence marker, and check the one thing it claims.

    The marker survives every rsync, by design — it is the record of work that
    does not need doing again. But it records what *was* true, and the venv it
    speaks for can be gone: a disk cleanup, a restored snapshot, an `rm -rf`
    during debugging. The marker knows nothing about that, so the deploy skipped
    creating the venv, pip short-circuited on an unchanged requirements hash,
    and the restart failed with a systemd error naming a python that is not
    there — the one cause never mentioned.

    So the interpreter is checked in the same round trip that reads the marker.
    Not a re-verification of everything it implies; one test for the file the
    systemd unit will execute.
    """
    result = _ssh(target,
                  f"cat {SRV}/{agent}/.co/provision.json 2>/dev/null; "
                  f"echo; test -x {SRV}/{agent}/.venv/bin/python && echo VENV_PRESENT",
                  timeout=60)
    if result.returncode != 0:
        return {"schema": 0}

    marker, _, tail = result.stdout.rpartition("\n")
    if "VENV_PRESENT" not in result.stdout:
        # Whatever the marker says, the work has to be done again.
        return {"schema": 0}
    if not marker.strip():
        return {"schema": 0}
    try:
        return json.loads(marker)
    except json.JSONDecodeError:
        # A truncated or hand-edited marker should mean "converge again", not
        # crash the deploy.
        return {"schema": 0}


# Asks every agent that is serving on the machine who it is. An agent deployed by
# hand, or under another name or user, is in nobody's /srv/<name>, but it answers
# /info like any other. Only this name's own directory counts as a redeploy.
_RUNNING_AGENTS = r"""
import json, os, re, subprocess, sys, urllib.request
def out(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
agents, seen = [], set()
for line in (out("sudo", "-n", "ss", "-ltnpH") or out("ss", "-ltnH")).splitlines():
    fields = line.split()
    port = fields[3].rsplit(":", 1)[-1] if len(fields) > 3 else ""
    if not port.isdigit() or port in seen:
        continue
    seen.add(port)
    found = re.search(r"pid=(\d+)", line)
    pid = found.group(1) if found else ""
    where = out("sudo", "-n", "readlink", "/proc/%s/cwd" % pid).strip() if pid else ""
    if not (FIRST <= int(port) <= LAST or (where and out("sudo", "-n", "ls", "-d", where + "/.co").strip())):
        continue
    try:
        with urllib.request.urlopen("http://127.0.0.1:%s/info" % port, timeout=3) as reply:
            info = json.loads(reply.read(2000000))
        address, name = str(info["address"]), str(info["name"])
        skills = sorted(str(item["name"]) for item in info.get("skills") or [])
    except Exception:
        continue
    unit = ""
    if pid:
        try:
            unit = re.search(r"([^/\n]+)\.service", open("/proc/%s/cgroup" % pid).read()).group(1)
        except (OSError, AttributeError):
            pass
    keyed = bool(where and out("sudo", "-n", "ls", where + "/.co/keys/agent.key").strip())
    agents.append({"port": int(port), "dir": where, "key": keyed, "unit": unit, "name": name, "address": address,
                   "skills": skills, "user": out("ps", "-o", "user=", "-p", pid).strip() if pid else ""})
print("AGENTS=" + json.dumps(agents))
"""


def _running_agents(target: str) -> list[dict]:
    """Every agent serving on this machine: who, where, as which user. [] when it cannot be asked."""
    script = _RUNNING_AGENTS.replace("FIRST", str(DEFAULT_PORT)).replace("LAST", str(PORT_LIMIT))
    encoded = base64.b64encode(script.encode()).decode()
    runner = f"import base64; exec(base64.b64decode('{encoded}'))"
    result = _ssh(target, f"python3 -c {shlex.quote(runner)}", timeout=120)
    for line in (result.stdout or "").splitlines():
        if line.startswith("AGENTS="):
            return json.loads(line[len("AGENTS="):])
    return []


def _already_there(target: str, agent: str, project_dir: Path, address: Optional[str]) -> Optional[dict]:
    """This project, already running on the machine from somewhere else.

    A deploy that did not look put a second copy beside it, with a new address and
    none of its logins, and called that a success (#1505). It is the same agent when
    it has the same address, the same name, or the same skills (two or more: one
    skill in common is a coincidence).
    """
    from ...useful_plugins.skills import PUBLISHED_SKILL_LOCATIONS, _discover_all_skills

    known = {address} if address else set()
    from ... import address as address_mod
    from ...environment import global_config_dir
    own, operator = address_mod.load(project_dir / ".co"), address_mod.load(global_config_dir())
    # Projects that share the operator's own key are not one agent for that.
    if own and not (operator and operator["address"] == own["address"]):
        known.add(own["address"])
    skills = sorted(skill.name for skill in _discover_all_skills(project_dir / ".co", project_dir)
                    if skill.location in PUBLISHED_SKILL_LOCATIONS)
    for found in _running_agents(target):
        if found["dir"] == f"{SRV}/{agent}":
            continue
        if found["address"] in known or found["name"] == agent:
            return {**found, "why": "same address" if found["address"] in known else "same name"}
        if len(skills) > 1 and found["skills"] == skills:
            return {**found, "why": f"the same {len(skills)} skills"}
    return None


def _say_it_is_already_there(target: str, server: str, agent: str, found: dict) -> None:
    where = found["dir"] if found["dir"] not in ("", "/") else ""
    folder = where.removeprefix(f"{SRV}/")
    console.print(f"\n[red]This agent already runs on {server}, so nothing was deployed.[/red]")
    console.print(f"  {found['name']} on port {found['port']}"
                  + (f", in {where}" if where else "") + (f", as user {found['user']}" if found["user"] else "")
                  + f" ({found['why']})", markup=False, soft_wrap=True)
    console.print(f"  address {found['address']}", markup=False, soft_wrap=True)
    console.print("[dim]  A deploy as "
                  f"{agent} would start a second one with a new address and none of its logins.[/dim]")
    user = _remote_user(target)
    if where != f"{SRV}/{folder}" or "/" in folder or found["unit"] != folder or not found["key"]:
        console.print("[dim]  co cannot update that one in place: that needs a folder "
                      f"{SRV}/<name> with its own key in .co/ and a service of the same name. "
                      "Keep updating it the way it was installed.[/dim]")
    elif found["user"] and found["user"] != user:
        console.print(f"[dim]  To update it, connect as its own user:[/dim]\n"
                      f"    co server add {server}-{found['user']} --ssh {found['user']}@{target.split('@')[-1]}\n"
                      f"[dim]  then set[/dim] name: {folder} [dim]in .co/host.yaml and run[/dim] "
                      f"co deploy --to {server}-{found['user']}", soft_wrap=True)
    else:
        console.print(f"[dim]  To update it, set[/dim] name: {folder} [dim]in .co/host.yaml and run this again. "
                      "It keeps its address, .co/ and port; other files there that your project "
                      "does not have are deleted.[/dim]", soft_wrap=True)
    console.print(f"[dim]  For a second, separate agent:[/dim] co deploy --to {server} --new", soft_wrap=True)
    console.print()


# 8000 is what host() defaults to and what a lone agent keeps; a second agent on
# the same machine gets the next free port, so the common case reads exactly as
# it always did.
DEFAULT_PORT = 8000
PORT_LIMIT = 8100


def _port_for(target: str, agent: str, wanted: int) -> int:
    """The port this agent will bind on this machine.

    A server can host more than one agent — `/srv/<agent>/` is per-agent and so
    is the unit — and only the port stopped it. Two agents defaulting to 8000
    means the second dies on "address already in use" while `Restart=always`
    keeps it flapping, so `systemctl is-active` answers `active` and the deploy
    reports success for an agent that has never served a request.

    The choice is made on the server, because that is where the answer lives.
    Recorded in `.co/port` so a redeploy keeps the same one: the Caddyfile
    points at it, and a port that moved would leave the hostname proxying to
    nothing.

    A port the project asked for explicitly is honoured — if it collides, that
    is the operator's own arrangement and not ours to reroute.
    """
    recorded = _ssh(target, f"cat {SRV}/{agent}/.co/port 2>/dev/null", timeout=60)
    if recorded.returncode == 0 and recorded.stdout.strip().isdigit():
        return int(recorded.stdout.strip())

    if wanted != DEFAULT_PORT:
        return wanted

    # An agent installed by hand under this name is running and has no record. Its
    # own port looks taken, and a new one would leave its clients at a dead address.
    running = next((found for found in _running_agents(target) if found["dir"] == f"{SRV}/{agent}"), None)
    if running:
        return running["port"]

    # `ss -ltn` lists listening TCP sockets; the first port in range that none
    # of them holds is ours. Asked once, then written down.
    probe = _ssh(target, (
        f"used=$(ss -ltnH 2>/dev/null | grep -oE ':[0-9]+' | tr -d ':' | sort -u)\n"
        f"for p in $(seq {DEFAULT_PORT} {PORT_LIMIT}); do\n"
        f"  echo \"$used\" | grep -qx \"$p\" || {{ echo $p; exit 0; }}\n"
        f"done\n"
        f"echo none"
    ), timeout=60)
    chosen = probe.stdout.strip()
    return int(chosen) if chosen.isdigit() else wanted


def _unit_text(agent: str, entrypoint: str, hostname: Optional[str] = None,
               user: str = "root", port: Optional[int] = None) -> str:
    """The systemd unit. Restart=always and enable are what the container was for.

    AGENT_PUBLIC_DOMAIN is what makes the agent reachable to anything but ssh.
    Without it announce.py publishes `http://<ip>:8000` to the relay, and 8000 is
    closed on a provisioned server — so every client probes an endpoint that can
    never answer. With it the agent announces `https://<hostname>`, which is what
    Caddy is listening on.

    It runs as the same user that owns the files, not as root. `co call` executes
    whatever the admin sends, so running as root hands out more than ssh to this
    box would: the operator logs in as an ordinary user, and their agent had a
    superset of their own privileges. It also gives the process a real HOME —
    as root it was /root, which is why the browser looked for its cache there and
    could never have found one.

    PATH puts the project's venv first, which is what activating it would do.
    Without it the agent inherits systemd's default PATH and `co` — installed in
    that venv — is not on it, so `co call <address> co status`, the example in
    `co call`'s own help, answers "co: command not found". It reaches every
    command the agent shells out to, not just remote exec.
    """
    environment = f"Environment=PATH={SRV}/{agent}/.venv/bin:/usr/local/sbin:" \
                  f"/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
    environment += f"Environment=AGENT_CONFIG_PATH={SRV}/{agent}/.co\n"
    if hostname:
        environment += f"Environment=AGENT_PUBLIC_DOMAIN={hostname}\n"
    if port:
        # host() reads this when neither code nor host.yaml names a port, which
        # is how a second agent on this machine avoids 8000 without its author
        # knowing anything about what else runs here.
        environment += f"Environment=AGENT_PORT={port}\n"
    # Host startup diagnostics must name the file systemd actually loaded.
    # Without this marker the generic host layer sends an operator to the
    # project's .env even though deploy keeps secrets outside the rsync root.
    environment += (
        "Environment=CONNECTONION_ENV_FILE="
        f"{ENV_FILE_TEMPLATE.format(agent=agent)}\n"
    )
    return f"""[Unit]
Description=ConnectOnion agent {agent}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={SRV}/{agent}
EnvironmentFile=-{ENV_FILE_TEMPLATE.format(agent=agent)}
{environment}ExecStart={SRV}/{agent}/.venv/bin/python {entrypoint}
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""


def _ensure_setup(target: str, agent: str, entrypoint: str, schema: int,
                  ssh_public_lines: Optional[list],
                  deployer_address: Optional[str] = None,
                  agent_identity: Optional[dict] = None) -> bool:
    """Bring the server to the state a deploy assumes. Idempotent.

    Runs on every deploy, and is a no-op once the schema matches — which is why
    a machine registered by hand needs no separate path: its first deploy is the
    one that sets it up.
    """
    steps = []

    if schema < PROVISION_SCHEMA:
        # python, venv and the directory layout. Once only, unless the schema
        # moves. `.co/` is created but never written into again by a deploy.
        steps.append(f"""
set -e
sudo mkdir -p {SRV}/{agent}/.co
sudo chown -R "$USER" {SRV}/{agent}
command -v python3 >/dev/null || (sudo apt-get update -qq && sudo apt-get install -y -qq python3)
dpkg -s python3-venv >/dev/null 2>&1 || (sudo apt-get update -qq && sudo apt-get install -y -qq python3-venv)
[ -x {SRV}/{agent}/.venv/bin/python ] || python3 -m venv {SRV}/{agent}/.venv
""")

    # A list during the #427 migration: the per-server key from the tree, and
    # the older single key that is already in authorized_keys on every machine
    # provisioned before it. Appending the new line on every deploy is the
    # backfill — no box is left reachable only by the key we are retiring, and
    # it happens without the operator being asked to do anything.
    for line in ssh_public_lines or []:
        # Ensured every deploy, not once: authorized_keys is the only way back
        # in, so it self-heals rather than needing a rescue path.
        quoted = shlex.quote(line)
        steps.append(f"""
mkdir -p ~/.ssh && chmod 700 ~/.ssh
touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
grep -qxF {quoted} ~/.ssh/authorized_keys || echo {quoted} >> ~/.ssh/authorized_keys
""")

    if deployer_address:
        # The same idea one layer up: authorized_keys is who may enter the machine,
        # admins.txt is who may command the agent. Without this nobody can — ADMIN_ADD
        # is gated on super-admin, super-admin is the agent's OWN address, and that
        # private key exists only on the server. The one account that could grant admin
        # is the one nobody can sign as.
        #
        # Written every deploy, like the SSH key, so it self-heals. It lives in .co/,
        # which the rsync excludes, so it has to be written over ssh rather than shipped.
        quoted_admin = shlex.quote(deployer_address)
        admins = f"{SRV}/{agent}/.co/admins.txt"
        steps.append(f"""
touch {admins}
grep -qxF {quoted_admin} {admins} || echo {quoted_admin} >> {admins}
""")

    if agent_identity:
        # The identity the operator's phrase says this agent has. Written only
        # when the server has none: an agent that was given its own key — by
        # `--own-identity`, or by an older deploy that let it mint one — keeps
        # it, because overwriting an identity is not a thing a deploy may do.
        #
        # `keys/` sits under `.co/`, which the rsync excludes, so it travels
        # over ssh like admins.txt rather than in the tarball.
        key_b64 = base64.b64encode(agent_identity["key_bytes"]).decode()
        keys_dir = f"{SRV}/{agent}/.co/keys"
        steps.append(f"""
mkdir -p {keys_dir}
if [ ! -f {keys_dir}/agent.key ]; then
  umask 077
  echo {shlex.quote(key_b64)} | base64 -d > {keys_dir}/agent.key
  chmod 600 {keys_dir}/agent.key
fi
""")

    if not steps:
        return True

    console.print("[dim]  converging server …[/dim]")
    result = _ssh(target, "\n".join(steps), timeout=600)
    if result.returncode != 0:
        console.print("[red]Setup failed.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-8:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    return True


def _remote_user(target: str) -> str:
    """The account the ssh session lands as, according to the server.

    Falls back to parsing the target only if the server cannot be asked, which
    keeps the `user@host` form working even on a machine without `id`.
    """
    result = _ssh(target, "id -un", timeout=30)
    name = (result.stdout or "").strip()
    if result.returncode == 0 and name:
        return name
    return target.split("@")[0]


def _enable(target: str, agent: str) -> bool:
    """Set the unit to start at boot.

    Separate from writing it: the unit's contents and whether systemd will
    start it after a reboot are two different facts, and only one of them is
    visible in the file.
    """
    result = _ssh(target, f"sudo systemctl enable {agent} >/dev/null 2>&1", timeout=60)
    if result.returncode != 0:
        console.print(f"[yellow]  {agent} will not start after a reboot: "
                      f"systemctl enable failed[/yellow]")
        return False
    return True


def _write_unit_if_changed(target: str, agent: str, entrypoint: str,
                           hostname: Optional[str] = None,
                           user: Optional[str] = None,
                           port: Optional[int] = None) -> bool:
    """Write the systemd unit only when its content differs.

    Rewriting it every deploy would mean a daemon-reload every deploy for no
    reason, and would hide whether a restart came from new code or a new unit.
    """
    # The ssh target's user owns everything under /srv/<agent> — it is the user
    # rsync wrote as — so it is the one the service should run as. The caller
    # resolves it once per deploy; falling back here keeps the old signature
    # working for direct callers.
    if user is None:
        user = _remote_user(target)
    wanted = _unit_text(agent, entrypoint, hostname, user=user, port=port)
    unit_path = f"/etc/systemd/system/{agent}.service"

    current = _ssh(target, f"cat {unit_path} 2>/dev/null", timeout=60)
    if current.returncode == 0 and current.stdout == wanted:
        # The unit is right, but being enabled is a separate fact about the
        # machine and this branch used to skip it — so enablement was decided
        # by whatever the first deploy did and never looked at again. A box
        # that had been disabled by hand stayed disabled through every later
        # deploy, each one printing the green success line, until a reboot
        # turned it into an outage nobody connected to a deploy weeks earlier
        # (#574). enable is idempotent and one round trip.
        return _enable(target, agent)

    console.print("[dim]  writing systemd unit …[/dim]")
    script = f"""
set -e
cat > /tmp/{agent}.service <<'UNITEOF'
{wanted}UNITEOF
sudo mv /tmp/{agent}.service {unit_path}
sudo systemctl daemon-reload
sudo systemctl enable {agent} >/dev/null 2>&1
"""
    result = _ssh(target, script, timeout=120)
    if result.returncode != 0:
        console.print("[red]Could not write the systemd unit.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-8:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    return True


CADDY_MARK = "# connectonion:"


def _caddy_stanza(agent: str, hostname: str, port: int) -> str:
    """One agent's block, tagged so a later deploy can find and replace it.

    Caddy gets and renews the certificate itself over HTTP-01, which is why 80
    has to be open even though nothing is served on it. `reverse_proxy` passes
    WebSocket upgrades through unchanged, so /ws needs no separate stanza — the
    agent's chat, Control Center pushes and remote exec all ride that one connection.
    """
    return f"""{CADDY_MARK}{agent}
{hostname} {{
	reverse_proxy 127.0.0.1:{port}
}}
"""


def _caddyfile_with(current: str, agent: str, hostname: str, port: int) -> str:
    """The Caddyfile with this agent's block set, and everyone else's kept.

    It used to hold exactly one block and be replaced wholesale, so deploying a
    second agent to a machine silently took the first one's hostname: the first
    agent kept running, on its own port, unreachable by the name it had been
    published under, with nothing said about it.

    Blocks are keyed by the marker comment rather than by the hostname, because
    the agent is the thing that owns a block — a hostname that changed hands
    would otherwise leave two blocks claiming it and Caddy serving whichever it
    read last.
    """
    kept, skipping = [], False
    for line in current.splitlines():
        if line.startswith(CADDY_MARK):
            skipping = line[len(CADDY_MARK):].strip() == agent
            if skipping:
                continue
        if skipping:
            if line.strip() == "}":
                skipping = False
            continue
        kept.append(line)

    body = "\n".join(kept).strip()
    return (body + "\n\n" if body else "") + _caddy_stanza(agent, hostname, port)


def _caddy_owner_of(caddyfile: str, hostname: str) -> Optional[str]:
    """Which agent's block already claims this hostname, if any."""
    agent = None
    for line in caddyfile.splitlines():
        if line.startswith(CADDY_MARK):
            agent = line[len(CADDY_MARK):].strip()
        elif line.strip().startswith(hostname + " ") or line.strip() == hostname + " {":
            return agent
    return None


def _ensure_caddy(target: str, agent: str, hostname: str, port: int) -> bool:
    """Install Caddy if absent, and point it at this agent.

    Installed here rather than by provisioning for the reason #318 settled: a
    machine registered by hand with `co server add` never went through
    provisioning, so this has to exist anyway — and doing it in both places is
    two implementations of one thing, reachable only by two differently-created
    machines.

    The config is written only when it differs, like the systemd unit: a reload
    on every deploy would hide whether the certificate work was actually caused
    by a change.
    """
    current = _ssh(target, "cat /etc/caddy/Caddyfile 2>/dev/null", timeout=60)
    existing = current.stdout if current.returncode == 0 else ""

    # The hostname belongs to the server, and a server has one. Whichever agent
    # claimed it keeps it: taking it silently is what used to happen, and it
    # left the first agent running and unreachable under the name it had been
    # published under.
    owner = _caddy_owner_of(existing, hostname)
    if owner and owner != agent:
        console.print(f"[yellow]  {hostname} already serves '{owner}'.[/yellow]")
        console.print(f"[dim]  '{agent}' is deployed and running on port {port}, "
                      f"reachable over ssh, but has no public name of its own — "
                      f"a server has one hostname. See openonion/connectonion#309.[/dim]")
        return True

    wanted = _caddyfile_with(existing, agent, hostname, port)
    if current.returncode == 0 and current.stdout == wanted and _caddy_running(target):
        return True

    console.print("[dim]  configuring https …[/dim]")
    script = f"""
set -e
if ! command -v caddy >/dev/null; then
  sudo apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -qq
  sudo apt-get install -y -qq caddy
fi
sudo mkdir -p /etc/caddy
cat > /tmp/Caddyfile <<'CADDYEOF'
{wanted}CADDYEOF
sudo mv /tmp/Caddyfile /etc/caddy/Caddyfile
sudo systemctl enable caddy >/dev/null 2>&1
sudo systemctl reload caddy 2>/dev/null || sudo systemctl restart caddy
"""
    result = _ssh(target, script, timeout=600)
    if result.returncode != 0:
        console.print("[red]Could not set up https.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-8:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    return True


def _caddy_running(target: str) -> bool:
    return _ssh(target, "systemctl is-active caddy", timeout=60).stdout.strip() == "active"


# Everything the author wrote ships, and `--delete` removes what they deleted.
# `.co/` gets two carve-outs, both because the server owns that data:
#
#   P .co/**       nothing under .co/ is ever *deleted* on the server. Identity,
#                  logs, admins.txt, provision.json and anything a future
#                  version writes there survive a deploy without being listed.
#   --exclude ...  identity and accumulated state are never *sent*, so a stale
#                  local copy cannot overwrite the live one.
#
# This replaced an include-list that named the `.co/` files worth carrying.
# That default — exclude unless remembered — lost `.co/skills/` in its first
# version and the agent's Control Center page in its second, and was silently dropping
# `host.yaml`, `OO.md` and `commands/` when this was written. Forgetting to
# carry config is invisible: the deploy succeeds and a different agent runs.
def _secret_excludes() -> list:
    """rsync --exclude pairs for everything the skills rule calls a secret."""
    from .skills_commands import SECRET_DIRS, SECRET_NAMES, SECRET_SUFFIXES

    patterns = sorted(SECRET_NAMES)
    patterns += [f"*{suffix}" for suffix in sorted(SECRET_SUFFIXES)]
    patterns += [f"{directory}/" for directory in sorted(SECRET_DIRS)]
    # An SSH private key outside .ssh/. Named rather than globbed: `id_*` would
    # also take id_generator.py, and rsync patterns cannot say "but not .pub".
    patterns += ["id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"]

    out = []
    for pattern in patterns:
        out += ["--exclude", pattern]
    return out


RSYNC_FILTERS = [
    "--filter", "P .co/**",
    # `.env` is a secret, not source. It reaches the server through
    # _sync_env(), as a root-owned 0600 file systemd reads — not as a
    # world-readable file that happens to land in the working directory.
    "--exclude", ".env",
    "--exclude", ".env.*",
    # Generated on the server, or written there over ssh by the deploy itself.
    # The protect rule above keeps them from being deleted; these keep a local
    # copy from overwriting them, which is the other half of the same rule.
    # `address.json` decides super-admin (trust/tools.py:328) and `admins.txt`
    # decides who may command the agent — a stale local copy of either is a
    # change of who is in charge, made silently by a deploy.
    "--exclude", ".co/keys/",
    "--exclude", ".co/address.json",
    "--exclude", ".co/admins.txt",
    # Which agent is serving under this key, and from which directory on
    # the operator's machine (#642). Shipping it puts a local absolute path
    # on the server and makes the deployed agent read the laptop's claim as
    # a collision on every start.
    "--exclude", ".co/served_by.json",
    "--exclude", ".co/provision.json",
    # The scheduler's record of what ran, and `co schedule pause` / `run`
    # (#1685). A laptop copy sent up would rewind the server's last runs, so
    # entries fire again, and undo a pause the operator set on the server.
    "--exclude", ".co/schedule-state.json",
    "--exclude", ".co/schedule-state.json.lock",
    "--exclude", ".co/schedule.tick.lock",
    # Existing b9-b11 Host watch queues may remain on disk after upgrade.
    # Never copy a laptop's private observations to a deployed agent.
    "--exclude", ".co/watch-state.sqlite3*",
    "--exclude", ".co/watch.consume.*.lock",
    # Everything else the running agent writes into `.co/` (#1694). Each of
    # these exists on a laptop that ever ran the agent, and rsync sends a file
    # that exists. Session history with its lock and sync epoch (the glob also
    # takes compaction's temp files); the signatures already used, which a
    # laptop's copy would reopen to replay; remote-browser leases and the
    # browser runtime holding its authkey and profile; files callers uploaded;
    # and contacts.txt, the callers onboarded by invite or payment on the server.
    # whitelist.txt and blocklist.txt are the same kind of file and are kept
    # too, by _rsync_filters() below rather than here, because
    # --push-trust-lists can send them on purpose (#1757).
    "--exclude", ".co/session_results.jsonl*",
    "--exclude", ".co/replay.sqlite3*",
    "--exclude", ".co/remote-browser-sessions.json",
    "--exclude", ".co/remote-browser-runtime/",
    "--exclude", ".co/uploads/",
    "--exclude", ".co/contacts.txt",
    "--exclude", ".co/requirements.sha256",
    "--exclude", ".co/logs/",
    "--exclude", ".co/evals/",
    "--exclude", ".co/sessions/",
    # No trailing slash: `.venv/` matches directories only, so a server that
    # keeps its venv behind a `.venv` symlink had it deleted by --delete (#1699).
    "--exclude", ".venv",
    "--exclude", ".git/",
    "--exclude", "__pycache__/",
    # Every other shape a credential takes, from the list `co skills copy`
    # already uses (#657, #658). The `.env` rule above is the same idea applied
    # to one filename; a project that keeps credentials.json, a *.pem or an
    # .aws/ at its root was handing them to rsync as ordinary source, to land at
    # 644 in a 755 tree.
    #
    # Derived rather than restated: two lists of "what is a secret" drift, and
    # the one that drifts is the one nobody is looking at. #658 is what that
    # looks like — the first pass named id_rsa and id_ed25519 and walked past
    # .ssh/id_ecdsa, so the rule became directory-shaped.
    *_secret_excludes(),
]


# Written by the author *and* by the running agent: an admin's block through
# the admin endpoint or `co trust` lands in the server's copy. Sent by default,
# the laptop's copy unblocked that caller on the next deploy and nothing said so
# (#1757). So the server's copy wins, a local one only fills in a list the
# server does not have yet, and --push-trust-lists replaces them on purpose.
TRUST_LISTS = (".co/whitelist.txt", ".co/blocklist.txt")


def _rsync_filters(project_dir: Path, push_trust_lists: bool = False) -> list[str]:
    """Framework safety rules plus the project's own deploy boundary.

    A path in the root ``.gitignore`` is neither transferred nor deleted on
    the server. That gives authors one familiar place to name generated caches
    and runtime state, and matches the cloud deploy path. Framework-owned
    secrets and state remain protected first, regardless of project rules.
    """
    filters = list(RSYNC_FILTERS)
    if not push_trust_lists:
        for path in TRUST_LISTS:
            filters += ["--exclude", path]
    gitignore = project_dir / ".gitignore"
    if gitignore.is_file():
        filters.extend(["--exclude-from", str(gitignore)])
    return filters


def _trust_list_seed_filters(project_dir: Path) -> list[str]:
    """The second rsync pass: only the trust lists, only where the server has none.

    `--ignore-existing` is what makes it a seed. Without this pass a first
    deploy would leave a new server with no blocklist at all, which is the
    permissive direction. The project's rules still apply first, so a list the
    author gitignored is not sent here either.
    """
    only = ["--include", ".co/"]
    for path in TRUST_LISTS:
        only += ["--include", path]
    return ["--ignore-existing", *_rsync_filters(project_dir, push_trust_lists=True),
            *only, "--exclude", "*"]


def _agent_account(agent_identity: dict) -> Optional[dict]:
    """Authenticate as the agent, so the server bills the agent.

    `/api/v1/auth` creates an account for any key that authenticates, so this
    both mints a token and, on a first deploy, opens the agent's account. The
    email comes from the response rather than being computed here: the backend
    is authoritative about the mailbox it actually routes, and the local
    fallback format has not always agreed with it.
    """
    import time

    import requests
    from nacl.signing import SigningKey

    from ...backend import backend_url

    public_key = agent_identity["address"]
    timestamp = int(time.time())
    message = f"ConnectOnion-Auth-{public_key}-{timestamp}"
    signature = SigningKey(agent_identity["key_bytes"]).sign(
        message.encode()).signature.hex()

    try:
        response = requests.post(
            f"{backend_url()}/api/v1/auth",
            json={"public_key": public_key, "signature": signature,
                  "message": message},
            timeout=15,
        )
    except requests.exceptions.RequestException:
        return None
    if response.status_code != 200:
        return None

    data = response.json()
    token = data.get("token")
    if not token:
        return None
    email = ((data.get("user") or {}).get("email") or {}).get("address")
    return {
        "OPENONION_API_KEY": token,
        "AGENT_ADDRESS": public_key,
        "AGENT_EMAIL": email or agent_email(public_key),
        "IS_EMAIL_ACTIVE": "true",
    }


REMOTE_ACCOUNT_MARKER = "CONNECTONION_REMOTE_ACCOUNT="


def _remote_agent_account(target: str, agent: str) -> Optional[dict]:
    """Authenticate the identity held by the server, without exporting its key.

    The server may already have a legacy, rotated, or ``--own-identity`` key.
    Running the signing step in its venv makes that key authoritative. Only its
    public address and newly issued account metadata cross the SSH boundary.

    Returns ``None`` when the key cannot be loaded or authenticated. Callers
    must then omit all identity/account environment variables rather than pair
    one identity's private key with another identity's account.
    """
    co_dir = f"{SRV}/{agent}/.co"
    script = f"""
import json
import re
from pathlib import Path

from connectonion import address
from connectonion.cli.commands.deploy_to_server import _agent_account

identity = address.load(Path({co_dir!r}))
result = None
if identity:
    account = _agent_account({{
        'address': identity['address'],
        'key_bytes': bytes(identity['signing_key']),
    }})
    result = {{'address': identity['address'], 'account': account}}
print({REMOTE_ACCOUNT_MARKER!r} + json.dumps(result))
"""
    encoded = base64.b64encode(script.encode()).decode()
    python = f"{SRV}/{agent}/.venv/bin/python"
    runner = f"import base64; exec(base64.b64decode({encoded!r}))"
    command = f"{python} -c {shlex.quote(runner)}"
    response = _ssh(target, command, timeout=60)
    if response.returncode != 0:
        return None

    for line in reversed(response.stdout.splitlines()):
        if line.startswith(REMOTE_ACCOUNT_MARKER):
            try:
                result = json.loads(line[len(REMOTE_ACCOUNT_MARKER):])
            except json.JSONDecodeError:
                return None
            if not isinstance(result, dict):
                return None
            address = result.get("address")
            account = result.get("account")
            if account is not None and not isinstance(account, dict):
                return None
            if account and account.get("AGENT_ADDRESS") != address:
                return None
            return result
    return None


def _env_for_server(env_vars: dict, agent: str,
                    agent_account: Optional[dict] = None) -> dict:
    """The project's `.env`, corrected for the machine it is going to.

    `AGENT_CONFIG_PATH` is written by `co init` as an absolute path to the
    author's own `~/.co`. Shipped verbatim it names a directory that does not
    exist on the server, and `useful_tools/gmail.py`, `outlook.py`, `gdrive.py`
    and `google_calendar.py` all build their `keys.env` path from it — so those
    tools fail there rather than falling back. The Cloud path already rewrites
    it to `/app/.co`; this is the same correction for `/srv/<agent>/.co`.

    The identity lines are dropped for a different reason: they are true of the
    developer, and `co init` puts them there on purpose so the project runs as
    its author locally. The server has its own key, so shipping them makes the
    deployed agent send mail as its author and bill its author's account, with
    nothing failing. `agent_account` is the replacement, derived from the key
    the server will actually hold.
    """
    out = {k: v for k, v in env_vars.items() if not is_operator_identity(k)}
    if out.get("AGENT_CONFIG_PATH"):
        out["AGENT_CONFIG_PATH"] = f"{SRV}/{agent}/.co"
    if agent_account:
        out.update(agent_account)
    return out


def _sync_env(target: str, agent: str, project_dir: Path,
              agent_account: Optional[dict] = None) -> bool:
    """Write the project's secrets where systemd can read them and nobody else.

    Sent over ssh rather than rsync, to a path outside the rsync root: the file
    is owned by root at 0600, so `co call`'s remote exec — which runs as the
    service user — cannot read it back out, and `--delete` cannot overwrite a
    key that was rotated on the server.
    """
    from ...environment import deployment_environment
    env_vars = _env_for_server(
        deployment_environment(),
        agent, agent_account)

    # A newline inside a value would end the KEY=VALUE line and turn the rest
    # into junk entries. Say so rather than write a file that looks fine.
    multiline = [k for k, v in env_vars.items() if v is not None and "\n" in v]
    for key in multiline:
        console.print(f"[yellow]  skipping {key}: multi-line values are not "
                      f"supported in an EnvironmentFile[/yellow]")
    env_vars = {k: v for k, v in env_vars.items()
                if v is not None and k not in multiline}

    body = "".join(f"{k}={v}\n" for k, v in env_vars.items())
    dest = ENV_FILE_TEMPLATE.format(agent=agent)

    # base64 over the wire so no value is ever shell syntax. A heredoc would be
    # terminated early by a value that happened to equal the delimiter, and the
    # remainder of the file would then run as commands — under sudo.
    payload = base64.b64encode(body.encode("utf-8")).decode("ascii")

    action = "writing secrets" if env_vars else "clearing stale account metadata"
    console.print(f"[dim]  {action} … ({len(env_vars)} keys)[/dim]")
    result = _ssh(target, f"""
sudo mkdir -p {shlex.quote(str(Path(dest).parent))}
printf %s {shlex.quote(payload)} | base64 -d | sudo tee {shlex.quote(dest)} >/dev/null
sudo chmod 600 {shlex.quote(dest)}
""", timeout=120)
    if result.returncode != 0:
        console.print("[red]Could not write the env file.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-5:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    return True


def _sync_code(target: str, agent: str, project_dir: Path,
               push_trust_lists: bool = False) -> bool:
    """rsync the project, carrying everything the author wrote and deleting
    nothing the server owns.

    `--delete` removes code files deleted locally, which is wanted. It stops at
    `.co/`, where the server keeps the agent's identity, its logs, the admins
    list and the convergence marker — data the project has never heard of and
    an include-list could not enumerate.

    What the author writes under `.co/` — `host.yaml`, `OO.md`, `skills/`,
    `commands/`, `control_center.html` — is not state. It is what makes this agent
    this agent, so it ships like the rest of the tree. `host.yaml` in particular
    carries the permission whitelist and the port: without it the agent runs on
    template defaults behind a proxy pointed at the wrong port, and reports
    success either way.

    The project's root `.gitignore` is also authoritative: ignored paths are
    neither copied from the laptop nor deleted on the server. Put generated
    runtime state there when it lives inside the project root.

    See RSYNC_FILTERS for the framework rules and why the default is "carry",
    and TRUST_LISTS for the two files where the server's copy wins.
    """
    from .server_commands import _identity as _ssh_identity

    def rsync(filters: list) -> bool:
        result = subprocess.run(
            [
                "rsync", "-az", *filters,
                "-e", " ".join(["ssh", "-o", "BatchMode=yes",
                                "-o", "StrictHostKeyChecking=accept-new",
                                *_ssh_identity(target)]),
                f"{project_dir}/",
                f"{target}:{SRV}/{agent}/",
            ],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if result.returncode != 0:
            console.print("[red]rsync failed.[/red]")
            for line in (result.stderr or result.stdout).strip().splitlines()[-8:]:
                console.print(f"  [dim]{line}[/dim]")
        return result.returncode == 0

    console.print("[dim]  syncing code …[/dim]")
    if not rsync(["--delete", *_rsync_filters(project_dir, push_trust_lists)]):
        return False
    local_lists = [path for path in TRUST_LISTS if (project_dir / path).is_file()]
    if local_lists and not push_trust_lists:
        if not rsync(_trust_list_seed_filters(project_dir)):
            return False
        # Said, because an author who edited a list and deployed would otherwise
        # believe the change is live.
        console.print(f"[dim]  kept the server's {', '.join(local_lists)} — a local copy only "
                      f"fills in one the server lacks; --push-trust-lists replaces them[/dim]")

    # Every deploy, not only when the unit changes: the files have to belong
    # to the user the service runs as. An agent that ran as root before left
    # root-owned logs and state behind, and the first thing the unprivileged
    # process does is fail to write its own log —
    # PermissionError: [Errno 13] Permission denied: '.co/logs/oo.log'
    #
    # And the result is checked, because this step exists to prevent a specific
    # failure and used to discard whether it happened. A box where sudo wants a
    # password reported a successful deploy and an agent that broke on its first
    # write — and, since #585, on its first read of a trust list, with an error
    # naming a file whose real cause was this line.
    chown = _ssh(target, f"sudo chown -R {_remote_user(target)}: {SRV}/{agent}",
                 timeout=120)
    if chown.returncode != 0:
        console.print("[red]chown failed — the deployed files may still be "
                      "root-owned, and the agent cannot read or write them.[/red]")
        for line in (chown.stderr or chown.stdout).strip().splitlines()[-4:]:
            console.print(f"  [dim]{line}[/dim]")
        return False

    return True


def _requirements_pin_connectonion(requirements: Path) -> Optional[str]:
    """The line in requirements.txt that chooses a connectonion build, if any.

    A pre-release wheel next to the project, a direct URL, an exact `==`: each
    says "this build, not whichever the CLI happens to be". The CLI's own pin
    then ran after it and replaced it — 1.8.0a5 was asked for, 1.7.0 was
    installed, and nothing in the output said so (#1375). A bare name or a
    range chooses nothing, and there the CLI's pin is still the right default.
    """
    if not requirements.exists():
        return None
    for raw in requirements.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        lowered = line.lower()
        if "connectonion" not in lowered or lowered.startswith("#"):
            continue
        name = re.split(r"[\s<>=!~\[@;]", lowered.lstrip("-e ").strip(), maxsplit=1)[0]
        if name == "connectonion":
            if "==" in lowered or "@" in lowered:
                return line
            continue  # bare or a range: choose nothing
        # A file or URL naming a connectonion build: ./connectonion-1.8.0a5-py3-none-any.whl,
        # https://…/connectonion-1.8.0.tar.gz, git+https://…/connectonion, -e ../connectonion
        if "/" in lowered or lowered.endswith((".whl", ".tar.gz", ".zip")):
            return line
    return None


def _install_deps_if_changed(target: str, agent: str, project_dir: Path,
                             skill_requirements=None) -> bool:
    """pip install when requirements.txt changed, or when this CLI is a new
    version of connectonion than the one that last installed.

    Reinstalling every deploy would make a one-line code change take minutes,
    so the file's hash decides. But `connectonion` in requirements.txt is an
    unpinned line that never changes, so its hash never changed either — and a
    server kept whatever version it was first deployed with, forever. 1.5.6 went
    out fixing every agent that called itself `oo`, and a redeploy from a 1.5.6
    laptop left 1.5.5 running on the box.

    So the stamp carries the CLI's version too. Upgrading the CLI and
    redeploying is what an operator does to ship a fix, and now that is what it
    does.
    """
    from ... import __version__

    requirements = project_dir / "requirements.txt"
    skill_python = tuple(getattr(skill_requirements, "python", ()))
    if not requirements.exists() and not skill_python:
        return True

    digest_input = requirements.read_bytes() if requirements.exists() else b""
    if skill_python or getattr(skill_requirements, "skills", ()):
        digest_input += b"\nskills:" + skill_requirements.digest.encode()
    digest = hashlib.sha256(
        digest_input + b"\ncli:" + __version__.encode()
    ).hexdigest()
    stamp = f"{SRV}/{agent}/.co/requirements.sha256"

    current = _ssh(target, f"cat {stamp} 2>/dev/null", timeout=60)
    if current.returncode == 0 and current.stdout.strip() == digest:
        return True

    console.print("[dim]  installing dependencies …[/dim]")
    project_pin = _requirements_pin_connectonion(requirements)
    root_install = (
        f"{SRV}/{agent}/.venv/bin/pip install -q -U -r requirements.txt\n"
        if requirements.exists() else ""
    )
    skill_install = ""
    if skill_python:
        quoted = " ".join(shlex.quote(requirement) for requirement in skill_python)
        skill_install = f"{SRV}/{agent}/.venv/bin/pip install -q -U {quoted}\n"

    install_command = (
        # From the project directory, because a requirements.txt is allowed to
        # name things relative to itself — a local wheel, `-e .`, a nested
        # `-r requirements-dev.txt`. Run from the login shell's home instead and
        # pip resolves those against /home/<user> and reports a file that is
        # plainly there as missing.
        f"set -e\n"
        f"cd {SRV}/{agent}\n"
        # -U, because pip leaves an already-satisfied requirement alone.
        # Measured: a venv on 1.5.4 with `connectonion` unpinned stayed on 1.5.4
        # through `pip install -r`, and moved to 1.5.6 only with -U. Without it
        # the reinstall this function just decided to do would change nothing.
        + root_install
        + skill_install
        # Then the runtime, by name and version.
        #
        # -U asks the index for "newest", which is a race with our own release:
        # a deploy run minutes after 1.5.7 was published installed 1.5.6, because
        # that is what the index served at that moment. Measured, not theorised —
        # the same server took 1.5.7 when asked for it directly a minute later.
        #
        # The pin also fixes the reverse skew: an older CLI deploying onto a
        # server that resolves a *newer* connectonion than the one writing the
        # systemd unit and the .co/ layout it will read.
        #
        # Unless the project chose a build itself (#1375): then its line stands.
        + ("" if project_pin else
           f"{SRV}/{agent}/.venv/bin/pip install -q "
           f"{shlex.quote('connectonion==' + __version__)}\n")
        # Say what is actually installed, whoever chose it.
        + f"echo \"connectonion $({SRV}/{agent}/.venv/bin/pip show connectonion "
        f"| sed -n 's/^Version: //p')\"\n"
        # This is the realized state, not another copy of what was requested.
        # It is written only after every install succeeds, so a failed deploy
        # leaves the old digest in place and the next deploy retries.
        f"{SRV}/{agent}/.venv/bin/pip freeze --all > "
        f"{SRV}/{agent}/.co/skill-requirements.realized.txt\n"
        # Last, and only if everything above succeeded — `set -e` is what makes
        # that true. The stamp is the claim "this server is current for this
        # CLI", and a deploy that could not converge must not leave that claim
        # behind: the next deploy would match it, skip the install, and freeze
        # the mismatch for good.
        f"printf '%s' {shlex.quote(digest)} > {stamp}"
    )
    result = _ssh(target, install_command, timeout=900)
    if result.returncode != 0:
        console.print("[red]pip install failed.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-12:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    installed = next((line.split(" ", 1)[1] for line in (result.stdout or "").splitlines()
                      if line.startswith("connectonion ")), "?")
    why = (f"requirements.txt chose it: {project_pin}" if project_pin
           else f"pinned to this CLI's {__version__}")
    console.print(f"  [dim]connectonion {installed} on the server ({why})[/dim]")
    return True


def _restart(target: str, agent: str, port: int) -> bool:
    """Restart, then confirm the new unit is up and the agent answers.

    `systemctl restart` returns 0 for a unit that starts and immediately dies,
    so the watch is the real test. On failure show journald rather than an exit
    code — the traceback is what the operator needs.
    """
    console.print("[dim]  restarting …[/dim]")
    # When the unit last became active, read before the restart: the watch only
    # counts a unit that became active after it (#3016).
    result = _ssh(target, f"before=$(systemctl show -p ActiveEnterTimestampMonotonic --value {agent}); "
                          f'sudo systemctl restart {agent} && echo "before=$before"', timeout=120)
    if result.returncode != 0:
        console.print("[red]Restart failed.[/red]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-8:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    before = _facts(result.stdout).get("before") or "0"
    watch = _watch_script(agent, port, before)
    status = _ssh(target, watch, timeout=STARTUP_TIMEOUT_SECONDS + 60)
    if "verdict=" not in status.stdout:
        # The watch only reads state, so asking again is safe. A dropped
        # connection is not an answer about the agent.
        status = _ssh(target, watch, timeout=STARTUP_TIMEOUT_SECONDS + 60)
    if "verdict=" not in status.stdout:
        error = (status.stderr or "").strip().splitlines()[-1:] or [f"ssh exit {status.returncode}"]
        console.print(f"[red]could not watch {agent} start: {error[0]}[/red]")
        console.print(f"[dim]  the restart went through; check the server: co server check <name>, "
                      f"then systemctl status {agent}[/dim]")
        return False
    facts = _facts(status.stdout)
    if facts["verdict"] != "up":
        console.print(f"[red]{agent} {_why_not_up(facts, port)}.[/red]")
        logs = _ssh(target, f"sudo journalctl -u {agent} -n 20 --no-pager", timeout=60)
        for line in logs.stdout.strip().splitlines()[-20:]:
            console.print(f"  [dim]{line}[/dim]")
        return False
    return True


def _facts(stdout: str) -> dict:
    return dict(word.split("=", 1) for word in stdout.split() if "=" in word)


def _watch_script(agent: str, port: int, before: str) -> str:
    """Watch the restarted unit until it has stayed up and answers /info, or give up.

    Asking once is not a test. Restart=always means a unit that dies on import
    is "active" in the moment right after the restart and again after every
    crash, and the restart resets NRestarts, so a single delayed look is a race
    against however long the agent takes to fail. So: fail the moment it
    restarts itself; call it up only once the unit that became active after the
    restart has been up for the stable period and /info answers on its port.
    The probe is python3, the agent's own runtime, so it is on every server.
    """
    probe = (f'python3 -c "import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=3)" '
             f"http://127.0.0.1:{port}/info >/dev/null 2>&1")
    return (
        f"start=$(date +%s); new=no; info=no\n"
        f"while [ $(( $(date +%s) - start )) -lt {STARTUP_TIMEOUT_SECONDS} ]; do\n"
        f"  state=$(systemctl is-active {agent})\n"
        f"  restarts=$(systemctl show -p NRestarts --value {agent})\n"
        f"  entered=$(systemctl show -p ActiveEnterTimestampMonotonic --value {agent})\n"
        f'  if [ "$restarts" != "0" ] || [ "$state" = failed ]; then\n'
        f'    echo "verdict=crashed restarts=$restarts state=$state"; exit 0\n'
        f"  fi\n"
        f'  if [ "${{entered:-0}}" -gt "{before}" ]; then new=yes; fi\n'
        f'  if [ "$state" = active ] && [ $new = yes ] && '
        f"[ $(( $(date +%s) - start )) -ge {STARTUP_STABLE_SECONDS} ]; then\n"
        f'    if {probe}; then echo "verdict=up"; exit 0; fi\n'
        f"  fi\n"
        f"  sleep 1\n"
        f"done\n"
        f'if [ "$(systemctl is-active {agent})" = active ] && [ $new = yes ] && {probe}; then '
        f'echo "verdict=up"; exit 0; fi\n'
        f'echo "verdict=never-started state=$(systemctl is-active {agent}) new=$new '
        f'info=$(if {probe}; then echo answered; else echo no; fi)"'
    )


def _why_not_up(facts: dict, port: int) -> str:
    """What the watch saw, in words: a crash, or what was still missing when it gave up."""
    if facts["verdict"] == "crashed":
        return f"crashed and is being restarted ({facts.get('restarts')} time(s) so far)"
    seen = [f"unit {facts.get('state') or 'unknown'}"]
    if facts.get("new") != "yes":
        seen.append("not restarted: still the unit from before the restart")
    if facts.get("info") != "answered":
        seen.append(f"/info on port {port} did not answer")
    return f"never came up within {STARTUP_TIMEOUT_SECONDS} s ({'; '.join(seen)})"


def _record_port(target: str, agent: str, port: int) -> None:
    """Write down the port this agent keeps, and say so if that did not work.

    `_port_for` reads this file on the next deploy. When it is missing the port
    is probed again — and the old one is now held by the running agent, so a
    different one is chosen, Caddy is rewritten to follow, and the operator
    reads "8000 is taken on this machine" every deploy with no cause they can
    find. The port climbs by one each time.

    Not an outage, so not a reason to fail the deploy. Worth one line.
    """
    result = _ssh(
        target,
        f"mkdir -p {SRV}/{agent}/.co && echo {port} > {SRV}/{agent}/.co/port",
        timeout=60,
    )
    if result.returncode != 0:
        console.print(f"[yellow]could not record port {port} on the server — "
                      f"the next deploy will choose a new one[/yellow]")
        for line in (result.stderr or result.stdout).strip().splitlines()[-2:]:
            console.print(f"  [dim]{line}[/dim]")


def _mark_provisioned(target: str, agent: str) -> None:
    from ... import __version__
    marker = json.dumps({"schema": PROVISION_SCHEMA,
                         "provisioned_by": f"connectonion {__version__}"})
    _ssh(target, f"printf '%s' {shlex.quote(marker)} > {SRV}/{agent}/.co/provision.json",
         timeout=60)


def handle_deploy_to(server: str, project_dir: Optional[Path] = None,
                     own_identity: bool = False, push_trust_lists: bool = False,
                     new: bool = False) -> bool:
    """co deploy --to <server>:  ensure(setup) → sync code → restart."""
    from ...project import project_root

    project_dir = Path(project_dir).resolve() if project_dir else project_root()

    # Checked here rather than discovered inside subprocess.run, which raises
    # FileNotFoundError and prints a traceback — for the one failure a person can
    # fix in a sentence. `co server add` has always checked; this path did not,
    # and it is the one that runs after the server is already paid for.
    for binary in ("ssh", "rsync"):
        if not shutil.which(binary):
            console.print(f"\n[red]No {binary} binary found on PATH.[/red]")
            console.print(f"[dim]co deploys through your own {binary}, so it needs "
                          f"one installed.[/dim]\n")
            return False

    entry = load_server(server)
    if not entry:
        console.print(f"\n[red]No server named '{server}'.[/red]")
        console.print("[cyan]co server ls[/cyan] to see what is registered, or "
                      "[cyan]co server add[/cyan] to register one.\n")
        return False

    project = _read_project(project_dir)
    if not project:
        return False

    target = entry["ssh"]
    agent, entrypoint = project["name"], project["entrypoint"]
    # Recorded by `co server new`. A server registered by hand with
    # `co server add` has none, and then the deploy simply does not set up https
    # — there is no name to get a certificate for, and inventing one would fail
    # the challenge rather than fail honestly.
    hostname = entry.get("hostname")

    if not (project_dir / entrypoint).exists():
        console.print(f"[red]Entrypoint not found: {entrypoint}[/red]")
        console.print(f"[dim]Set 'entrypoint' in {project_dir / '.co' / 'host.yaml'}[/dim]")
        return False

    from ...skill_deploy import collect_deploy_skill_requirements

    skill_requirements = collect_deploy_skill_requirements(project_dir)
    if skill_requirements.unsupported:
        console.print("[red]Required skill dependencies cannot be realized automatically:[/red]")
        for requirement in skill_requirements.unsupported:
            console.print(f"  [red]✗[/red] {requirement}")
        return False

    console.print(f"\n[bold]{agent}[/bold] → [cyan]{server}[/cyan] [dim]({target})[/dim]")
    _warn_about_skills_left_behind(project_dir)

    provision = _read_provision(target, agent)
    from .server_commands import _ssh_public_lines

    # Both keys, so this deploy is also the backfill: a machine provisioned
    # before the per-server key existed gets that line appended here, without
    # the operator having to run anything.
    ssh_public_lines = _ssh_public_lines(server)
    deployer_address = _deployer_address()

    # An agent that will be handed to a customer must have an identity its author
    # cannot derive — otherwise the author holds the customer's private key,
    # whatever they intend. `--own-identity` means "mint it on the machine, and
    # I accept that only this machine can ever be it."
    agent_identity = None if own_identity else derived_agent_identity(agent)

    # Only a first deploy under this name can make a second copy, and only before
    # anything is written is stopping free.
    if not new and not provision.get("schema"):
        found = _already_there(target, agent, project_dir,
                               agent_identity["address"] if agent_identity else None)
        if found:
            _say_it_is_already_there(target, server, agent, found)
            return False

    if agent_identity:
        console.print(f"  [dim]identity {agent_identity['address'][:16]}… "
                      f"(derived from your recovery phrase)[/dim]")

    if not _ensure_setup(target, agent, entrypoint, provision.get("schema", 0),
                         ssh_public_lines, deployer_address,
                         agent_identity=agent_identity):
        return False
    if not _sync_code(target, agent, project_dir, push_trust_lists):
        return False

    if not _install_deps_if_changed(target, agent, project_dir, skill_requirements):
        return False

    # Authenticate on the machine that holds the live private key. The key may
    # be the one just derived above, or a legacy/rotated/--own-identity key that
    # _ensure_setup deliberately preserved. In every case the remote key wins.
    remote_identity = _remote_agent_account(target, agent)
    agent_account = remote_identity.get("account") if remote_identity else None
    if agent_account:
        remote_address = remote_identity["address"]
        if agent_identity and remote_address != agent_identity["address"]:
            console.print(f"  [dim]identity {remote_address[:16]}… "
                          "(existing server identity)[/dim]")
        console.print(f"  [dim]account {agent_account['AGENT_EMAIL']} — "
                      f"the agent's own[/dim]")
    else:
        known = remote_identity.get("address") if remote_identity else None
        suffix = f" {known[:16]}…" if known else ""
        console.print(f"[yellow]  could not authenticate the server identity{suffix} — "
                      "deploying without account metadata[/yellow]")
    if not agent_account:
        console.print(f"[dim]  ssh to the server and run [cyan]cd {SRV}/{agent} && "
                      "co auth[/cyan]; co/* models need an authenticated account[/dim]")
    if not _sync_env(target, agent, project_dir, agent_account):
        return False
    # Decided on the server, where the answer lives, and recorded so a redeploy
    # keeps it — the Caddyfile points at this number.
    port = _port_for(target, agent, project["port"])
    if port != project["port"]:
        console.print(f"  [dim]port {port} — 8000 is taken on this machine[/dim]")
    _record_port(target, agent, port)

    if hostname and not _ensure_caddy(target, agent, hostname, port):
        return False
    # Once per deploy: the unit and the ownership fix-up both need it, and it
    # costs an ssh round trip.
    user = _remote_user(target)
    if not _write_unit_if_changed(target, agent, entrypoint, hostname, user=user,
                                  port=port):
        return False
    if not _restart(target, agent, port):
        return False

    _mark_provisioned(target, agent)

    console.print(f"\n[green]✓ {agent} is running on {server}[/green]")
    if hostname:
        console.print(f"  [cyan]https://{hostname}[/cyan] "
                      f"[dim]— the certificate lands within a minute of first boot[/dim]")
    console.print(f"[dim]  state: {SRV}/{agent}/.co/  — untouched by deploys[/dim]")
    if deployer_address:
        console.print(f"[dim]  admin: {deployer_address[:16]}…  (your key)[/dim]")
    # The command goes last: it is the line a reader acts on.
    console.print(f"[dim]  logs:  co server ssh {server} 'journalctl -u {agent} -f'[/dim]")
    console.print()
    return True


def _deployer_address() -> Optional[str]:
    """The operator's own agent address — the public half only, never the key.

    This is what the deployed agent will accept admin commands from. Returns None
    when there is no local identity; the deploy proceeds, and the agent simply has
    no reachable admin, which is the state before this existed.
    """
    from ... import address
    from .keys_commands import _find_co_dir

    co_dir = _find_co_dir()
    if not co_dir:
        return None
    data = address.load(co_dir)
    return data.get("address") if data else None
