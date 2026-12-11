"""Today distinguishes an owner's answer from an unfulfilled promise."""
import json
import re
from datetime import date

import pytest

from connectonion.rem import today
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json
from connectonion.rem.mail_archive import retain_message
from connectonion.rem.reader import TEMPLATE
from connectonion.rem.store import refresh
from test_rem_reader import HAND, _run_reader_js


@pytest.mark.parametrize('provider', ['outlook', 'gmail'])
@pytest.mark.parametrize('body,state,quote', [
    ('--- Email Body ---\nHi Mara,\nFriday works. I have sent a calendar invite.\n'
     'https://meet.example.test/mara\n\nThanks,\nAvery\nOn Tuesday Fern wrote:\nI will send feedback.',
     'replied', 'Friday works.'),
    ("Hi Fern,\nIntroducing Mara (cc’d), a student interested in the project.\nBest,\nAvery",
     'replied', 'Introducing Mara (cc’d), a student interested in the project.'),
    ("--- Message Body ---\nHi Mara,\nI'll watch it and send feedback that week.\n> Already done.",
     'task', "I'll watch it and send feedback that week."),
    ('邮件正文：\n我下周看演示并发反馈。\n发件人：Fern\n已经发了。', 'task', '我下周看演示并发反馈。'),
])
def test_latest_owner_words_determine_reply_state(tmp_path, rem_clock, provider, body, state, quote):
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'record': 'people/avery.md', 'addresses': ['avery@example.test']}})
    Notebook(tmp_path).write('people/mara.md', '# Mara\n\n## Open threads\n- You owe Mara a reply. [1]\n\n## Sources\n- [1] ' + provider + ':ask\n')
    for identity, sender, stamp, words in [('ask', 'mara@example.test', '2026-10-23', 'Please choose a meeting time.'),
                                           ('answer', 'avery@example.test', '2026-10-28', body)]:
        retain_message(tmp_path, provider, {'id': identity, 'from': sender, 'to': ['avery@example.test', 'mara@example.test'],
                       'thread': 'meeting', 'date': stamp + 'T03:00:00+00:00'}, words, fetched_at='2026-11-08T00:00:00+00:00')
    refresh(tmp_path)
    reply = today.queue(tmp_path, as_of=date(2026, 11, 8))[0]['reply']
    assert reply['state'] == state
    assert reply['last_word_yours'] is True
    assert reply['since'] == '2026-10-28'
    assert reply['promise'] == quote
    assert reply['source'] == provider + ':answer'


@pytest.mark.parametrize('provider', ['outlook', 'gmail'])
@pytest.mark.parametrize('owner_latest', [False, True])
@pytest.mark.parametrize('citations', ['[1] [2]', '[2] [1]', '[3] [1] [2]'])
def test_reply_uses_newest_message_across_all_cited_threads(tmp_path, rem_clock, provider, owner_latest, citations):
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'record': 'people/avery.md', 'addresses': ['avery@example.test']}})
    Notebook(tmp_path).write('people/fern.md', '# Fern Vale\n\n## Open threads\n'
        '- You owe Fern written feedback on Demo A. ' + citations + '\n\n## Sources\n'
        '- [1] ' + provider + ':promise\n- [2] ' + provider + ':followup\n- [3] ' + provider + ':older\n')
    messages = [
        ('older', 'earlier', 'fern', '2026-10-20', 'Please review Demo A.'),
        ('promise', 'original', 'avery', '2026-10-28', "I'll watch it and send written feedback that week."),
        ('followup', 'feedback', 'fern', '2026-11-01', 'Could you please share your feedback on Demo A?'),
        ('latest', 'original' if owner_latest else 'feedback', 'avery' if owner_latest else 'fern', '2026-11-03',
         "I will send feedback tomorrow." if owner_latest else 'Could you send feedback and your meeting availability?'),
    ]
    for identity, thread, sender, stamp, body in messages:
        retain_message(tmp_path, provider, {'id': identity, 'from': sender + '@example.test',
            'to': ['avery@example.test', 'fern@example.test'], 'thread': thread, 'date': stamp + 'T03:00:00+00:00'},
            body, fetched_at='2026-11-08T00:00:00+00:00')
    refresh(tmp_path)
    reply = today.queue(tmp_path, as_of=date(2026, 11, 8))[0]['reply']
    assert reply['state'] == ('task' if owner_latest else 'queued')
    assert bool(reply.get('last_word_yours')) is owner_latest
    assert reply['source'] == provider + ':latest'
    assert reply['thread'] == 'mail:' + provider + (':original' if owner_latest else ':feedback')
    assert reply['since'] == '2026-11-03'


@pytest.mark.parametrize('words,promised', [
    ("I'll watch the demo and send feedback.", True),
    ('Sure — I will watch it and send feedback that week.', True),
    ('And I will send the draft tomorrow.', True),
    ('After the demo I will send feedback.', True),
    ('I will review it next week.', True), ('I will send the draft.', True),
    ('Will send feedback tomorrow.', True), ('我会看完后给你反馈。', True),
    ('我下周发给你。', True), ('我明天看一下。', True),
    ('Friday works. I have sent a calendar invite.', False),
    ('I already introduced Mara to Fern.', False), ('我已经发了邀请。', False),
    ('Fern will send it. The demo will be useful.', False),
    ("I won't send it. I will not review it.", False),
    ('I will never send it.', False),
    ('我不会发。', False), ("She said I'll send it.", False),
])
def test_future_commitment_rule_uses_the_owner_as_subject(words, promised):
    assert today._future_commitment(words) is promised


@pytest.mark.parametrize('history', ['> I will send it.', 'On Tuesday Mara wrote:\nI will send it.', '发件人：Mara\n我会发送。'])
def test_quote_removes_scaffolding_history_signatures_and_urls(history):
    body = ('From: Avery <avery@example.test>\nSubject: Fern\n--- Email Body ---\nHi Mara,\n'
            'Friday works. See [the invite](https://example.test/meeting). A third sentence.\n'
            '\nKind regards,\nAvery\nhttps://example.test/signature\n' + history)
    assert today._owner_quote(body) == 'Friday works.'


@pytest.mark.parametrize('promise', [
    "I'll watch it and send written feedback that week.",
    'I’ll watch it and send written feedback that week.',
    'I will watch it and send written feedback that week.',
    'Will send written feedback that week.',
    '我会看完演示后发书面反馈。',
])
def test_promise_quote_selects_the_commitment_sentence(tmp_path, rem_clock, promise):
    body = ('--- Email Body ---\nHi Fern,\nThank you for the Demo A recording. '
            "I'm in Singapore this week. " + promise + '\n\nBest,\nAvery\n> I will send an unrelated file.')
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'map.json'), {'owner': {'record': 'people/avery.md', 'addresses': ['avery@example.test']}})
    Notebook(tmp_path).write('people/fern.md', '# Fern Vale\n\n## Open threads\n'
        '- You owe Fern written feedback on Demo A. [1]\n\n## Sources\n- [1] outlook:promise\n')
    retain_message(tmp_path, 'outlook', {'id': 'promise', 'from': 'avery@example.test',
        'to': ['fern@example.test'], 'thread': 'demo', 'date': '2026-11-03T03:00:00+00:00'},
        body, fetched_at='2026-11-08T00:00:00+00:00')
    refresh(tmp_path)
    reply = today.queue(tmp_path, as_of=date(2026, 11, 8))[0]['reply']
    assert reply['state'] == 'task'
    assert reply['promise'] == promise


def test_promise_quote_cleans_and_clips_the_selected_sentence():
    promise = 'I will send ' + 'the detailed feedback on Demo A and the revised meeting availability ' * 3 + '.'
    quote = today._owner_quote('Hi Fern,\nThank you for [Demo A](https://example.test/demo). ' + promise)
    assert quote.startswith('I will send ')
    assert len(quote) <= 91 and quote.endswith('…')
    assert promise.startswith(quote[:-1] + ' ')
    assert today._owner_quote('谢谢你发来演示。我会看完后给你反馈。下周再聊。') == '我会看完后给你反馈。'
    assert today._owner_quote('Hi Fern,\nFriday works. See you then.') == 'Friday works.'


