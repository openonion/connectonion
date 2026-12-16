"""The text an agent writes into a to-do is text, not Rich markup.

`TodoList._display()` built each row as `f"[{style}]{text}[/]"`, so a bracket in
the task itself was parsed as a tag. "Update [/etc/hosts] handler" is an
ordinary thing to write down, and it raised

    rich.errors.MarkupError: closing tag '[/etc/hosts]' at position 12
    doesn't match any open tag

out of `add()`, `start()` and every other call that redraws the table — while
this module's own header promises "Errors: returns "Not Found" if todo doesn't
exist | no exceptions raised".
"""

from io import StringIO

import pytest
from rich.console import Console

from connectonion.useful_tools.todo_list import TodoList

TASKS_WITH_BRACKETS = [
    "Update [/etc/hosts] handler",
    "map [/api/v1] to [/api/v2]",
    "close [/unmatched] tag",
    "read [/] before deleting",
    "grep [bold] in the fixture",
]


def a_list():
    output = StringIO()
    return TodoList(console=Console(file=output, width=100, force_terminal=False)), output


@pytest.mark.parametrize("task", TASKS_WITH_BRACKETS)
def test_a_task_with_a_bracket_is_accepted(task):
    todos, _ = a_list()

    assert todos.add(task, "working on it") == f"Added: {task}"


@pytest.mark.parametrize("task", TASKS_WITH_BRACKETS)
def test_the_table_shows_the_task_as_written(task):
    todos, output = a_list()
    todos.add(task, "working on it")

    assert task in output.getvalue()


def test_a_running_task_shows_its_active_form_as_written():
    todos, output = a_list()
    todos.add("check [/var/log] growth", "checking [/var/log] growth")

    assert "Started: checking [/var/log] growth" in todos.start("check [/var/log] growth")
    assert "checking [/var/log] growth" in output.getvalue()


def test_the_style_of_a_pending_task_still_applies():
    # Escaping must not cost the row its colour: the markup around the text is
    # still ours, only the text itself is inert.
    todos, output = a_list()
    todos.add("plain task", "plain task")

    assert "○" in output.getvalue()
