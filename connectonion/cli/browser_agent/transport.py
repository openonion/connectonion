r"""
Purpose: Cross-platform IPC primitives for the browser daemon/client so `co browser` runs natively on Windows (named pipes) as well as macOS/Linux (Unix sockets) — no WSL.
LLM-Note:
  Dependencies: imports from [os, time, getpass, subprocess, tempfile, hashlib, binascii, threading, multiprocessing.connection, pathlib | lazy: fcntl/msvcrt, ctypes] | imported by [browser_agent/daemon.py, browser_agent/client.py] | tested by [tests/unit/test_transport.py, tests/e2e/cli/test_browser_daemon.py]
  Data flow: daemon/client call default_address() for the ordinary endpoint or namespaced_address() for a short hashed private endpoint → POSIX returns a Unix-socket filesystem path, Windows returns a per-user named pipe \\.\pipe\co-browser-<hash> | pid_path()/lock_path() resolve filesystem sidecars | Windows wire: win_listener() creates the pipe WITHOUT an authkey and accept_authenticated() runs the mutual HMAC challenge under a hard deadline before the daemon submits the connection to its asyncio runtime; win_connect() is a normal authenticated mpc.Client | POSIX binding is handed to asyncio.start_unix_server after the same stale-owner checks
  State/Effects: default_address()/_sidecar_dir() may mkdir the runtime dir (and chmod 0700 on POSIX — the socket dir IS the POSIX trust boundary, so a chmod failure raises loudly) | load_or_create_authkey() creates a 0600 key file in the sidecar dir (only used on Windows) and atomically replaces a persistently-corrupt one | acquire_singleton_lock() holds an OS lock (fcntl.flock POSIX / msvcrt.locking Windows) for the daemon's lifetime, released by the OS on death | spawn_detached() launches the daemon fully detached
  Integration: exposes IS_WINDOWS, AuthenticationError (= mpc's class), HANDSHAKE_TIMEOUT, default_address() (where a new daemon binds), running_address() (what a client dials: the stable address, or an older client's address while its daemon runs), namespaced_address(), ensure_endpoint_parent(), pid_path(), lock_path(), load_or_create_authkey(), pid_alive(), acquire_singleton_lock(), spawn_detached(), win_listener(), win_connect(), bounded_io(), accept_authenticated() | daemon.py owns asyncio admission/backpressure; this module preserves native platform security and blocking-pipe primitives
  Performance: all helpers are cheap local ops | authkey is a 64-byte file read | bounded_io adds one short-lived thread per bounded pipe operation (handshake/read/reply — never touches Playwright)
  Errors: acquire_singleton_lock returns None when the lock is held (caller exits 0) | pid_alive treats EPERM/access-denied as ALIVE (the pid exists — same lesson as browser.py's _pid_alive) | load_or_create_authkey converges on ONE key under the O_EXCL create race, atomically replaces a file that stays invalid past the writers' microsecond window, and RAISES if no valid key can be produced — it never falls back to a fixed key, which would silently disable authentication | bounded_io raises TimeoutError on deadline (after closing the connection so the helper unblocks) and re-raises the operation's own exception otherwise | accept_authenticated returns None on a bad key, a stalled handshake, or a vanished client (the daemon keeps serving); a closed listener still raises out of accept() so a dying daemon exits instead of spinning
"""

import binascii
import getpass
import hashlib
import multiprocessing.connection as mpc
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

IS_WINDOWS = os.name == "nt"

# The class mpc raises when the HMAC challenge fails — re-exported so callers write
# `except transport.AuthenticationError:` without importing multiprocessing themselves.
AuthenticationError = mpc.AuthenticationError

# The mutual HMAC handshake is three tiny local messages — normally sub-millisecond.
# The deadline exists for a client that connects and then stalls mid-challenge.
HANDSHAKE_TIMEOUT = 10.0
_SHORT_RUNTIME_ROOT = Path("/tmp")
_RUN_USER_ROOT = Path("/run/user")  # systemd-logind: one 0700 dir per uid


def _current_user() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):  # stripped service env: no env vars and no pwd entry
        return "user"


