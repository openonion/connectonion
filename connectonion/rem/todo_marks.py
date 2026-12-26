"""Human complete and delete marks on To Do rows that are not notebook threads.

Microsoft To Do tasks and connection setup rows have no thread key. The owner still
marks them done or deleted in the reader; those marks live in `.state/todo-marks.json`
so the night and later AI rounds can see what he closed. Thread rows keep using
`threads.json`; Task questions keep using Task history.
"""

import platform

from .files import RemError, maintenance_lock, read_json, state_path, write_json
from .service import now

FILE = 'todo-marks.json'
STATES = ('done', 'deleted', 'open')
KEY_LIMIT = 320


def listing(root):
    """Every saved mark, keyed by `ms:<id>` or `connection:<id>`."""
    return read_json(state_path(root, FILE), {})


def closed(value):
    return (value or {}).get('state') in ('done', 'deleted')


def marked_ids(root, prefix):
    """Ids under `prefix` (`ms:` or `connection:`) that the owner closed."""
    start = prefix if prefix.endswith(':') else prefix + ':'
    return {key[len(start):] for key, value in listing(root).items()
            if key.startswith(start) and closed(value)}


def set_mark(root, key, state, *, device=None, title=''):
    """Record or undo one mark. `open` removes it so the row can return."""
    if (state not in STATES or not isinstance(key, str) or not key or len(key) > KEY_LIMIT
            or not key.startswith(('ms:', 'connection:'))):
        raise RemError('Expected a To Do mark key and state done, deleted or open')
    if title is not None and not isinstance(title, str):
        raise RemError('Expected a To Do mark key and state done, deleted or open')
    with maintenance_lock(root):
        found = listing(root)
        if state == 'open':
            previous = found.pop(key, None)
            write_json(state_path(root, FILE), found)
            value = {'state': 'open', 'key': key, 'title': (previous or {}).get('title', title or '')}
        else:
            value = {'state': state, 'at': now().isoformat(),
                     'device': device or platform.node(), 'title': title or found.get(key, {}).get('title', '')}
            found[key] = value
            write_json(state_path(root, FILE), found)
        from . import owner_today
        owner_today.record(root, 'todo-mark', key=key, state=state, title=value.get('title', ''))
        return {**value, 'key': key}
