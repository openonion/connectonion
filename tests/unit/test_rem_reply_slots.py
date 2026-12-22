"""A reply that needs a time or a yes/no offers choices to click, not a box to type in (#3301).

The case: a correspondent asks for another meeting time. The drafter leaves the owner a slot
【需要你：<what> — <by when>】; REM must say what kind of answer it wants, so the reader
can offer buttons (a yes/no, named options, openings from the calendar) instead of a box.
"""

import json

import pytest

from connectonion.rem import drafts
from connectonion.rem.files import RemError

SLOT = '【需要你：另约一个会面时间 — 未约定】'
BODY = 'Thanks for flagging the clash. Would ' + SLOT + ' work for you instead?'


def _check(needs_owner, body=BODY):
    task = {'row': {'material': [{'source': 'gmail:one'}]}, 'candidate': 'candidate.json', 'verdict': {'send': 'owner'}}
    value = {'body': body, 'sources': ['gmail:one'], 'verdict': 'reply', 'send': 'owner', 'needs_owner': needs_owner}
    return drafts.check(task, {'result': json.dumps(value)})


# ---- slot kinds -------------------------------------------------------------------------------

def test_a_bare_slot_asking_for_a_time_is_read_as_a_time():
    assert drafts.slot_spec(SLOT)['kind'] == 'time'
    assert drafts.slot_spec('【需要你：预算上限 — 11月30日】')['kind'] == 'text'


def test_the_date_after_the_dash_does_not_make_a_slot_a_time():
    # "by when" is a date, not the thing asked: only the asked part is read.
    assert drafts.slot_spec('【需要你：报价上限 — 日期未约定】')['kind'] == 'text'
    assert drafts.slot_spec('【需要你：报价是否接受 — 日期未约定】')['kind'] == 'yes_no'
    # A past date to report is not a meeting time (this legacy compound slot reads as its yes/no part).
    assert drafts.slot_spec('【需要你：确认是否已发邮件，并补上发送日期 — 未约定日期】')['kind'] == 'yes_no'
    assert drafts.slot_spec('【需要你：你可开会的日期、时间及时区 — 日期未约定】')['kind'] == 'time'


def test_a_declared_time_slot_with_a_window_is_kept():
    entry = {'slot': SLOT, 'kind': 'time', 'window': {'from': '2026-11-24', 'to': '2026-11-28'}}
    assert _check([entry])['needs_owner'] == [entry]


def test_a_declared_yes_no_slot_carries_both_answers():
    slot = '【需要你：周四下午是否可以 — 未约定】'
    entry = {'slot': slot, 'kind': 'yes_no', 'choices': [{'label': '可以', 'text': 'Thursday afternoon works.'},
                                                         {'label': '不行', 'text': "Thursday afternoon doesn't work for me."}]}
    assert _check([entry], body='Hi, ' + slot)['needs_owner'] == [entry]


@pytest.mark.parametrize('entry, problem', [
    ({'slot': '【需要你：别的 — 未约定】', 'kind': 'time'}, 'verbatim'),
    ({'slot': SLOT, 'kind': 'date'}, 'kind must be'),
    ({'slot': SLOT, 'kind': 'text'}, 'never text'),  # a time ask can't be text at all
])
def test_a_malformed_declared_slot_is_refused_with_the_fix(entry, problem):
    with pytest.raises(RemError, match=problem) as error:
        _check([entry])
    assert 'Fix candidate.json' in str(error.value)


@pytest.mark.parametrize('extra, kept', [
    ({'window': {'from': 'next week'}}, {}),
    ({'window': {'from': '2026-11-24', 'to': 'Friday'}}, {'window': {'from': '2026-11-24'}}),
    ({'proposed': 'Monday 2pm'}, {}),
    ({'count': 9}, {}),
    ({'count': 1}, {}),
])
def test_a_malformed_hint_is_dropped_and_the_draft_is_kept(extra, kept):
    # 2026-12-01 clone run: a good reply was refused over a bad `window`. A hint is not worth a draft.
    assert _check([{'slot': SLOT, 'kind': 'time', **extra}])['needs_owner'] == [{'slot': SLOT, 'kind': 'time', **kept}]