# One address per user, however the process was started. The endpoint has
# moved twice for the same reason: it was read from session variables, and
# which variables a process has depends on how its user logged in.
#
#   before #1475:  $XDG_RUNTIME_DIR/co, else $TMPDIR/co-<user>
#                  (cron has neither, so it started a second daemon)
#   #1475:         $XDG_RUNTIME_DIR/co, else /run/user/<uid>/co, else the
#                  per-user temp dir
#                  (an `ssh` login without pam_systemd has no /run/user/<uid>,
#                  a desktop session does — two daemons again, one profile)
#
# Now no variable is consulted. Linux uses the literal /tmp (not $TMPDIR) and
# macOS the per-user temp dir the OS reports (what $TMPDIR is *meant* to hold,
# but a profile can set TMPDIR to anything). The directory is scoped by user
# name and chmod 0700, which fails loudly if someone else created it first.
#
# Daemons started by an older client still sit at the old addresses, and a
# client that cannot see them spawns a rival over the same profile and leaves
# the old one unreachable by `close`. running_address() follows them there.
_CS_DARWIN_USER_TEMP_DIR = 65537  # <unistd.h>; Python's confstr has no name for it
_IS_DARWIN = sys.platform == "darwin"
_STABLE_TEMP_ROOT = Path("/tmp")


def _darwin_user_temp_dir() -> Path:
    return Path(os.confstr(_CS_DARWIN_USER_TEMP_DIR))


def _user_temp_dir() -> Path:
    """The per-user parent of the endpoint dir. Reads no environment variable."""
    return _darwin_user_temp_dir() if _IS_DARWIN else _STABLE_TEMP_ROOT


def _endpoint_dir() -> Path:
    return _user_temp_dir() / f"co-{_current_user()}"


def _legacy_endpoint_dirs() -> list[Path]:
    """Where older clients put the ordinary daemon, most recent layout first."""
    dirs = []
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        dirs.append(Path(runtime) / "co")
    if not _IS_DARWIN:
        dirs.append(_RUN_USER_ROOT / str(os.getuid()) / "co")
    tmpdir = os.environ.get("TMPDIR")
    if tmpdir:
        dirs.append(Path(tmpdir) / f"co-{_current_user()}")
    dirs.append(Path(tempfile.gettempdir()) / f"co-{_current_user()}")
    stable = _endpoint_dir()
    seen, out = set(), []
    for d in dirs:
        if d != stable and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def _is_private_dir(path: Path) -> bool:
    """Ours and closed to everyone else: the only kind of dir we trust a socket in.

    An old address is followed without having created it, so it must pass the
    check the 0700 chmod enforces for the current one — otherwise another local
    user could plant a socket where an old client used to look.
    """
    try:
        st = path.lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
            and st.st_mode & 0o077 == 0)


def _owner_running(address: str) -> bool:
    try:
        raw = Path(pid_path(address)).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return raw.isdigit() and pid_alive(int(raw))


def running_address() -> str:
    """The address a client should use: the stable one, or an old one in use.

    The stable address wins whenever its daemon is running or no older daemon
    is. A daemon started by an older client at an old address is used — and so
    can be closed — until it exits; the next one starts at the stable address.
    """
    stable = default_address()
    if IS_WINDOWS or os.environ.get("CO_BROWSER_SOCK") or _owner_running(stable):
        return stable
    for d in _legacy_endpoint_dirs():
        candidate = str(d / "browser.sock")
        if (_is_private_dir(d) and os.path.exists(candidate)
                and _owner_running(candidate)):
            return candidate
    return stable


def _sidecar_dir() -> Path:
    r"""A real filesystem directory for .pid/.lock/authkey sidecars.

    A Windows named-pipe address (\\.\pipe\...) is not a filesystem path, so the
    sidecars cannot sit next to it — they live in a per-user runtime dir instead.
    On POSIX this is the same dir the socket lives in, so sidecar paths stay
    byte-identical to the pre-existing `<sock>.pid` / `<sock>.lock`.
    """
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "co"
        base.mkdir(parents=True, exist_ok=True)
    else:
        # /tmp is shared. Combined with the 0700 below, an unscoped dir was
        # owned by whoever created it first and every other user on the box got
        # `PermissionError: [Errno 1] Operation not permitted: '/tmp/co'` —
        # which is what a deployed agent hit after it stopped running as root
        # and found root's directory in its way. Scoped by username, for the
        # same reason the Windows pipe name is.
        base = _endpoint_dir()
        base.mkdir(parents=True, exist_ok=True)
        # This dir is the POSIX trust boundary (any local user who can reach the
        # socket can drive the browser) — a failed chmod must be loud, not skipped.
        os.chmod(base, 0o700)
    return base