def test_quote_clips_at_a_word_boundary_and_handles_chinese():
    sentence = 'I have sent ' + 'the detailed calendar invitation for Mara and Fern '.strip() * 4 + '.'
    quote = today._owner_quote(sentence)
    assert len(quote) <= 91 and quote.endswith('…')
    assert sentence.startswith(quote[:-1] + ' ')
    assert len(today._owner_quote('我已经发给你了' * 30)) <= 91
    assert today._owner_quote('Thanks,\nAvery') == ''


@pytest.mark.parametrize('tail', ['Sent from my iPhone\nAvery', 'Get Outlook for iOS\nAvery',
                                 '  > I will send feedback.', 'on Tuesday Mara wrote:\nI will send feedback.'])
def test_mobile_signatures_and_indented_history_are_not_owner_words(tail):
    body = 'Hi Fern,\nFriday works.\n' + tail
    assert today._owner_quote(body) == 'Friday works.'
    assert not today._future_commitment(today._owner_words(body))


def reader_functions(*names):
    page = TEMPLATE.read_text()
    return '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)


@pytest.mark.parametrize('timing', ['due 2026-11-01', 'since 2026-11-08'])
def test_counterparty_debt_never_takes_an_owner_today_slot(tmp_path, timing):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.write('people/tariq.md', '# Tariq Bell\n\n## Open threads\n'
               f'- The user asked Tariq to arrange a call; {timing}.\n'
               '- Tariq asked the user to review the proposal.\n')
    rows = today.queue(tmp_path, as_of=date(2026, 11, 8))
    assert rows[0]['dir'] == 'mine'
    assert rows[0]['section'] == 'morning'
    theirs = next(row for row in rows if row['dir'] == 'theirs')
    assert theirs['section'] == ''
    assert theirs['rank'] > rows[0]['rank']


def test_waiting_cards_and_overdue_counts_ignore_counterparty_rows_in_old_snapshots():
    result = _run_reader_js(reader_functions('todayGroups', 'homeEntries', 'personGroups', 'queueEntries', 'todayEntries', 'groupLate') + r'''
      const mine = {r: {path: 'people/tariq.md'}, t: {key: 'mine', dir: 'mine', due: 2}};
      const theirs = {r: mine.r, t: {key: 'theirs', dir: 'theirs', due: 15}};
      const onlyTheirs = {r: {path: 'people/fern.md'}, t: {key: 'fern', dir: 'theirs', due: 20}};
      const entries = [theirs, onlyTheirs, mine], REM = {owner: '', today_queue: entries.map(entry =>
        ({key: entry.t.key, section: 'today'}))};
      const doneKey = entry => entry.t.key, waitingOnYou = entry => entry.t.dir === 'mine';
      const isDone = () => false, answered = () => false, staleEntry = () => false;
      const overdueDays = thread => thread.due, morningEntries = entries => todayEntries(entries, 'morning');
      const groups = todayGroups(entries);
      console.log(JSON.stringify({cards: groups.map(group => group.r.path),
        lead: groups[0].entries[0].t.key, late: groupLate({entries})}));
    ''')
    assert result == {'cards': ['people/tariq.md'], 'lead': 'mine', 'late': 2}


@pytest.mark.parametrize('language', ['en', 'zh'])
@pytest.mark.parametrize('status', [None, 'pending'])
def test_replied_card_offers_completion_first_and_localized_explanation(language, status):
    page = TEMPLATE.read_text()
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    result = _run_reader_js(reader_functions('primaryAction', 'threadUrl', 'threadActions', 'threadDraft', 'draftNote') + '\nUI.zh = ' + ui
        + '; uiLanguage = ' + json.dumps(language) + '; const status = ' + json.dumps(status) + ';\n' + r'''
      const REM = {as_of:'2026-11-08', drafts:[], today_queue:[{key:'mara', reply:{state:'replied', last_word_yours:true,
        provider:'outlook', thread:'mail:outlook:meeting', source:'outlook:answer', since:'2026-10-28',
        promise:'Friday works. I have sent a calendar invite.'}}]};
      const entry = {r:{path:'people/mara.md'}, t:{text:'You owe Mara a meeting time.'}};
      const doneKey = () => 'mara', threadKind = () => ({kind:'outlook', mail:true}), isDone = () => false;
      const draft = status ? {status, provider:'outlook', thread:'meeting'} : null;
      if (draft) REM.drafts.push(draft);
      const obligationEvidence = () => ({ids:new Set(['thread:outlook:meeting'])}), fmtDate = day => day, calendarDay = day => day;
      const el = (tag, attrs={}, children=[]) => ({tag, ...attrs, children});
      let completed = false; const setDone = (entry, done) => {completed = done;};
      const actions = threadActions(entry), note = draftNote(draft, entry);
      actions.children.find(node => node?.text === t('Mark done'))?.onclick();
      console.log(JSON.stringify({actions, note, completed}));
    ''')
    actions = [node for node in result['actions']['children'] if node and node.get('tag') in ('button', 'a')]
    assert [(node['text'], node['class']) for node in actions] == [
        ('标为完成' if language == 'zh' else 'Mark done', 'btn-act'),
        ('打开 Outlook 原会话' if language == 'zh' else 'Open the Outlook thread', 'btn-quiet')]
    assert result['completed'] is True
    assert actions[1]['href'].endswith('/answer')
    assert 'Friday works. I have sent a calendar invite.' in result['note']['text']
    assert ('已回复' if language == 'zh' else 'replied') in result['note']['text']
    assert ('如果这件已经办了' if language == 'zh' else 'if this is handled') in result['note']['text']


STRIP_ROWS = {
    # reply state on the queue row, the draft's status, new mail on a done thread → [text, class] of the row's own actions
    'plain': (None, None, None, [['Open the Outlook thread', 'btn-quiet']]),
    'replied': ('replied', None, None, [['Open the Outlook thread', 'btn-quiet']]),
    'replied_and_prepared': ('replied', 'prepared', None, [['Open the Outlook thread', 'btn-quiet']]),
    'returned': ('task', None, '2026-11-07', [['Open the Outlook thread', 'btn-quiet'], ['New mail · 2026-11-07', 'done-tag reader-status']]),
}


@pytest.mark.parametrize('row', sorted(STRIP_ROWS))
def test_a_row_that_carries_the_strip_has_no_mark_done_of_its_own(row):
    """One Mark done per row (owner, 2026-11-11): with the hand-off strip on the row, its own actions never
    mark it done, quietly or in green; without the strip (a snapshot) they still do."""
    state, status, returned, expected = STRIP_ROWS[row]
    result = _run_reader_js(reader_functions('primaryAction', 'threadUrl', 'threadActions', 'threadDraft')
        + '\nconst state = ' + json.dumps(state) + ', status = ' + json.dumps(status) + ', returned = ' + json.dumps(returned) + ';\n' + r'''
      const reply = state && {state, last_word_yours:true, provider:'outlook', thread:'mail:outlook:meeting', source:'outlook:answer'};
      const REM = {live:true, as_of:'2026-11-08', drafts: status ? [{status, provider:'outlook', thread:'meeting'}] : [],
        today_queue:[{key:'mara', reply}]};
      const entry = {r:{path:'people/mara.md'}, t:{text:'You owe Mara a meeting time.', ...(returned ? {returnedAt: returned} : {})}};
      const doneKey = () => 'mara', threadKind = () => ({kind:'outlook', mail:true}), isDone = () => false, href = () => '#mara';
      const obligationEvidence = () => ({ids:new Set(['thread:outlook:meeting'])}), fmtDate = day => day, calendarDay = day => day;
      const el = (tag, attrs={}, children=[]) => ({tag, ...attrs, children}), setDone = () => {};
      const shown = strip => threadActions(entry, false, strip).children.filter(Boolean).map(node => [node.text, node.class]);
      console.log(JSON.stringify({strip: shown(true), row: shown(false)}));
    ''')
    for (text, classes), (expected_text, required_classes) in zip(result['strip'], expected, strict=True):
        assert text == expected_text
        assert set(required_classes.split()) <= set(classes.split())
    assert not any(text == 'Mark done' for text, _ in result['strip'])
    assert any(text == 'Mark done' for text, _ in result['row'])


def _live_here(page):
    return re.search(r'function liveHere\(\) \{.*', page).group(0)