def test_a_yes_no_without_usable_answers_keeps_its_kind_and_a_choose_without_options_is_text():
    yes, pick = '【需要你：周四下午是否可以 — 未约定】', '【需要你：发送方式 — 未约定】'
    result = _check([{'slot': yes, 'kind': 'yes_no', 'choices': [{'label': '可以', 'text': 'Yes.'}]},
                     {'slot': pick, 'kind': 'choose', 'choices': 'attachment'}], body=yes + ' ' + pick)
    assert result['needs_owner'] == [{'slot': yes, 'kind': 'yes_no'}, {'slot': pick, 'kind': 'text'}]


def test_plain_string_slots_still_pass_unchanged():
    assert _check([SLOT])['needs_owner'] == [SLOT]


def test_slot_specs_follow_the_body_in_order_and_prefer_the_declared_kind():
    second = '【需要你：预算上限 — 11月30日】'
    body = BODY + ' Also ' + second
    specs = drafts.slot_specs(body, [{'slot': second, 'kind': 'yes_no', 'choices': []}])
    assert [(spec['slot'], spec['kind']) for spec in specs] == [(SLOT, 'time'), (second, 'yes_no')]


# ---- spec #3312 D: yes/no is never a typing box; one answer per slot --------------------------

@pytest.mark.parametrize('slot', ['【需要你：确认是否已将这封邮件转发给全体团队成员 — 未约定日期】',
                                  '【需要你：能否参加周四的复盘 — 日期未约定】',
                                  '【需要你：Confirm whether the OAuth app grants Notes.Read — date not agreed】'])
def test_a_confirm_whether_slot_is_read_as_a_yes_no(slot):
    assert drafts.slot_spec(slot)['kind'] == 'yes_no'


def test_a_declared_choose_slot_carries_its_options():
    slot = '【需要你：发送方式 — 未约定】'
    entry = {'slot': slot, 'kind': 'choose', 'choices': [{'label': '附件', 'text': 'attached'},
                                                         {'label': '共享文件夹', 'text': 'in the shared folder'},
                                                         {'label': '下周当面给', 'text': 'in person next week'}]}
    assert _check([entry], body='The receipts are ' + slot + '.')['needs_owner'] == [entry]


@pytest.mark.parametrize('slot', ['【需要你：确认是否接受周一下午2点的演示，并填写见面地点 — 11月23日】',
                                  '【需要你：确认是否已发邮件；补上发送日期 — 未约定日期】',
                                  '【需要你：Confirm whether Monday works and provide the room — date not agreed】'])
def test_a_slot_asking_two_things_is_refused_so_the_drafter_splits_it(slot):
    with pytest.raises(RemError, match='one answer per slot') as error:
        _check([slot], body='Hi, ' + slot)
    assert 'Fix candidate.json' in str(error.value)


def test_the_split_form_of_that_ask_passes():
    yes = '【需要你：确认是否接受周一下午2点的演示 — 11月23日】'
    place = '【需要你：见面地点 — 11月23日】'
    entries = [{'slot': yes, 'kind': 'yes_no', 'choices': [{'label': '接受', 'text': 'Monday at 2pm works.'},
                                                           {'label': '换时间', 'text': 'Monday at 2pm does not work for me.'}]},
               {'slot': place, 'kind': 'text'}]
    assert _check(entries, body=yes + ' We can meet at ' + place + '.')['needs_owner'] == entries



# ---- an ask for times is never a typing box (owner, 2026-11-22) -------------------------------

@pytest.mark.parametrize('words', ['提供两个现在可通话的日期和时间', '你几点方便', '你下周什么时候有空',
                                   'your availability next week', 'when you can meet'])
def test_a_text_slot_asking_for_a_time_is_refused(words):
    slot = f'【需要你：{words} — 日期未约定】'
    with pytest.raises(RemError, match='kind time, never text'):
        _check([{'slot': slot, 'kind': 'text'}], body='Hi, ' + slot)


def test_a_time_slot_can_ask_for_two_times():
    slot = '【需要你：提供两个现在可通话的日期和时间 — 日期未约定】'
    entry = {'slot': slot, 'kind': 'time', 'count': 2}
    assert _check([entry], body='Would ' + slot + ' (Sydney time) suit you?')['needs_owner'] == [entry]