def default_address() -> str:
    """The daemon endpoint. $CO_BROWSER_SOCK overrides on both platforms.

    POSIX: <per-user temp dir>/co-<user>/browser.sock — /tmp on Linux, the OS's
    per-user temp dir on macOS — read from no session variable, so a desktop
    login, ssh, su and cron agree. Clients use running_address(), which also
    finds a daemon an older client started elsewhere.
    Windows: a per-user named pipe (the pipe namespace is machine-global, so it is
    scoped by username to avoid cross-user collisions).
    """
    override = os.environ.get("CO_BROWSER_SOCK")
    if override:
        return override
    if IS_WINDOWS:
        who = hashlib.sha1(_current_user().encode()).hexdigest()[:12]
        return r"\\.\pipe\co-browser-" + who
    return str(_sidecar_dir() / "browser.sock")


def use_profile(folder: Path) -> None:
    """`co browser --profile-dir`: this command, and a daemon it starts, use `folder` and an endpoint of its own.

    One daemon serves one profile. On the usual endpoint a running browser would answer from its own
    profile and the folder asked for would be ignored without a word (#1662)."""
    profile = Path(folder).expanduser().resolve()
    os.environ["CO_BROWSER_PROFILE_DIR"] = str(profile)
    os.environ["CO_BROWSER_SOCK"] = namespaced_address(f"profile:{profile}")


def namespaced_address(namespace: str) -> str:
    """Return a short, per-user endpoint for an explicitly isolated daemon.

    The caller's namespace may contain a long project path, so only its digest is
    used in the Unix socket or named-pipe name. This avoids AF_UNIX path limits
    while keeping different Host projects and the ordinary local daemon apart.
    """
    if not isinstance(namespace, str) or not namespace:
        raise ValueError("browser daemon namespace must be nonempty")
    digest = hashlib.sha256(namespace.encode("utf-8")).hexdigest()[:20]
    if IS_WINDOWS:
        who = hashlib.sha1(_current_user().encode()).hexdigest()[:12]
        return rf"\\.\pipe\co-browser-{who}-{digest}"
    filename = f"browser-{digest}.sock"
    candidate = _sidecar_dir() / filename
    # Darwin's sockaddr_un.sun_path is only 104 bytes (Linux is 108). An
    # unusually long XDG_RUNTIME_DIR must not make every private daemon fail to
    # bind, so use a deliberately short per-user 0700 fallback before the limit.
    if len(os.fsencode(candidate)) >= 100:
        who = hashlib.sha1(_current_user().encode()).hexdigest()[:12]
        fallback = _SHORT_RUNTIME_ROOT / f"co-{who}"
        fallback.mkdir(parents=True, exist_ok=True)
        # Unlike an explicit legacy socket directly under /tmp, this directory
        # is ours and is the private endpoint's trust boundary. Re-apply the
        # mode even when it already exists; a directory owned by someone else
        # makes chmod fail closed instead of exposing the daemon socket.
        os.chmod(fallback, 0o700)
        candidate = fallback / filename
    return str(candidate)


def ensure_endpoint_parent(address: str) -> None:
    """Create and protect a missing POSIX endpoint directory before binding.

    An explicit legacy socket may live directly in a shared directory such as
    ``/tmp``. That directory is not ours to chmod. Private endpoints use the
    per-user directory returned by :func:`namespaced_address`, which is either
    already protected by ``_sidecar_dir`` or created here with mode 0700.
    """
    if IS_WINDOWS:
        return
    parent = Path(address).parent
    existed = parent.exists()
    parent.mkdir(parents=True, exist_ok=True)
    if not existed:
        os.chmod(parent, 0o700)