def test_the_strips_mark_done_is_the_rows_own_done_and_takes_the_pages_way_of_closing():
    """stripDone with a real entry (a record and a thread): one quiet button that marks the row done, through the
    page's own way of closing it when one is given; none on an ask or on a row with no record. A snapshot (file: or
    no Host) shows all three too (#2990), disabled with its reason: nothing carries its mark to the notebook."""
    result = _run_reader_js(_live_here(TEMPLATE.read_text()) + reader_functions('snapshotWhy', 'stripDone') + r'''
      const REM = {live: true}, location = {protocol: 'http:'}, calls = [];
      const el = (tag, attrs={}, children=[]) => ({tag, ...attrs, children});
      const setDone = (entry, done, state, entries, extra, until) => calls.push(['setDone', entry.t.text, done, state, ...(until ? [until] : [])]);
      const todayRow = () => null;  // no cited mail sender, so Ignore offers nothing more
      // Not now asks when (#3072): the chooser hands back the moment he picked, here always the same one.
      const laterChooser = (line, choose) => choose('2026-11-20T00:00:00.000Z')('click'), press = {currentTarget: {closest: () => 'line'}};
      const entry = {r: {path: 'people/mara.md'}, t: {text: 'You owe Mara a pilot review.'}};
      const own = stripDone(entry), slide = stripDone(entry, (event, state, extra, until) => calls.push(['close', event, state, ...(until ? [until] : [])]));
      own[0].onclick(); own[1].onclick(press); own[2].onclick(); slide[0].onclick('click'); slide[1].onclick(press); slide[2].onclick('click');
      const shown = {own: own.map(node => [node.tag, node.class, node.text]), calls,
        ask: stripDone({...entry, ask: true}).length,
        bare: stripDone({key: 'open'}).length};
      const why = buttons => buttons.map(node => [node.text, node.disabled, node.title, node['aria-describedby']]);
      location.protocol = 'file:'; shown.file = why(stripDone(entry));
      location.protocol = 'http:'; REM.live = false; shown.snapshot = why(stripDone(entry));
      console.log(JSON.stringify(shown));
    ''')
    assert result['own'] == [['button', 'btn-quiet strip-done', 'Mark done'], ['button', 'btn-quiet strip-later', 'Not now'],
                             ['button', 'btn-quiet strip-ignore', 'Ignore']]
    # All three closes take the page's way out (Today slides the row), and Ignore is its own state.
    assert result['calls'] == [['setDone', 'You owe Mara a pilot review.', True, 'done'],
                               ['setDone', 'You owe Mara a pilot review.', True, 'skipped', '2026-11-20T00:00:00.000Z'],
                               ['setDone', 'You owe Mara a pilot review.', True, 'ignored'],
                               ['close', 'click', 'done'], ['close', 'click', 'skipped', '2026-11-20T00:00:00.000Z'], ['close', 'click', 'ignored']]
    assert {key: result[key] for key in ('ask', 'bare')} == {'ask': 0, 'bare': 0}
    reason = 'This is an offline snapshot; open REM to mark it.'
    assert result['file'] == result['snapshot'] == [[word, 'disabled', reason, 'why-close'] for word in ('Mark done', 'Not now', 'Ignore')]


TODAY_CARD = ['personCard', 'snapshotCloseLine', 'cardHead', 'dismissControl', 'qageNode', 'ageNodes', 'cardItem', 'wordsLine', 'rowMark', 'snapshotWhy', 'stepAction', 'notDoneAction', 'cardStep', 'groupStep']


def _today_card_js(body):
    """A Today card built by the reader's own functions, hand-off strip included; only the data and the DOM are stubs."""
    page = TEMPLATE.read_text()
    steps_order = re.search(r'const STEPS = .*?;', page).group(0)
    return _run_reader_js(steps_order + '\nconst AGENT_NAMES = { codex: "Codex", claude: "Claude" }, ACTIVE_TASK = ["queued", "starting", "running"], OPEN_TALKS = new Map(), HAND_FAILED = new Map(), PENDING_HANDOFFS = new Map();\n'
                          + reader_functions(*TODAY_CARD, *[name for name in HAND if name != 'snapshotWhy']) + r'''
      const REM = {live: true, owner: 'people/avery.md', as_of: '2026-11-08', today_queue: []}, location = {protocol: 'http:'};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        append(...items) { this.children.push(...items); }, replaceChildren(...items) { this.children = items; }});
      const doneKey = entry => entry.key, setTimeout = () => {}, icon = () => null, groupLate = () => 0, CHECK_ICON = '';
      const threadDraft = () => null, draftNote = () => null, taskResult = () => null, mailboxLink = () => null, approvalTask = () => null;
      const queuedReply = () => null, threadKind = () => null, threadContact = () => null, looksDone = entry => !!entry.handled;
      const morningWords = entry => ({words: 'Feedback', context: ''}), contactFields = () => [], company = () => '';
      const threadWho = r => r.title, href = () => '#fern', blockerTag = () => null, overdueDays = () => 0, kindBadge = () => null;
      const alsoOn = () => null, firstName = r => r.title, threadAge = () => '5 days', setDone = () => {}, momentClass = () => '', momentData = () => ({});
      const closed = [], closeEntries = (node, entries) => closed.push([node, entries.map(entry => entry.key)]);
      const r = {path: 'people/fern.md', title: 'Fern'};
      const row = (key, handled = false) => ({key, handled, r, t: {dir: 'mine', text: 'You owe Fern ' + key + '.'}});
      // Every control on the card that marks something done: [where it sits, its class, what it reads as].
      const marks = (node, place = 'card', found = []) => {
        if (!node || typeof node !== 'object') return found;
        const here = node.class?.startsWith('qitem') ? 'row' : node.class === 'qhead' ? 'head' : node.class === 'card-acts' ? 'step' : place;
        const label = node.text === 'Mark done' ? node.text : /^Mark (all )?done/.test(node['aria-label'] || '') ? node['aria-label'] : null;
        if (node.tag === 'button' && label) found.push({where: here, cls: node.class, label, click: node.onclick});
        (node.children || []).forEach(child => marks(child, here, found));
        return found;
      };
      const click = mark => mark.click({currentTarget: {closest: selector => selector}});
      const seen = list => list.map(({where, cls, label}) => [where, cls, label]);
''' + body)


def test_a_live_today_row_has_one_mark_done_and_it_slides_the_row_out():
    """Today in the live reader: the strip's Mark done is the row's only one, and it closes the row the way the
    tick did (closeEntries: the card when the row is alone, the row when it is one of several). A card of
    several rows keeps the head's tick, which closes all of them at once."""
    result = _today_card_js(r'''
      const one = marks(personCard({r, entries: [row('feedback')]}, true));
      one.forEach(click);
      const alone = closed.splice(0);
      const two = marks(personCard({r, entries: [row('feedback'), row('slides')]}, true));
      two.filter(mark => mark.where === 'row').forEach(click);
      console.log(JSON.stringify({one: seen(one), alone, two: seen(two), several: closed}));
    ''')
    assert result['one'] == [['row', 'btn-quiet strip-done strip-lead', 'Mark done']]  # nothing else to do: the row's Mark done leads, in bold (sprint 14)
    assert result['alone'] == [['.qcard', ['feedback']]]
    assert result['two'] == [['head', 'ibtn', 'Mark all done · E'], ['row', 'btn-quiet strip-done strip-lead', 'Mark done'], ['row', 'btn-quiet strip-done', 'Mark done']]
    assert result['several'] == [['.qitem', ['feedback']], ['.qitem', ['slides']]]


def test_the_cards_green_mark_done_stays_only_where_it_closes_more_than_one_row():
    """REM judged a row handled, so the card's next step is a green Mark done. The strip's button is the row's
    one Mark done wherever the strip is drawn, so a green step that would close just that row is not drawn;
    one that closes several handled rows at once does something no row's button does, and stays."""
    result = _today_card_js(r'''
      const single = marks(personCard({r, entries: [row('feedback', true)]}, true));
      single.forEach(click);
      const alone = closed.splice(0);
      const mixed = marks(personCard({r, entries: [row('feedback', true), row('slides')]}, true));
      const both = marks(personCard({r, entries: [row('feedback', true), row('slides', true)]}, true));
      both.filter(mark => mark.where === 'step').forEach(click);
      console.log(JSON.stringify({single: seen(single), alone, mixed: seen(mixed), both: seen(both), together: closed}));
    ''')
    assert result['single'] == [['row', 'btn-quiet strip-done strip-lead', 'Mark done']]
    assert result['alone'] == [['.qcard', ['feedback']]]
    assert result['mixed'] == [['head', 'ibtn', 'Mark all done · E'], ['row', 'btn-quiet strip-done strip-lead', 'Mark done'], ['row', 'btn-quiet strip-done', 'Mark done']]
    # Every row handled: the green step closes them all, so the head's tick, which would too, is not drawn (E stays).
    assert result['both'] == [['row', 'btn-quiet strip-done', 'Mark done'], ['row', 'btn-quiet strip-done', 'Mark done'], ['step', 'btn-act', 'Mark done']]
    assert result['together'] == [['.qcard', ['feedback', 'slides']]]


