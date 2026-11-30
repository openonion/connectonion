"""List rows say what they hold (#3540): every number names what it counts, a row keeps its subject, and a
clamped sentence ends at a clause rather than after a verb with nothing left. All records are fictional."""
import json
import re

from connectonion.rem.reader import TEMPLATE
from test_rem_reader import _run_reader_js


def _functions(*names):
    page = TEMPLATE.read_text()
    found = [re.search(r'function ' + name + r'\(.*?\n\}', page, re.S) for name in names]
    assert all(found), 'reader behaviour is missing: ' + ', '.join(names)
    return '\n'.join(match[0] for match in found)


def _session_meta(groups, language='en'):
    page = TEMPLATE.read_text()
    zh = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    return _run_reader_js(_functions('sessionMeta') + '\nUI.zh = ' + zh + '; uiLanguage = ' + json.dumps(language) + ';' + r'''
      const sessionPlace = () => 'Harbour';
      console.log(JSON.stringify(''' + json.dumps(groups) + r'''.map(group => sessionMeta(group, 0))));
    ''')


def test_a_session_row_counts_turns_for_its_sessions_and_says_a_group_is_sessions():
    # A run of same-titled sessions read 「1 轮 · 59 个会话」: the turns of the first session beside the size of
    # the group, which read as a session that held 59 of something. Each number now says what it counts.
    single, group = _session_meta([[{'session_turns': 1}], [{'session_turns': 1}, {'session_turns': 2}, {'session_turns': 4}]])
    assert single == 'Harbour · 1 turn'
    assert group == 'Harbour · 3 sessions with this title · 7 turns in all'
    single, group = _session_meta([[{'session_turns': 3}], [{'session_turns': 1}] * 59], 'zh')
    assert single == 'Harbour · 3 轮'
    assert group == 'Harbour · 同标题会话 59 个 · 共 59 轮'


def _subject(lead, quote):
    return _run_reader_js(_functions('openSubjectTitle') + r'''
      console.log(JSON.stringify(openSubjectTitle(''' + json.dumps(lead) + ', ' + json.dumps(quote) + ')));')


def test_a_row_whose_lead_is_only_who_asked_carries_the_question_as_its_subject():
    # 「Mia Chen 问你」 with nothing after it: the question was split off into a snippet shown only on hover.
    words = 'For our reader PRs, should we follow your flow or design our own?'
    assert _subject('Mia Chen asked you', words) == {'title': 'Mia Chen asked you: ' + words, 'quote': ''}
    assert _subject('Mia Chen 问你', words) == {'title': 'Mia Chen 问你：' + words, 'quote': ''}
    # Nothing recorded to carry: the row says so rather than ending on the verb.
    assert _subject('Mia Chen asked you', '') == {'title': 'Mia Chen asked you: content not recorded', 'quote': ''}
    # A lead that already has its subject keeps the quote beside it.
    lead = 'Mia Chen asked you to review the Harbour Uni brief'
    assert _subject(lead, words) == {'title': lead, 'quote': words}


def test_a_clamped_sentence_is_cut_back_to_the_last_clause_that_fits():
    result = _run_reader_js(_functions('fitClause') + r'''
      // A fake two-line box, 40px tall: it fits up to 44 characters.
      const box = text => ({ dataset: {}, textContent: text, get scrollHeight() { return this.textContent.length > 44 ? 60 : 40; }, clientHeight: 40 });
      const cases = ['Harbour 是一个 Python 命令行框架，让 agent 能访问账户和工具，包括邮件、浏览器、日历和文件',
        'A short sentence that fits.', 'Onewordthatisfartoolongtofitintotwolinesofanyboxatall'];
      const cut = cases.map(text => { const node = box(text); fitClause(node); return node; });
      // A wider box after a resize: the cut starts again from the whole sentence.
      const texts = cut.map(node => node.textContent), wide = cut[0]; Object.defineProperty(wide, 'scrollHeight', { get() { return 40; } }); fitClause(wide);
      console.log(JSON.stringify([...texts, wide.textContent]));
    ''')
    assert result[0] == 'Harbour 是一个 Python 命令行框架，让 agent 能访问账户和工具…'
    assert result[1] == 'A short sentence that fits.'
    assert result[2] == 'Onewordthatisfartoolongtofitintotwolinesofanyboxatall'  # no clause: the clamp stays the net
    assert result[3].endswith('日历和文件')  # wide enough again: the whole sentence comes back