def _addr_key(address: str) -> str:
    # Pipe names are case-insensitive on Windows — normalize so two spellings of the
    # same pipe can never read each other's pid/lock sidecars as different daemons.
    return "browser-" + hashlib.sha1(address.lower().encode()).hexdigest()[:12]


def pid_path(address: str) -> str:
    """Sidecar recording the owner pid. POSIX: `<address>.pid` (unchanged)."""
    if IS_WINDOWS:
        return str(_sidecar_dir() / (_addr_key(address) + ".pid"))
    return address + ".pid"


def tabs_path(address: str) -> str:
    """Sidecar holding the tab board of a daemon whose browser died, for the next one.

    POSIX: `<address>.tabs.json`. Written only when the browser died under its
    tabs, read and removed by the next daemon on the same address (#2884).
    """
    if IS_WINDOWS:
        return str(_sidecar_dir() / (_addr_key(address) + ".tabs.json"))
    return address + ".tabs.json"


# A reply may start with a note for the person or agent at the other end, kept
# apart from the result: stdout is often data (JSON from run_page_script), and
# a note in front of it would break whatever reads it. The client prints the
# note on stderr, or after the result where a program reads the reply (#2884).
NOTE_MARK = "\x1eco-browser-note\x1e"


def split_note(payload):
    """(note, result) from a reply; note is None when the reply carries none."""
    if isinstance(payload, str) and payload.startswith(NOTE_MARK):
        note, sep, result = payload[len(NOTE_MARK):].partition(NOTE_MARK)
        if sep:
            return note, result
    return None, payload


def note_inline(payload):
    """A reply with its note, if any, after the result as plain text."""
    note, result = split_note(payload)
    if note is None:
        return payload
    return f"{result}\n\n{note}" if result else note


def lock_path(address: str) -> str:
    """Sidecar holding the lifetime singleton lock. POSIX: `<address>.lock` (unchanged)."""
    if IS_WINDOWS:
        return str(_sidecar_dir() / (_addr_key(address) + ".lock"))
    return address + ".lock"


def _read_key(key_file: Path):
    """The key bytes if the file holds a valid key, else None."""
    try:
        data = key_file.read_bytes().strip()
    except OSError:
        return None
    return data if len(data) >= 16 else None


def _write_key_exclusive(path: Path):
    """Create `path` with a fresh key. Returns None if the path already exists
    (another writer won the race) or cannot be created."""
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        return None
    try:
        key = binascii.hexlify(os.urandom(32))
        os.write(fd, key)
        return key
    finally:
        os.close(fd)


def _replace_corrupt_key(key_file: Path):
    """Atomically publish a fresh key over a corrupt one (a crashed writer's leftover).
    Returns the new key, or None if the swap could not be completed."""
    tmp = key_file.with_name(f"authkey.{os.getpid()}.tmp")
    key = _write_key_exclusive(tmp)
    if key is None:
        return None
    try:
        os.replace(str(tmp), str(key_file))
    except OSError:  # e.g. Windows: the target is held open by another process
        os.unlink(str(tmp))
        return None
    return key


def load_or_create_authkey(path: str | Path | None = None) -> bytes:
    """A per-user secret shared by daemon and client for the named-pipe HMAC handshake.

    Only used on Windows (POSIX relies on the 0700 socket dir). Fails CLOSED: this
    returns a valid ≥16-byte key or raises — never a fixed or empty fallback, which
    would silently turn the authentication boundary into a constant. Concurrent
    cold-starts converge on one key (O_EXCL decides the writer; readers wait out the
    microsecond create→write window), and a file that stays invalid past that window
    is a crashed writer's leftover, replaced atomically.
    """
    key_file = Path(path) if path is not None else _sidecar_dir() / "authkey"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        os.chmod(key_file.parent, 0o700)
    for attempt in range(50):
        key = _read_key(key_file)
        if key:
            return key
        if not key_file.exists():
            key = _write_key_exclusive(key_file)
            if key:
                return key
        elif attempt >= 5:  # invalid for >100ms — corrupt leftover, not a mid-write race
            key = _replace_corrupt_key(key_file)
            if key:
                return key
        time.sleep(0.02)
    raise RuntimeError(
        f"could not create or read a valid browser IPC auth key at {key_file} — "
        "remove that file and retry"
    )