def test_a_handled_row_shows_its_strip_without_a_hover():
    """Re-review of #2955: with the green step gone, a row REM judged handled kept its Mark done and the reason
    in the part of the row that waits for a hover. Such a row is marked so its strip shows at once, unless the card's green step closes it."""
    result = _today_card_js(r'''
      const rows = card => card.children[1].children.map(item => item.class);
      const shown = {single: rows(personCard({r, entries: [row('feedback', true)]}, true)),
        mixed: rows(personCard({r, entries: [row('feedback', true), row('slides')]}, true)),
        both: rows(personCard({r, entries: [row('feedback', true), row('slides', true)]}, true)),
        open: rows(personCard({r, entries: [row('slides')]}, true))};
      REM.live = false;
      shown.snapshot = rows(personCard({r, entries: [row('feedback', true)]}, true));
      console.log(JSON.stringify(shown));
    ''')
    assert result['single'] == ['qitem handled'] and result['open'] == ['qitem']
    # A handled row shows its strip unless the card's green step already closes it (team, re-review of #2955):
    # on a mixed card no green step closes the handled row; on an all-handled card the green step is the lead.
    assert result['mixed'] == ['qitem handled', 'qitem'] and result['both'] == ['qitem', 'qitem']
    assert result['snapshot'] == result['single']         # a snapshot's strip closes too (#2990), so it shows alike


def test_a_snapshot_today_row_closes_with_the_strips_words_like_the_live_one():
    """#2990: a snapshot had only an icon tick, so 忽略 was nowhere. Its close is kept on this device until the live
    reader syncs it, so its row carries the same worded strip and no tick."""
    result = _today_card_js(r'''
      const live = seen(marks(personCard({r, entries: [row('feedback')]}, true)));
      REM.live = false;
      const one = marks(personCard({r, entries: [row('feedback')]}, true));
      one.filter(mark => mark.where === 'row').forEach(click);
      console.log(JSON.stringify({live, one: seen(one), closed}));
    ''')
    assert result['one'] == result['live'] and all(mark[1] != 'qdone' for mark in result['one'])
    assert result['closed'] == [['.qcard', ['feedback']]]


@pytest.mark.parametrize('provider,label', [('outlook', 'Outlook reply'), ('gmail', 'Gmail reply'), ('whatsapp', 'WhatsApp reply'), ('lark', 'Lark reply'), ('codex', 'Session'), ('session', 'session'), ('', 'Task')])
@pytest.mark.parametrize('prepared', [False, True])
def test_task_state_never_overrides_channel_or_draft_badge(provider, label, prepared):
    if prepared and not provider:
        provider, label = 'gmail', 'Gmail reply'
    result = _run_reader_js(reader_functions('threadKind', 'kindBadge', 'outlookMark', 'gmailMark', 'whatsappMark', 'larkMark', 'codexMark') + r'''
      const provider = PROVIDER, prepared = PREPARED;
      const entry = {r:{path:'people/fern.md', title:'Fern', category:'people'}, t:{text:provider ? 'You owe Fern feedback [1].' : 'You owe Fern feedback.'}};
      const draft = prepared ? {status:'prepared', provider, thread:'meeting'} : null;
      const REM = {owner:'people/avery.md', source_context:{}, today_queue:[{key:'fern', reply:{state:'task', provider, thread:provider ? 'mail:' + provider + ':meeting' : ''}}]};
      const doneKey = () => 'fern', citationId = () => provider + ':one';
      const sourceChannel = kind => ({gmail:'Gmail', outlook:'Outlook', whatsapp:'WhatsApp', lark:'Lark', codex:'Session', session:'session'}[kind] || kind);
      const threadDraft = () => draft, morningWords = () => ({words:'Feedback', context:''}), contactFields = () => [];
      const company = () => '', calendarDay = day => day, threadWho = r => r.title;
      const href = () => '#fern', blockerTag = () => null, alsoOn = () => null, isDone = () => false;
      const replyDraftCard = () => null, threadActions = () => null, draftNote = () => null;
      const el = (tag, attrs={}, children=[]) => ({tag, ...attrs, children});
      console.log(JSON.stringify(kindBadge(entry)));
    '''.replace('PROVIDER', json.dumps(provider)).replace('PREPARED', json.dumps(prepared)))
    # Every source that has a mark wears it (owner, 2026-11-29: 是什么显示什么); a source without one keeps its word.
    if provider in ('outlook', 'gmail', 'whatsapp', 'lark', 'codex'):
        assert result['role'] == 'img' and result['aria-label'] == label
    else:
        assert result['text'] == label


@pytest.mark.parametrize('state', ['replied', 'task'])
@pytest.mark.parametrize('status', ['prepared', 'no_reply'])
def test_ready_draft_on_any_cited_thread_beats_owner_last(state, status):
    steps_order = re.search(r'const STEPS = .*?;', TEMPLATE.read_text()).group(0)
    functions = steps_order + reader_functions('personCard', 'snapshotCloseLine', 'cardHead', 'dismissControl', 'qageNode', 'ageNodes', 'cardItem', 'wordsLine', 'rowMark', 'snapshotWhy', 'ownerLine', 'cardDraft', 'draftPanel', 'stepAction', 'notDoneAction', 'cardStep', 'groupStep',
                                               'threadDraft', 'draftNote', 'mailboxLink', 'threadUrl')
    result = _run_reader_js(functions + 'const state = ' + json.dumps(state) + ', status = ' + json.dumps(status) + ';\n' + r'''
      const entry = {r:{path:'people/fern.md', title:'Fern'}, t:{text:'You owe Fern feedback. [1] [2]'}};
      const draft = {status, provider:'outlook', thread:'feedback', body:'Here is my feedback on Demo A.', gist:'Fern needs no further reply.'};
      const REM = {owner:'people/avery.md', as_of:'2026-11-08', drafts:[{status:'pending', provider:'outlook', thread:'original'},
        {status:'prepared', provider:'gmail', thread:'unrelated'}, draft],
        today_queue:[{key:'fern', reply:{state, last_word_yours:true, provider:'outlook',
          thread:'mail:outlook:original', promise:'I will send feedback.', since:'2026-10-28'}}]};
      const doneKey = () => 'fern', threadKind = () => ({kind:'outlook', mail:true});
      const icon = () => null, groupLate = () => 0, liveHere = () => !!REM.live;
      const queuedReply = () => REM.today_queue[0].reply, looksDone = () => false, threadContact = () => null, approvalTask = () => null;
      const obligationEvidence = () => ({ids:new Set(['thread:outlook:original', 'thread:outlook:feedback'])});
      const morningWords = () => ({words:'Feedback', context:''}), contactFields = () => [], company = () => '';
      const calendarDay = day => day, threadWho = r => r.title, href = () => '#fern', blockerTag = () => null, overdueDays = () => 0;
      const kindBadge = () => null, alsoOn = () => null, isDone = () => false, setDone = () => {}, fmtDate = day => day;
      const firstName = r => r.title, threadAge = () => '5 days', taskResult = () => null, CHECK_ICON = '', momentClass = () => '', momentData = () => ({});
      const handedLine = () => null, rowTask = () => null, handOff = () => null;
      const replyDraftCard = draft => ({sendable:true, body:draft.body});
      const el = (tag, attrs={}, children=[]) => ({tag, ...attrs, children});
      const card = personCard({r: entry.r, entries: [entry]}, true);
      const item = card.children[1].children[0];
      console.log(JSON.stringify({draft: card.children[2], note: item.children[1].children[2], acts: card.children[3]}));
    ''')
    if status == 'prepared':
        assert result['draft']['children'][1] == {'sendable': True, 'body': 'Here is my feedback on Demo A.'}
        assert result['note'] is None
        assert 'review-reply' in result['acts']['children'][0]['class']
    else:
        assert result['draft'] is None
        assert result['note']['text'] == 'No reply needed: Fern needs no further reply.'
        # No reply needed and nothing else to do: the row's own strip Mark done is the card's lead, in a snapshot as
        # live (#2990), so no green Mark done repeats it.
        assert result['acts']['children'][0] is None


