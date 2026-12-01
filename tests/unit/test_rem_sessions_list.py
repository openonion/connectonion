"""The Sessions list says what each agent did (#3587): a job that ran fifty times is one row, a session nobody has
titled yet is named from what is known and never from the prompt's first line, a Chinese reader gets the Chinese
title it already has, and a page of the list is a page of rows. All records are fictional."""
import json
import re

from connectonion.rem.reader import TEMPLATE
from test_rem_reader import _run_reader_js


def _functions(*names):
    page = TEMPLATE.read_text()
    found = [re.search(r'function ' + name + r'\(.*?\n\}', page, re.S) for name in names]
    assert all(found), 'reader behaviour is missing: ' + ', '.join(name for name, hit in zip(names, found) if not hit)
    return '\n'.join(match[0] for match in found)


def _run(body, language='en'):
    page = TEMPLATE.read_text()
    zh = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    return _run_reader_js(_functions('sessionTranslation', 'sessionRawTitle', 'sessionShown', 'sessionFold', 'sessionPart',
                                     'sessionAgents', 'sessionAge', 'sessionPreview', 'sessionSection')
                          + '\nUI.zh = ' + zh + '; uiLanguage = ' + json.dumps(language) + ';' + r'''
      const sessionText = r => ({ title: r.session_title || r.title || '' });
      const sessionTool = r => ({ kind: r.session_kind, name: r.session_kind === 'codex' ? 'Codex' : 'Claude Code' });
      const daysSince = day => ({ '2026-11-30': 0, '2026-11-29': 1, '2026-11-25': 5 })[day];
    ''' + body)


def _shown(record, language='en'):
    return _run('console.log(JSON.stringify(sessionShown(' + json.dumps(record) + ')));', language)


def test_a_session_nobody_titled_yet_is_named_from_what_is_known_and_its_prompt_is_a_quote_not_a_title():
    raw = {'session_kind': 'codex', 'session_time': '14:05', 'session_title': 'Read the brief below and reply with JSON', 'session_summary': ''}
    assert _shown(raw) == {'title': 'Codex session · 14:05', 'made': True, 'said': 'Read the brief below and reply with JSON'}
    assert _shown(raw, 'zh')['title'] == 'Codex 会话 · 14:05'
    # A title that is only markup is not a title either, summary or not, and markup is never quoted back.
    tag = {'session_kind': 'claude-code', 'session_time': '', 'session_title': '<task-notification>', 'session_summary': 'Done.'}
    assert _shown(tag) == {'title': 'Claude Code session', 'made': True, 'said': ''}
    # Every turn is labelled: nothing of the prompt is shown.
    assert _shown({**raw, 'session_all_hidden': True})['said'] == ''
    assert _shown({**raw, 'session_title_hidden': True, 'session_title': ''}) == {'title': "This session's content is hidden", 'made': False, 'said': ''}


def test_a_finished_title_is_shown_in_the_readers_language_when_the_page_was_already_translated():
    done = {'session_kind': 'codex', 'session_title': 'Release the reader', 'session_summary': 'Shipped it.',
            'translations': {'zh-CN': '# 发布阅读器\n\n## Summary\n已发布。\n'}}
    assert _shown(done) == {'title': 'Release the reader', 'made': False, 'said': ''}
    assert _shown(done, 'zh') == {'title': '发布阅读器', 'made': False, 'said': ''}
    assert _shown({**done, 'translations': {}}, 'zh')['title'] == 'Release the reader'  # nothing translated: the original, quietly


def test_a_section_reads_in_the_readers_language_by_its_place_on_the_page():
    record = {'text': '# T\n\n## Summary\nShipped it.\n\n## Follow-ups\n- Ask Avery.\n',
              'translations': {'zh': '# 标题\n\n## 摘要\n已发布。\n\n## Follow-ups\n- 问 Avery。\n'}}
    body = 'const r = ' + json.dumps(record) + '; console.log(JSON.stringify([sessionPart(r, "Summary"), sessionPart(r, "Follow-ups")]));'
    assert _run(body, 'zh') == ['已发布。', '- 问 Avery。']
    assert _run(body) == ['Shipped it.', '- Ask Avery.']
    # A translation with a different number of sections is not trusted for any of them.
    odd = {**record, 'translations': {'zh': '# 标题\n\n## 摘要\n已发布。\n'}}
    assert _run('const r = ' + json.dumps(odd) + '; console.log(JSON.stringify(sessionPart(r, "Summary")));', 'zh') == 'Shipped it.'


def test_one_job_run_many_times_in_a_day_is_one_row_even_when_other_work_ran_between():
    day = ([{'path': f'job-{n}', 'session_kind': 'codex', 'session_title': 'Nightly digest'} for n in range(3)]
           + [{'path': 'other', 'session_kind': 'claude-code', 'session_title': 'Fix the parser'}]
           + [{'path': f'job-late-{n}', 'session_kind': 'codex', 'session_title': 'Nightly digest'} for n in range(2)]
           + [{'path': 'same-words', 'session_kind': 'claude-code', 'session_title': 'Nightly digest'}])
    folds = _run('console.log(JSON.stringify(sessionFold(' + json.dumps(day) + ').map(group => group.map(r => r.path))));')
    assert folds == [['job-0', 'job-1', 'job-2', 'job-late-0', 'job-late-1'], ['other'], ['same-words']]


def test_each_agent_says_how_many_sessions_it_has_and_how_old_its_newest_is():
    records = ([{'session_kind': 'codex', 'session_date': '2026-11-30'}] * 3 + [{'session_kind': 'codex', 'session_date': '2026-11-29'}]
               + [{'session_kind': 'claude-code', 'session_date': '2026-11-25'}] * 2)
    body = 'console.log(JSON.stringify(sessionAgents(' + json.dumps(records) + ').map(a => [a.name, a.count, sessionAge(a.newest)])));'
    assert _run(body) == [['Codex', 4, 'Today'], ['Claude Code', 2, '5 days ago']]
    assert _run(body, 'zh') == [['Codex', 4, '今天'], ['Claude Code', 2, '5 天前']]