def pid_alive(pid: int) -> bool:
    """True when `pid` names a running process.

    EPERM / access-denied means the pid EXISTS but belongs to another user — that is
    ALIVE (the same lesson browser.py's _pid_alive learned; reporting a live daemon
    dead is how you end up with two daemons fighting over one Chrome profile).
    """
    if pid <= 0:
        return False
    if IS_WINDOWS:
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False
    return True


def acquire_singleton_lock(path: str):
    """Take an exclusive, non-blocking, lifetime lock. Returns the open handle to keep
    alive (the OS releases it on process death, SIGKILL included), or None if held.

    POSIX: fcntl.flock. Windows: msvcrt.locking on the first byte.
    """
    handle = open(path, "a+", encoding="utf-8")
    try:
        if IS_WINDOWS:
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def spawn_detached(cmd, log_file):
    """Launch `cmd` fully detached so it outlives the client. POSIX: new session.
    Windows: DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP."""
    if IS_WINDOWS:
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        return subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    return subprocess.Popen(
        cmd, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True
    )


# ---- Windows named-pipe wire (multiprocessing.connection + HMAC authkey) ----
# POSIX keeps its raw AF_UNIX socket in daemon.py/client.py; these are Windows-only
# in production, but accept_authenticated() is family-agnostic so its handshake
# bounding is unit-tested on every platform.

def win_listener(address: str):
    """A named-pipe Listener WITHOUT an authkey — the handshake is deliberately not
    run inside accept() (see accept_authenticated) so it can be deadline-bounded."""
    return mpc.Listener(address, family="AF_PIPE")


def win_connect(address: str, authkey: bytes):
    """Connect to the daemon's named pipe, authenticating with the shared key."""
    return mpc.Client(address, family="AF_PIPE", authkey=authkey)


def bounded_io(conn, fn, timeout: float):
    """Run one blocking pipe operation under a hard deadline.

    mpc named-pipe Connections have no native timeouts anywhere — not in the accept
    handshake, not mid-frame in recv_bytes, not in send_bytes against a full pipe with
    a stalled reader. Any of those would exhaust a transport worker indefinitely
    (POSIX gets all of this from one settimeout(120)). The operation runs in a
    short-lived helper thread joined against the deadline; on timeout the connection
    is closed (which errors the helper's blocked syscall, so the thread exits) and
    TimeoutError raises. The helper's own exception re-raises here unchanged.
    """
    outcome = {}

    def _run():
        try:
            outcome["value"] = fn()
        except Exception as exc:  # captured, then re-raised on the caller's thread
            outcome["error"] = exc

    worker = threading.Thread(target=_run, daemon=True)
    worker.start()
    worker.join(timeout)
    if "value" in outcome:
        return outcome["value"]
    if "error" in outcome:
        raise outcome["error"]
    conn.close()
    raise TimeoutError(f"pipe operation timed out after {timeout:.0f}s")


def accept_authenticated(listener, authkey: bytes, timeout: float = HANDSHAKE_TIMEOUT):
    """Accept one connection and run the mutual HMAC challenge under a hard deadline.

    mpc's `Listener(authkey=...)` runs the challenge INSIDE accept() with blocking
    recvs — a client that connects and then stalls mid-handshake would wedge the
    transport worker forever, and the request read timeout starts too late to
    help. So win_listener() creates the pipe without an authkey and the challenge
    runs here, deadline-bounded. A closed/broken listener still raises out of
    accept() — a dying daemon must exit its serve loop, not spin on a dead endpoint.

    Returns the authenticated connection, or None (bad key, stall, or vanished client).
    """
    conn = listener.accept()

    def _handshake():
        mpc.deliver_challenge(conn, authkey)
        mpc.answer_challenge(conn, authkey)
        return True

    try:
        bounded_io(conn, _handshake, timeout)
        return conn
    except Exception:  # bad digest, stall (TimeoutError), vanished client → reject
        conn.close()
        return None