def test_today_groups_a_persons_rows_into_their_first_card_without_reranking():
    """Two asks from the same person are one card, placed where Python ranked the first."""
    result = _run_reader_js(reader_functions('personGroups') + r'''
      const row = (path, n) => ({r: {path}, t: {text: 'ask ' + n}});
      const groups = personGroups([row('people/ody.md', 1), row('people/jie.md', 2), row('people/ody.md', 3), row('orgs/rmit.md', 4)]);
      console.log(JSON.stringify(groups.map(g => [g.r.path, g.entries.map(e => e.t.text)])));
    ''')
    assert result == [['people/ody.md', ['ask 1', 'ask 3']], ['people/jie.md', ['ask 2']], ['orgs/rmit.md', ['ask 4']]]


@pytest.mark.parametrize('live', [False, True])
def test_today_primary_is_the_most_likely_next_step_never_the_mailbox(live):
    steps_order = re.search(r'const STEPS = .*?;', TEMPLATE.read_text()).group(0)
    result = _run_reader_js(steps_order + reader_functions('cardStep', 'groupStep', 'entryKeys', 'approvalTask') + r'''
      const REM = {live: LIVE, approval_outcomes: [{kind: 'task', keys: ['task']}]};
      const rows = {
        draft: {draft: {status: 'prepared'}}, queued: {reply: {state: 'queued', thread: 'mail:gmail:x'}},
        task: {reply: {state: 'task'}}, handled: {looks: true}, noReply: {draft: {status: 'no_reply'}},
        overdueReplied: {reply: {state: 'replied'}, contact: true}, nothing: {}};
      const entry = key => ({key, ...rows[key]});
      const doneKey = entry => entry.key, threadDraft = entry => entry.draft, queuedReply = entry => entry.reply;
      const looksDone = entry => !!entry.looks, threadContact = entry => entry.contact ? {address: 'a@example.test'} : null, threadKind = () => null;
      const steps = Object.fromEntries(Object.keys(rows).map(key => [key, cardStep(entry(key))]));
      const mixed = groupStep([entry('handled'), entry('overdueReplied')]);
      const tie = groupStep([entry('overdueReplied'), {...entry('overdueReplied'), key: 'second'}]);
      console.log(JSON.stringify({steps, mixed: [mixed.step, mixed.entry.key], tie: tie.entry.key}));
    '''.replace('LIVE', json.dumps(live)))
    steps = result['steps']
    assert steps['draft'] == 'send'
    assert steps['queued'] == ('draft' if live else 'live')  # a snapshot names the live reader, never a dead end
    assert steps['task'] == ('approve' if live else 'open')
    assert steps['handled'] == 'done' and steps['noReply'] == 'done'
    # A reply after the promise fell due does not settle it: write, not "mark done".
    assert steps['overdueReplied'] == 'write'
    assert steps['nothing'] == 'open'
    assert result['mixed'] == ['write', 'overdueReplied']
    assert result['tie'] == 'overdueReplied'


def test_palette_fuzzy_match_ranks_word_starts_and_accepts_words_in_any_order():
    result = _run_reader_js(reader_functions('subsequenceScore', 'fuzzyScore') + r'''
      const score = (q, s) => fuzzyScore(q, s);
      console.log(JSON.stringify({
        miss: score('xyz', 'Alyssa Lubrano'), hit: score('alu', 'Alyssa Lubrano') >= 0,
        start: score('al', 'Alyssa Lubrano') > score('al', 'Natalie Lin'),
        order: score('起草 alyssa', '给 Alyssa 起草回信') >= 0, today: score('打开今天', '打开今天') > 0,
        empty: score('', 'anything'), accent: score('ines', 'Inès Halvorsen') > 0, whole: score('mark mara done', 'Mark Mara Ostrowski done') > score('mark mara done', 'Mark Harbour done')}));
    ''')
    assert result == {'miss': -1, 'hit': True, 'start': True, 'order': True, 'today': True, 'empty': 0, 'accent': True, 'whole': True}


def test_today_keys_never_fire_while_typing():
    result = _run_reader_js(reader_functions('typingIn') + r'''
      const target = tag => ({closest: selector => selector.split(',').some(s => s.trim().startsWith(tag)) ? {} : null});
      console.log(JSON.stringify(['input', 'textarea', 'select', 'li', 'button'].map(tag => typingIn(target(tag)))));
    ''')
    assert result == [True, True, True, False, False]


def test_today_card_speaks_chinese_where_rem_already_wrote_it():
    """On 中文 the card's line is the draft's Chinese gist; English stays the original, private stays out."""
    import json
    import re
    import shutil
    import subprocess
    from connectonion.rem.reader import TEMPLATE
    node = shutil.which("node")
    if not node:
        pytest.skip("Node runs the reader JavaScript")
    page = TEMPLATE.read_text()
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0) for name in ["t", "ownerLine"])
    ui = 'const UI = {en: {}, zh: {"REM drafted: ": "REM 已起草：", "No reply needed: ": "不用回："}};\n'
    script = ui + "let uiLanguage = 'zh';\n" + functions + r"""
      const prepared = {status: 'prepared', gist: '草稿回答了两个问题，未发送。'};
      const out = {zh: ownerLine(prepared), noReply: ownerLine({status: 'no_reply', gist: '对方已确认，不用回。'}),
        english: ownerLine({status: 'prepared', gist: 'Answers both questions.'}),
        secret: ownerLine({...prepared, private: true}), pending: ownerLine({status: 'pending', gist: '还在写。'}), none: ownerLine(null)};
      uiLanguage = 'en'; out.en = ownerLine(prepared);
      console.log(JSON.stringify(out));
    """
    result = subprocess.run([node], input=script, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"zh": "REM 已起草：草稿回答了两个问题，未发送。", "noReply": "不用回：对方已确认，不用回。",
                                         "english": None, "secret": None, "pending": None, "none": None, "en": None}


def test_the_owners_unnamed_rows_never_take_one_of_todays_five_places():
    """Build 3b re-review: an owner row that names nobody is dropped from Today.

    The five-place cap moved out of grouping on 2026-11-29 (the list shows four rows and the rest go in
    its last row), so grouping now keeps every named person; what this test still holds is that the
    owner's own row never becomes a Today group.
    """
    result = _run_reader_js(reader_functions('personGroups', 'answered', 'waitingOnYou', 'todayGroups', 'homeEntries') + r'''
      const REM = {owner: 'people/owner.md'}, todayRow = () => ({bucket:'mine'}), agentBusy = () => false;
      const row = (path, n) => ({r: {path, title: path}, t: {text: 'ask ' + n}});
      const ranked = [row('people/owner.md', 0), ...[1, 2, 3, 4, 5, 6].map(n => row('people/p' + n + '.md', n))];
      const todayEntries = () => ranked, morningEntries = () => [], threadDraft = () => null, ownerCounterpart = () => null, staleEntry = () => false;
      const doneKey = entry => entry.r.path + '\n' + entry.t.text;
      console.log(JSON.stringify(todayGroups(ranked).map(group => group.r.path)));
    ''')
    assert result == ['people/p1.md', 'people/p2.md', 'people/p3.md', 'people/p4.md', 'people/p5.md', 'people/p6.md']
    assert 'people/owner.md' not in result


