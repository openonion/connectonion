"""
Low-level keyboard input primitives with bracketed paste support.

This module provides raw keyboard input handling for terminal applications,
including support for:
- Single character input without Enter
- Arrow keys and special keys (Shift+Tab, Escape)
- Bracketed paste mode for reliable paste detection

Bracketed Paste Mode:
    Modern terminals support bracketed paste mode where pasted text is
    wrapped in special escape sequences:
    - ESC[?2004h  - Enable bracketed paste
    - ESC[200~    - Paste start marker
    - ESC[201~    - Paste end marker
    - ESC[?2004l  - Disable bracketed paste

    This allows us to detect paste operations and handle all pasted text
    atomically, preventing display glitches during paste.
"""

import codecs
from collections import deque
import os
import re
import select
import sys
import time

ESC_SEQUENCE_TIMEOUT = 0.05
_pending = deque()
_ARROWS = {'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left'}
# Keys we have no name for: Home, Delete, PgUp, Ctrl+Right, F1...
_UNNAMED_KEY = re.compile(r'\[[0-?]*[ -/]*[@-~]|O[FHPQRS]')
_KEY_PREFIX = re.compile(r'O|\[[0-?]*[ -/]*')

# Bracketed paste mode sequences
PASTE_START = '\x1b[200~'  # Sent by terminal when paste begins
PASTE_END = '\x1b[201~'    # Sent by terminal when paste ends


def enable_bracketed_paste():
    """Enable bracketed paste mode.

    When enabled, the terminal wraps pasted text in special sequences:
    ESC[200~ ... pasted text ... ESC[201~

    This allows detection of paste operations vs typed input.
    Must call disable_bracketed_paste() when done to restore terminal.
    """
    sys.stdout.write('\x1b[?2004h')
    sys.stdout.flush()


def disable_bracketed_paste():
    """Disable bracketed paste mode.

    Always call this when done with input to restore normal terminal behavior.
    Should be called in a finally block to ensure cleanup on errors.
    """
    sys.stdout.write('\x1b[?2004l')
    sys.stdout.flush()


def _read_windows(timeout):
    import msvcrt

    if timeout is not None:
        deadline = time.monotonic() + timeout
        while not msvcrt.kbhit():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return ''
            time.sleep(min(0.001, remaining))
    return msvcrt.getwch()


def _read_sequence_char(fd, timeout):
    # Peek through the same binary buffer used for ordinary keys. select()
    # alone misses prefetched bytes. Leave UTF-8 for the next full key read.
    stream = sys.stdin.buffer
    blocking = os.get_blocking(fd)
    try:
        os.set_blocking(fd, False)
        data = stream.peek(1)
        if not data and select.select([fd], [], [], timeout)[0]:
            data = stream.peek(1)
        if data and data[0] < 128:
            return stream.read(1).decode('ascii')
        return ''
    finally:
        os.set_blocking(fd, blocking)


def _read_char():
    stream = sys.stdin.buffer
    first = stream.read(1)
    if first.isascii():
        return first.decode('ascii')
    decoder = codecs.getincrementaldecoder(sys.stdin.encoding)(sys.stdin.errors)
    ch = decoder.decode(first)
    while not ch:
        byte = stream.read(1)
        if not byte:
            return decoder.decode(byte, final=True)
        ch = decoder.decode(byte)
    return ch


def _read_terminal(timeout=None):
    if _pending:
        return _pending.popleft()
    try:
        import termios
        import tty
    except ImportError:
        return _read_windows(timeout)

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        # setraw's default TCSAFLUSH would discard queued keys between reads.
        tty.setraw(fd, termios.TCSANOW)
        if timeout is not None:
            return _read_sequence_char(fd, timeout)
        return _read_char()
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, old)


def getch() -> str:
    """Read one character without waiting for Enter."""
    return _read_terminal()


def _read_until_paste_end() -> str:
    """Collect pasted text up to the complete ESC[201~ marker."""
    chars = []
    while ch := getch():
        chars.append(ch)
        if ch == '~' and ''.join(chars[-len(PASTE_END):]) == PASTE_END:
            return ''.join(chars[:-len(PASTE_END)])
    return ''.join(chars)


def read_key() -> str:
    """Return a character, arrow name, 'shift+tab', 'esc', or 'paste:' plus text."""
    ch = getch()
    if os.name == 'nt' and ch in ('\x00', '\xe0'):
        code = getch()
        return {'H': 'up', 'P': 'down', 'M': 'right', 'K': 'left'}.get(code, code)
    if ch != '\x1b':
        return ch

    if os.name == 'nt':
        # Windows special keys have their own prefixes. Keep any following key.
        if ch := _read_terminal(ESC_SEQUENCE_TIMEOUT):
            _pending.appendleft(ch)
        return 'esc'

    sequence = ''
    while ch := _read_terminal(ESC_SEQUENCE_TIMEOUT):
        sequence += ch
        if sequence == PASTE_START[1:]:
            return 'paste:' + _read_until_paste_end()
        if sequence == '[Z':
            return 'shift+tab'
        if len(sequence) == 2 and sequence[0] in '[O' and ch in _ARROWS:
            return _ARROWS[ch]
        if _UNNAMED_KEY.fullmatch(sequence):
            # Replaying Delete (ESC[3~) as text would choose option 3 in pick().
            return 'esc'
        if not _KEY_PREFIX.fullmatch(sequence):
            break

    # Anything that is not a whole sequence belongs to subsequent key reads.
    _pending.extendleft(reversed(sequence))
    return 'esc'
