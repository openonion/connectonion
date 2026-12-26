"""Every To Do row exposes a circle to complete and a swipe or Delete to dismiss."""

from connectonion.rem.reader import TEMPLATE
from test_rem_reader import _reader_function, _run_reader_js
from test_rem_today import reader_functions


def test_waiting_microsoft_question_and_connection_rows_share_the_circle_and_delete():
    page = TEMPLATE.read_text()
    for name in ('waitingRow', 'todoRow', 'taskQuestionRow', 'connectionTaskRow'):
        start = page.index(f'function {name}(')
        body = page[start:page.index('\nfunction ', start + 1)]
        assert 'dressTodoRow(' in body
    assert 'function bindTodoSwipe(' in page
    assert '.bau-circle' in page
    waiting = page[page.index('function waitingRow('):page.index('function bauRenderDetail')]
    assert 'onDelete:' in waiting and 'ignored' in waiting


def test_dressing_a_row_puts_the_circle_first_and_delete_last():
    result = _run_reader_js(reader_functions(
        'todoCircle', 'todoDeleteButton', 'bindTodoSwipe', 'dressTodoRow', 'todoMarkClosed') + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children || []});
      const row = {class: 'waiting-row', children: [{tag: 'span', text: 'Mara'}]};
      dressTodoRow(row, {done: false, onComplete() {}, onUndo() {}, onDelete() {}});
      const done = {class: 'waiting-row', children: [{tag: 'span', text: 'Mara'}]};
      dressTodoRow(done, {done: true, onComplete() {}, onUndo() {}, onDelete() {}});
      console.log(JSON.stringify({
        first: row.children[0]['aria-label'], last: row.children.at(-1).text,
        undo: done.children[0]['aria-label'], undoText: done.children[0].text,
        doneDelete: done.children.some(child => child.text === 'Delete'),
        closed: (REM = {todo_marks: {'ms:t1': {state: 'deleted'}}}, todoMarkClosed('ms:t1'))
      }));
    ''')
    assert result == {'first': 'Done', 'last': 'Delete', 'undo': 'Undo', 'undoText': '✓',
                      'doneDelete': False, 'closed': True}


def test_swipe_helper_ignores_a_row_that_cannot_listen():
    result = _run_reader_js(_reader_function('bindTodoSwipe') + '''
      const row = {class: 'waiting-row'};
      console.log(JSON.stringify(bindTodoSwipe(row, () => {}) === row));
    ''')
    assert result is True