def test_the_queue_is_built_once_per_notebook_change(tmp_path, monkeypatch):
    """#3106: approving and opening a talk each rebuilt Today's queue from every page. The Host now keeps the
    queue for the notebook as it stands: a second click is free, and any write to the notebook builds it again."""
    from connectonion.rem import today
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    root = tmp_path / "rem"
    prepare(root)
    book = Notebook(root)
    book.stub_project("projects/pilot.md", "Pilot", [])
    book.write("projects/pilot.md", book.read("projects/pilot.md").replace("## Open threads\n", "## Open threads\n- You owe Mara a pilot review.\n"))
    built = []
    real = today._entries
    monkeypatch.setattr(today, "_entries", lambda *a, **k: built.append(1) or real(*a, **k))
    first = today.queue(root)
    second = today.queue(root)
    assert len(built) == 1 and first == second
    second[0]["text"] = "changed by a caller"
    assert today.queue(root)[0]["text"] != "changed by a caller"  # callers get their own copy
    book.write("projects/pilot.md", book.read("projects/pilot.md").replace("pilot review", "pilot review and invoice"))
    assert "invoice" in today.queue(root)[0]["text"] and len(built) == 2


# Owner, 2026-11-29: the top of Today opened with the whole thread, its draft and its buttons — too much to read.
# It is 3–4 summary lines now, each as light as a To-do or a Waiting row: where it came from, who, the one thing
# being asked, how long, and the one action; the thread and the draft open under the line that is opened.
TODAY_ROW = ['openToday', 'todayLine', 'rowType', 'rowReason', 'stepAction', 'cardStep', 'groupStep']

# The page around a row, and the pipeline that decides which rows exist: the queue, the people's groups, the
# deck's order, and the four lines the index draws from them.
TODAY_LIST = ['todayGroups', 'todayCandidateGroups', 'homeEntries', 'personGroups', 'queueEntries', 'todayEntries',
              'rankedEntries', 'morningEntries', 'threadKind', 'deckOrder', 'todayRowGroups', 'topicKeys', 'citedIds',
              'pullSeries', 'sourceChannel', 'todayRowOrder', 'workReady', 'waitDays'] + TODAY_ROW


def _rows_js(body, names=TODAY_ROW, prelude=None):
    page = TEMPLATE.read_text()
    # The page's own constants — the steps, the line count and the agents' names — read from the sheet rather than
    # restated here, so a wrong TODAY_ROWS or a renamed step fails these tests instead of agreeing with them.
    consts = '\n'.join(re.search(r'const ' + name + r' = .*?;', page).group(0) for name in ('STEPS', 'TODAY_ROWS', 'AGENT_NAMES'))
    return _run_reader_js(consts + '\n' + reader_functions(*names) + (prelude or ROWS_PRELUDE + THREAD_KIND_STUB) + body)


ROWS_PRELUDE = r'''
      const REM = {live: true, owner: 'people/avery.md', as_of: '2026-11-08', today_queue: []};
      let todayOpen = null, todayLead = null, redraws = 0, focused = [];
      const redrawKeepingScroll = () => { redraws += 1; }, openDraft = card => focused.push(card), document = {querySelector: () => 'the-card'};
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean)});
      const morningWords = () => ({words: 'Review the pilot.', context: ''});
      const threadWho = r => r.title, threadAge = () => '5 days', overdueDays = () => 0, groupLate = () => 0;
      let daysSince = () => 12;
      const qageNode = (late, t, r) => ({tag: 'span', class: 'qage' + (late ? ' late' : ''), text: late ? '2 days overdue' : '5 days'});
      const firstName = r => r.title.split(' ')[0];
      const kindBadge = entry => ({tag: 'span', class: entry.mark});
      let reply = null, draft = null;
      const threadDraft = entry => (entry && entry._draft) || draft, queuedReply = entry => (entry && entry._reply) || reply,
        approvalTask = entry => (entry && entry._approval) || null, looksDone = () => false;
      const threadContact = () => null, liveReaderAction = () => null,
        rowTask = entry => (entry && entry._task) || null, handed = () => false, threadUrl = () => null, groupNeedsRecheck = () => false,
        agentBusy = () => false, draftRecheck = () => null, blocksWork = () => false, isDone = () => false,
        href = r => '#r=' + r.path, closeEntries = () => {},
        draftNowButton = () => null, mailtoLink = () => null;
      // The row itself is the Waiting-for-you row (bauRow, #3603), a DOM builder; here it is its options as a tree,
      // so a test reads what Today asked the shared row to draw: the sentence's click, and the grey line under it.
      const liveHere = () => true, bauCloseEntry = () => {};
      const bauRow = (entry, opts) => ({tag: 'li', ...opts.attrs, entry, opts, children: [
        {tag: 'div', class: 'bau-main ' + opts.mainAttrs.class, onclick: opts.open, 'aria-expanded': opts.mainAttrs['aria-expanded']},
        opts.sub ? {tag: 'p', class: 'row-reason', text: opts.sub} : null].filter(Boolean)});
      const group = (title, mark, extra = 0) => {
        const r = {path: 'people/' + title.toLowerCase() + '.md', title}, rows = [{key: title, mark, r,
          t: {dir: 'mine', text: 'You owe ' + title + ' a review.', since: '2026-11-03'}}];
        for (let i = 0; i < extra; i += 1) rows.push({key: title + i, mark, r, t: {dir: 'mine', text: 'Another ask.', since: '2026-11-04'}});
        return {r, entries: rows};
      };
'''

# A row does not care which channel asked; the list does (a topic is partly the thread it came in on), so the rows'
# harness stubs the badge's source and the list's harness uses the reader's own threadKind.
THREAD_KIND_STUB = r'''
      const threadKind = () => ({kind: 'gmail', channel: 'Gmail', mail: true});
'''

# The page around the list: the queue as the Host writes it, a citation that resolves the way it does in a real
# snapshot (to the provider alone when the context was never archived), and the eleven items the owner saw.
TODAY_LIST_PRELUDE = ROWS_PRELUDE + r'''
      const doneKey = entry => entry.r.path + '\n' + entry.t.text;
      const staleEntry = () => false, answered = entry => ['held', 'sent'].includes(entry._draft?.status),
        waitingOnYou = entry => entry.t.dir === 'mine' && !entry.t.quiet && !staleEntry(entry) && !answered(entry),
        ownerCounterpart = () => null;
      const citationId = (r, n) => {
        const line = String(r.text).split('\n').find(row => row.trim().startsWith('- [' + n + ']'));
        return line ? line.trim().replace(/^- \[[^\]]+\]\s*/, '').split(' — ')[0].trim() : '';
      };
      const page = (name, ask, sources, replyRow = null, extra = {}) => {
        const r = {path: 'people/' + name.toLowerCase().replace(/[^a-z]+/g, '-') + '.md', title: name, category: 'people',
          text: '# ' + name + '\n\n## Open threads\n- ' + ask + '\n\n## Sources\n' + sources};
        return {r, who: r, _reply: replyRow, t: {dir: 'mine', text: ask, since: '2026-11-17', quiet: false, closed: false, ...extra}};
      };
      const queued = (entry, section) => ({key: doneKey(entry), keys: [doneKey(entry)], record: entry.r.path,
        section, reply: entry._reply, dir: entry.t.dir});
'''


def test_today_top_is_three_or_four_summary_rows_that_open_the_thread_beneath():
    result = _rows_js(r"""
      const groups = [group('Mara', 'gmail-mark'), group('Ines', 'outlook-mark', 2), group('Fern', 'whatsapp-mark'),
        group('Tom', 'codex-mark'), group('Bea', 'gmail-mark')];
      const rows = groups.slice(0, 4).map((g, i) => todayLine({group: g, also: []}, i, 4));
      const line = rows[0].children[0];
      line.onclick();
      const opened = todayOpen;
      line.onclick();
      console.log(JSON.stringify({count: rows.length, opened, closed: todayOpen, redraws,
        entry: rows[0].entry.key, select: rows[0].opts.select, pills: rows[0].opts.pills, klass: rows[0].class,
        path: rows[0]['data-path'], step: rows[0]['data-step'], type: rows[0]['data-type'],
        main: rows[0].opts.mainAttrs}));
    """)
    # Four lines, never the whole deck: the rest are one row of their own (todayCards).
    assert result['count'] == 4
    # A line is the Waiting-for-you row for that person's next item (#3603): the same done mark, sentence, name and
    # age, with no batch box because four lines are nothing to batch. A plain reply adds no pill of its own.
    assert result['entry'] == 'Mara' and result['select'] is False and result['pills'] == []
    assert result['klass'] == 'today-row' and result['path'] == 'people/mara.md' and result['type'] == 'reply'
    # Its sentence is a button to the keyboard and says whether its thread is open beside the list.
    assert result['main']['role'] == 'button' and result['main']['tabindex'] == '0'
    assert result['main']['aria-controls'] == 'today-detail' and result['main']['class'] == 'today-row-open'
    # Its click opens that item's thread beside the list, and the open line says so; clicking again puts it away.
    assert result['opened'] == 'people/mara.md' and result['closed'] is None and result['redraws'] == 2


def test_a_row_with_several_asks_says_how_many_more_and_a_reply_leads_with_its_review():
    result = _rows_js(r"""
      const many = todayLine({group: group('Ines', 'outlook-mark', 2), also: []}, 0, 1);
      const sendGroup = group('Bea', 'gmail-mark');
      reply = {state: 'queued', provider: 'gmail', thread: 'mail:gmail:pilot'};
      draft = {status: 'prepared', provider: 'gmail', thread: 'mail:gmail:pilot', body: ''};
      const send = todayLine({group: sendGroup, also: []}, 0, 1);
      send.children[0].onclick();
      console.log(JSON.stringify({reason: many.children[1].text, sendReason: send.children[1].text, step: send['data-step'],
        open: todayOpen, drafted: focused}));
    """)
    # The second line is the reason it is here; a prepared reply says so before it is opened.
    assert result['reason'] == '3 asks on the same thing.'
    assert result['step'] == 'send' and 'Draft ready' in result['sendReason']
    # A prepared reply opens on its draft: the line's click and Details do what «Review the reply» did.
    assert result['open'] == 'people/bea.md' and result['drafted'] == ['the-card']


# Owner, 2026-11-29 (second pass on #3513): the real notebook opened Today on two lines — one PR series under two
# names — with «+9 more» under them, while eleven things were waiting. Nothing was due within three days, so the
# night wrote no row into the due section; the list's candidates were that section alone.
def test_today_fills_four_rows_from_the_queues_own_order_when_nothing_is_due(tmp_path):
    result = _rows_js(r"""
      // Roger Yao and Jalaj Jain: the one PR series, cited through two different Outlook sources, and one mail
      // thread in the queue's own reply — the pair the real snapshot holds.
      const series = {provider: 'outlook', thread: 'mail:outlook:AQQk-PR-SERIES', state: 'task'};
      const roger = page('Roger Yao', 'Jalaj asked the user to review and merge the team’s upstream PR series in order: “Please merge in order, starting at #2.” (2026-11-17) [15] — open as of 2026-11-24. The current list shows 90 of #2–#92 open and one closed [19].',
        '- [15] outlook:9d71ce9ff0f9 — 2026-11-17\n- [19] https://github.com/openonion/oochat-android/pulls — 2026-11-24', series);
      const jalaj = page('Jalaj Jain', 'Jalaj asked the user: review and merge the submitted Android series — “Please merge in order, starting at #2.” (2026-11-17) [32] — open as of 2026-11-18; #90 is closed and #91 follows #89 directly. [35]',
        '- [32] outlook:ee48d718aa3f — 2026-11-17\n- [35] https://github.com/openonion/oochat-android/pull/90#issuecomment-6934235053 — 2026-11-17', series);
      // The morning row the page drops: the owner's own words already answered it, so nobody is waiting.
      const replied = page('Carolyn Reyes', 'The user owes Carolyn R&D records by 9 December 2026.',
        '- [108] outlook:9d71ce9ff0f9 — 2026-11-13', {provider: 'outlook', thread: 'mail:outlook:records', state: 'replied'});
      replied._draft = {status: 'sent'};
      const others = ['Barbara Watson', 'Vern Chan', 'Dina Titkova', 'Richard Hale', 'Dodi Daryansah',
        'Mara Ostrowski', 'Fern Vale', 'Ines Okafor', 'Tom Reilly'].map((name, i) =>
        page(name, 'The user owes ' + name + ' an answer on item ' + i + '.', '- [' + (i + 2) + '] outlook:cite-' + i + ' — 2026-11-19',
          {provider: 'outlook', thread: 'mail:outlook:ask-' + i, state: 'queued'}));
      const items = [roger, jalaj, ...others];
      REM.today_queue = [queued(roger, 'morning'), queued(jalaj, 'morning'), queued(replied, 'morning'),
        ...others.map(entry => queued(entry, ''))];
      const groups = todayGroups(items.filter(entry => !agentBusy(entry)));
      const cards = deckOrder(todayCandidateGroups(groups, items));
      const rows = todayRowGroups(cards);
      const covering = rows.reduce((n, row) => n + row.group.entries.length
        + row.also.reduce((sum, item) => sum + item.group.entries.length, 0), 0);
      console.log(JSON.stringify({groups: groups.map(group => group.r.title), rows: rows.length,
        who: rows.map(row => row.group.r.title), also: rows.map(row => row.also.map(item => item.group.r.title)),
        covering, total: Math.max(11, covering),
        reasons: rows.map((row, i) => todayLine(row, i, rows.length).children[1]?.class),
        second: rows.map((row, i) => todayLine(row, i, rows.length).children[1]?.text)}));
    """, names=TODAY_LIST, prelude=TODAY_LIST_PRELUDE)
    # Before the fix: the due section was empty and the morning's two live rows were the whole candidate set.
    assert result['groups'] == ['Roger Yao', 'Jalaj Jain']
    # Four lines now, in the queue's own order, and the same items under them: +6 more · all 11.
    assert result['rows'] == 4
    assert result['who'] == ['Roger Yao', 'Barbara Watson', 'Vern Chan', 'Dina Titkova']
    assert result['covering'] == 5 and result['total'] == 11
    # The one PR series is one line; the second name is said in that line's grey reason.
    assert result['also'][0] == ['Jalaj Jain']
    assert all(not also for also in result['also'][1:])
    assert 'Jalaj on the same thing' in result['second'][0]
    # Every line, filled from the queue or not, keeps its grey sub-line.
    assert result['reasons'] == ['row-reason'] * 4


def test_two_asks_with_nothing_in_common_keep_their_own_rows():
    result = _rows_js(r"""
      const one = page('Mara Ostrowski', 'Mara asked for a pilot review.', '- [1] outlook:cite-mara — 2026-11-19',
        {provider: 'outlook', thread: 'mail:outlook:mara', state: 'queued'});
      const two = page('Fern Vale', 'Fern asked about the invoice.', '- [1] outlook:cite-fern — 2026-11-19',
        {provider: 'outlook', thread: 'mail:outlook:fern', state: 'queued'});
      const rows = todayRowGroups(personGroups([one, two]));
      console.log(JSON.stringify({rows: rows.length, also: rows.map(row => row.also.length)}));
    """, names=TODAY_LIST, prelude=TODAY_LIST_PRELUDE)
    assert result['rows'] == 2 and result['also'] == [0, 0]



# Owner, 2026-11-30 (option A): the four lines are ordered by work first, then by how long the ask has waited. A line
# with something to do — a draft REM prepared, a yes/no REM prepared, an agent that has finished — is above every
# line that only waits, however old the waiting one is; within a tier the longest wait comes first; and the grey
# reason of a line with work says the work, never only the days.
WORK_TODAY = ['summaryHere', 'agentDone', 'agentClause', 'agentWaits', 'glanceCut'] + TODAY_LIST
DAYS_JS = r'''
      // The day an ask arrived, counted back from the page's own as_of.
      const at = days => new Date(Date.UTC(2026, 10, 8) - days * 86400000).toISOString().slice(0, 10);
      daysSince = since => Math.round((Date.UTC(2026, 10, 8) - Date.parse(since + 'T00:00:00Z')) / 86400000);
'''


def test_a_line_with_work_ready_is_above_a_line_that_only_waited_longer():
    result = _rows_js(r"""
      const old = page('Ines Okafor', 'Ines asked for the invoice.', '- [1] outlook:cite-ines — 2026-09-14',
        {provider: 'outlook', thread: 'mail:outlook:ines', state: 'queued'}, {since: at(55)});
      const ready = page('Mara Ostrowski', 'Mara asked for a pilot review.', '- [1] outlook:cite-mara — 2026-10-27',
        {provider: 'outlook', thread: 'mail:outlook:mara', state: 'queued'}, {since: at(12)});
      ready._task = {agent: 'codex', result: 'completed', summary: 'Organised 91 pages of the pilot.'};
      // Python ranked the 55-day one first; the work is what decides.
      REM.today_queue = [queued(old, 'today'), queued(ready, 'today')];
      const rows = todayRowGroups(todayGroups([old, ready]));
      console.log(JSON.stringify({who: rows.map(row => row.group.r.title), work: rows.map(row => workReady(row.group)),
        waiting: rows.map(row => waitDays(row.group)),
        reasons: rows.map((row, i) => todayLine(row, i, rows.length).children[1]?.text)}));
    """, names=WORK_TODAY, prelude=TODAY_LIST_PRELUDE + DAYS_JS)
    # The finished agent's line is first, whatever the other one's age, and it says what can be done with it.
    assert result['who'] == ['Mara Ostrowski', 'Ines Okafor']
    assert result['work'] == [True, False] and result['waiting'] == [12, 55]
    # The report's own sentence, in the row's short shape: the verb and the amount (owner, 2026-11-30).
    assert result['reasons'][0] == 'Codex organised 91 pages'
    # The line with nothing to do still says its days, and only its days.
    assert result['reasons'][1] == 'Waiting 55 days for an answer.'


def test_a_prepared_draft_leads_and_says_it_can_be_sent_in_one_click():
    result = _rows_js(r"""
      const old = page('Fern Vale', 'Fern asked about the invoice.', '- [1] outlook:cite-fern — 2026-10-09',
        {provider: 'outlook', thread: 'mail:outlook:fern', state: 'queued'}, {since: at(30)});
      const drafted = page('Bea Lindqvist', 'Bea asked for the pilot numbers.', '- [1] outlook:cite-bea — 2026-11-03',
        {provider: 'outlook', thread: 'mail:outlook:bea', state: 'queued'}, {since: at(5)});
      drafted._draft = {status: 'prepared', provider: 'outlook', thread: 'mail:outlook:bea', body: ''};
      REM.today_queue = [queued(old, 'today'), queued(drafted, 'today')];
      const rows = todayRowGroups(todayGroups([old, drafted]));
      console.log(JSON.stringify({who: rows.map(row => row.group.r.title), work: rows.map(row => workReady(row.group)),
        reason: todayLine(rows[0], 0, rows.length).children[1]?.text}));
    """, names=WORK_TODAY, prelude=TODAY_LIST_PRELUDE + DAYS_JS)
    assert result['who'] == ['Bea Lindqvist', 'Fern Vale'] and result['work'] == [True, False]
    assert result['reason'] == 'Draft ready — about 30 seconds to send.'


def test_a_prepared_yes_no_is_work_and_only_waits_are_counted_by_days():
    result = _rows_js(r"""
      const ask = (name, days, i) => page(name, 'The user owes ' + name + ' an answer.', '- [1] outlook:cite-' + i + ' — 2026-11-01',
        {provider: 'outlook', thread: 'mail:outlook:' + i, state: 'queued'}, {since: at(days)});
      const short = ask('Mara Ostrowski', 3, 'mara'), long = ask('Vern Chan', 40, 'vern'), mid = ask('Tom Reilly', 12, 'tom');
      const approve = ask('Dina Titkova', 2, 'dina');
      // A yes/no REM prepared: the item is a task, not a queued reply, so its step is approve (as in the queue).
      approve._reply = {provider: 'outlook', thread: 'mail:outlook:dina', state: 'task'};
      approve._approval = {kind: 'task', keys: [doneKey(approve)]};
      // Python's order is the day it ranked them; the owner's order is work, then the longest wait.
      REM.today_queue = [short, long, mid, approve].map(entry => queued(entry, 'today'));
      const rows = todayRowGroups(todayGroups([short, long, mid, approve]));
      console.log(JSON.stringify({who: rows.map(row => row.group.r.title), work: rows.map(row => workReady(row.group)),
        reason: todayLine(rows[0], 0, rows.length).children[1]?.text,
        rest: rows.slice(1).map((row, i) => todayLine(row, i + 1, rows.length).children[1]?.text)}));
    """, names=WORK_TODAY, prelude=TODAY_LIST_PRELUDE + DAYS_JS)
    # The REM-prepared yes/no is first although it is the newest; the rest wait longest first.
    assert result['who'] == ['Dina Titkova', 'Vern Chan', 'Tom Reilly', 'Mara Ostrowski']
    assert result['work'] == [True, False, False, False]
    assert result['reason'] == 'REM prepared this — it only needs your yes/no.'
    # The row's own words for a wait: "for an answer" from a week on, the plain days before it.
    assert result['rest'] == ['Waiting 40 days for an answer.', 'Waiting 12 days for an answer.', 'Waiting 3 days.']


# Owner, 2026-11-30: the grey line pasted the agent's whole report — "已整理 91 条 PR 的审查索引并确认截图证据缺口；
# 尚未完成整组代码审查、测试或合并，留待早晨确认。" — which is long, cut by the row, and still the report's own voice.
# The row takes the first clause, keeps the verb and the amount, says the one thing he must do, and never the narration.
AGENT_REPORT = ('已整理 91 条 PR 的审查索引并确认截图证据缺口；尚未完成整组代码审查、测试或合并，留待早晨确认。')


def _zh_js(body):
    page = TEMPLATE.read_text()
    ui = page[page.index('  zh: {') + len('  zh: '):page.index('\n};\nfunction t(')]
    return ";\nUI.zh = " + ui + "; uiLanguage = 'zh';\n" + body


def _report_row(entry_summary, name='Roger Yao'):
    return _rows_js(r"""
      const entry = page('""" + name + r"""', 'Jalaj asked the user to review and merge the team’s upstream PR series in order.',
        '- [1] outlook:cite-roger — 2026-11-17', {provider: 'outlook', thread: 'mail:outlook:pr', state: 'task'},
        {since: at(12)});
      entry._task = {agent: 'codex', result: 'completed', summary: """ + json.dumps(entry_summary) + r"""};
      REM.today_queue = [queued(entry, 'today')];
      const row = todayRowGroups(todayGroups([entry]))[0];
      const reason = todayLine(row, 0, 1).children[1].text;
      console.log(JSON.stringify({reason, chars: [...reason].length, han: (reason.match(/[\u4e00-\u9fff]/g) || []).length}));
    """, names=WORK_TODAY, prelude=TODAY_LIST_PRELUDE + DAYS_JS + _zh_js(''))


def test_the_agents_report_is_one_short_clause_the_owner_can_act_on():
    result = _report_row(AGENT_REPORT)
    # What it did, and what he must do — not its plan for the morning, and not the rest of the audit.
    assert result['reason'] == 'Codex 已整理 91 条，等你确认'
    # A row's reason is a glance: no more than 30 汉字 and 60 characters.
    assert result['han'] <= 30 and result['chars'] <= 60


def test_a_report_with_nothing_but_its_own_narration_says_only_that_it_is_done():
    for summary in ['', '留待早晨确认。', '   ']:
        result = _report_row(summary)
        assert result['reason'] == 'Codex 已做完', summary


def test_a_long_first_clause_is_cut_at_the_glance_and_ends_with_an_ellipsis():
    result = _report_row('已核对完毕并整理了全部往来邮件证据与时间线以及每一封回信的措辞与附件共四十七件材料并逐项标注了缺口。')
    assert result['reason'].endswith('…')
    assert result['han'] <= 30 and result['chars'] <= 60


def test_the_english_row_says_the_same_short_sentence():
    result = _rows_js(r"""
      const entry = page('Roger Yao', 'Jalaj asked the user to review and merge the team’s upstream PR series in order.',
        '- [1] outlook:cite-roger — 2026-11-17', {provider: 'outlook', thread: 'mail:outlook:pr', state: 'task'},
        {since: at(12)});
      entry._task = {agent: 'codex', result: 'completed',
        summary: 'Organised 91 pages of the pilot; still the raw specs, prices and cases are missing, awaiting your confirmation.'};
      REM.today_queue = [queued(entry, 'today')];
      const row = todayRowGroups(todayGroups([entry]))[0];
      console.log(JSON.stringify({reason: todayLine(row, 0, 1).children[1].text}));
    """, names=WORK_TODAY, prelude=TODAY_LIST_PRELUDE + DAYS_JS)
    assert result['reason'] == 'Codex organised 91 pages, waiting for your yes'
