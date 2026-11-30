"""The owner's reader shows each counterpart's policy and takes his never sentence (#3542). Fictional people only."""

import json

import pytest

from connectonion.network.trust import nodes
from connectonion.rem import policy_view, reader
from connectonion.rem.files import Notebook, RemError
from tests.unit.test_rem_live_reader import call, host  # noqa: F401


def page(root, record, title):
    path = root / record
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'# {title}\n\n## Facts\n- Email: {record.split("/")[1][:-3]}@example.com\n', encoding='utf-8')


def policy(root, node_id, text):
    path = root / (node_id + nodes.SUFFIX)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def book(root):
    """Two people who both manage one agent, the owner's own laptop, a client's server, and a model provider."""
    page(root, 'people/mara.md', 'Mara Quill')
    page(root, 'people/tomas.md', 'Tomas Reyes')
    page(root, 'devices/client-server.md', 'Fernhill server')
    manages = 'edges:\n  - {rel: manages, to: agents/shared-desk, verified: owner}\n'
    policy(root, 'people/mara', '---\nkind: person\ntrust: {level: contact}\n' + manages + '---\nPartner for three years.\n')
    policy(root, 'people/tomas', '---\nkind: person\nedges:\n  - {rel: manages, to: agents/shared-desk, verified: none}\n---\n')
    policy(root, 'agents/shared-desk', '---\nkind: agent\naudience: private\n---\nThe team agent.\n')
    policy(root, 'devices/my-laptop', '---\nkind: device\nreach: [local]\nstore_level: sensitive\n'
           'edges:\n  - {rel: belongs_to, to: me, verified: owner}\n---\n')
    policy(root, 'devices/client-server', '---\nkind: device\nreach: ["ssh fernhill"]\nstore_level: personal\n'
           'edges:\n  - {rel: belongs_to, to: people/mara, verified: owner}\n---\n')
    policy(root, 'services/model-provider', '---\nkind: service\npurpose: writes the pages\nretention: 30 days\n---\n')
    nodes.set_never(root, 'people/mara', 'fundraising')
    nodes.compile(root)
    return root


def records(root, **options):
    return {record['path']: record for record in reader.snapshot(root, **options)['records']}


def test_a_policy_file_beside_a_page_is_not_a_second_page(tmp_path):
    book(tmp_path)

    assert Notebook(tmp_path).list('people') == ['people/mara.md', 'people/tomas.md']


def test_the_owners_reader_carries_each_policy_and_someone_without_one_is_a_stranger_with_nothing_open(tmp_path):
    """A person nobody wrote a policy for used to carry no policy, so their page had no section and nowhere to
    make the first choice; the old "no permissions inferred yet" panel sat there instead. They now carry the
    unwritten one: a stranger, nothing open. The owner's own page carries none."""
    found = records(book(tmp_path), local=True)

    mara = found['people/mara.md']['policy']
    assert (mara['level'], mara['never'], mara['open'], mara['waiting']) == ('contact', ['fundraising'], [], 0)
    assert {'rel': 'manages', 'other': 'agents/shared-desk', 'out': True, 'verified': True} in mara['edges']
    page(tmp_path, 'people/nobody.md', 'Nobody Yet')
    nobody = records(tmp_path, local=True)['people/nobody.md']['policy']
    assert (nobody['level'], nobody['topics'], nobody['unwritten']) == ('stranger', [], True)
    assert 'unwritten' not in mara and mara['body'] == 'Partner for three years.'


def test_a_shared_agent_names_everyone_who_manages_it_and_which_links_are_verified(tmp_path):
    agent = records(book(tmp_path), local=True)['agents/shared-desk.md']

    assert agent['policy_only'] and agent['title'] == 'Shared Desk' and agent['category'] == 'agents'
    assert set(agent['policy']['reaches']) == {'people/mara', 'people/tomas'}
    assert {(edge['other'], edge['verified']) for edge in agent['policy']['edges']} == {
        ('people/mara', True), ('people/tomas', False)}
    assert agent['policy']['audience'] == 'private'


def test_a_device_says_how_it_is_reached_and_whose_it_is(tmp_path):
    found = records(book(tmp_path), local=True)

    mine, theirs = found['devices/my-laptop.md']['policy'], found['devices/client-server.md']['policy']
    assert (mine['reach'], mine['store_level'], mine['reaches']) == (['local'], 'sensitive', ['me'])
    assert theirs['reaches'] == ['people/mara']
    assert 'policy_only' not in found['devices/client-server.md']


def test_services_are_listed_for_the_devices_page_and_are_not_records(tmp_path):
    snapshot = reader.snapshot(book(tmp_path), local=True)

    assert snapshot['services'] == [{'node': 'services/model-provider', 'title': 'Model Provider',
                                     'purpose': 'writes the pages', 'retention': '30 days'}]
    assert not [record for record in snapshot['records'] if record['path'].startswith('services/')]


@pytest.mark.parametrize('options', [{'local': False}, {'local': True, 'public_only': True}])
def test_no_policy_leaves_the_owners_own_reader(tmp_path, options):
    snapshot = reader.snapshot(book(tmp_path), **options)

    assert 'fundraising' not in json.dumps(snapshot)
    assert not any('policy' in record or record.get('policy_only') for record in snapshot['records'])
    assert snapshot['services'] == []


def test_a_problem_the_compiler_found_is_shown_on_that_node_only(tmp_path):
    book(tmp_path)
    policy(tmp_path, 'people/tomas', '---\nkind: person\ntrust: {level: admin}\n---\n')
    nodes.compile(tmp_path)
    found = records(tmp_path, local=True)

    assert [problem['field'] for problem in found['people/tomas.md']['policy']['problems']] == ['trust.level']
    assert found['people/mara.md']['policy']['problems'] == []


def modes(policy):
    return {row['topic']: row['mode'] for row in policy['topics']}


def test_one_topic_is_in_exactly_one_state_and_the_choice_decides_what_flows(tmp_path):
    from connectonion.network.trust import flow
    book(tmp_path)
    fact = [{'title': 'Harbour progress', 'tags': ['project progress'], 'level': 'personal'}]
    send = lambda: flow.should_flow(tmp_path, fact, ['people/tomas'], 'gmail', judge=lambda brief: True).outcome

    auto = policy_view.edit(tmp_path, 'people/tomas.md', 'topic', '  project   progress ', 'auto')
    assert modes(auto['policy']) == {'project progress': 'auto'} and send() == 'allow'

    asks = policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'project progress', 'ask')
    assert modes(asks['policy']) == {'project progress': 'ask'} and send() == 'ask'
    assert asks['policy']['waiting'] == 0 and records(tmp_path, local=True)['people/tomas.md']['policy']['waiting'] == 1

    never = policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'project progress', 'never')
    assert modes(never['policy']) == {'project progress': 'never'} and send() == 'deny'

    lifted = policy_view.edit(tmp_path, 'people/tomas.md', 'lift', 'project progress')
    assert lifted['policy']['topics'] == []
    assert 'Partner for three years.' in (tmp_path / 'people/mara.policy.md').read_text()


def test_what_the_night_suggests_waits_for_his_choice_and_any_choice_settles_it(tmp_path):
    book(tmp_path)
    nodes.add_suggest(tmp_path, 'people/tomas', 'pricing', ['pricing'], why='he asked twice')
    nodes.compile(tmp_path)

    shown = records(tmp_path, local=True)['people/tomas.md']['policy']
    assert shown['topics'] == [{'topic': 'pricing', 'tags': ['pricing'], 'mode': 'suggested', 'why': 'he asked twice'}]
    assert shown['open'] == []

    chosen = policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'pricing', 'ask', ['pricing'])
    assert modes(chosen['policy']) == {'pricing': 'ask'}


def test_the_nights_policy_changes_reach_the_owners_reader_and_an_absent_file_gives_none(tmp_path):
    from connectonion.rem.files import state_path, write_json
    book(tmp_path)
    assert reader.snapshot(tmp_path, local=True)['policy_changes'] is None

    write_json(state_path(tmp_path, 'policy-changes.json'), {'at': '2026-11-30T03:00:00Z', 'refused': [], 'problems': [], 'policies': [
        {'node': 'people/mara', 'flows_by_itself': ['pilot usage'], 'waits_for_you': ['pricing'], 'waits_for_others': []},
        {'node': 'services/model-provider', 'flows_by_itself': [], 'waits_for_you': [], 'waits_for_others': []}]})

    assert reader.snapshot(tmp_path, local=True)['policy_changes'] == {'at': '2026-11-30T03:00:00Z', 'projects': [], 'policies': [
        {'page': 'people/mara.md', 'flows_by_itself': ['pilot usage'], 'discussed': [], 'waits_for_you': ['pricing'], 'waits_for_others': []}]}
    assert reader.snapshot(tmp_path, local=False)['policy_changes'] is None
    assert reader.snapshot(tmp_path, local=True, public_only=True)['policy_changes'] is None


def test_an_ask_that_is_someone_elses_to_answer_names_them(tmp_path):
    book(tmp_path)
    nodes.set_topic(tmp_path, 'people/tomas', 'her diagnosis', ['health'], 'ask', by='people/mara')
    nodes.compile(tmp_path)

    row = records(tmp_path, local=True)['people/tomas.md']['policy']['topics'][0]
    assert (row['mode'], row['by']) == ('ask', 'people/mara')


@pytest.mark.parametrize('target, action, words, mode', [
    ('people/../../etc.md', 'topic', 'x', 'never'), ('projects/harbour.md', 'topic', 'x', 'never'),
    ('services/model-provider.md', 'topic', 'x', 'never'), ('people/mara.md', 'topic', 'x', 'open'),
    ('people/mara.md', 'topic', 'x', None), ('people/mara.md', 'never', 'x', None),
    ('people/mara.md', 'topic', '   ', 'auto'), ('people/mara.md', 'topic', 'x' * 201, 'auto')])
def test_an_edit_the_page_does_not_offer_is_refused_and_changes_nothing(tmp_path, target, action, words, mode):
    book(tmp_path)
    before = (tmp_path / '.state/flows.jsonl').read_text()

    with pytest.raises(RemError):
        policy_view.edit(tmp_path, target, action, words, mode)

    assert (tmp_path / '.state/flows.jsonl').read_text() == before


def test_the_policy_route_is_the_owners_only(host):
    page(host.root, 'people/mara.md', 'Mara Quill')
    payload = json.dumps({'page': 'people/mara.md', 'action': 'topic', 'words': 'fundraising', 'mode': 'never'}).encode()
    cookie = f'co_rem={host.token}'

    assert call(host.routes, 'POST', '/rem/policy', body=payload)[0] == 401
    assert not (host.root / 'people/mara.policy.md').exists()

    status, _, body = call(host.routes, 'POST', '/rem/policy', cookie=cookie, body=payload)
    assert status == 200 and json.loads(body)['policy']['never'] == ['fundraising']
    assert nodes.index(host.root)['nodes']['people/mara']['never'] == ['fundraising']

    for bad in ({'page': 'people/mara.md', 'action': 'level', 'words': 'admin'}, {'page': 'people/../x.md', 'action': 'topic', 'words': 'x', 'mode': 'never'},
                {'page': 'people/mara.md', 'action': 'topic', 'mode': 'auto'}, {'page': 'projects/x.md', 'action': 'topic', 'words': 'x', 'mode': 'auto'},
                {'page': 'people/mara.md', 'action': 'topic', 'words': 'x', 'mode': 'auto', 'tags': 'x'}, []):
        assert call(host.routes, 'POST', '/rem/policy', cookie=cookie, body=json.dumps(bad).encode())[0] == 400


def test_the_nights_change_names_the_other_approver_as_their_page_does(tmp_path):
    import json
    from connectonion.rem import policy_view
    (tmp_path / 'people').mkdir()
    (tmp_path / 'people' / 'mara-ostrowski.md').write_text('# Mara Ostrowski\n')
    (tmp_path / '.state').mkdir()
    (tmp_path / '.state' / 'policy-changes.json').write_text(json.dumps({'at': '2026-11-30', 'policies': [
        {'node': 'people/tomas', 'waits_for_others': ["Mara's contract (people/mara-ostrowski)"]}]}))

    changed = policy_view.night_changes(tmp_path)

    assert changed['policies'][0]['waits_for_others'] == ["Mara's contract (Mara Ostrowski)"]


def test_a_machine_nobody_claimed_says_so_and_the_owners_answer_is_his_decision(host):
    policy(host.root, 'devices/staging', '---\nkind: device\nreach: ["ssh deploy@staging"]\n---\n')
    nodes.compile(host.root)
    cookie = f'co_rem={host.token}'
    assert records(host.root, local=True)['devices/staging.md']['policy']['unclaimed'] is True

    status, _, body = call(host.routes, 'POST', '/rem/policy', cookie=cookie,
                           body=json.dumps({'page': 'devices/staging.md', 'action': 'owner', 'mode': 'mine'}).encode())

    answered = json.loads(body)['policy']
    assert status == 200 and 'unclaimed' not in answered
    assert {'rel': 'belongs_to', 'other': 'me', 'out': True, 'verified': True} in answered['edges']
    for bad in ({'page': 'people/mara.md', 'action': 'owner', 'mode': 'mine'}, {'page': 'devices/staging.md', 'action': 'owner', 'mode': 'ours'}):
        assert call(host.routes, 'POST', '/rem/policy', cookie=cookie, body=json.dumps(bad).encode())[0] == 400


def test_a_counterpart_whose_policy_changed_only_in_its_body_is_not_listed_with_nothing_under_it(tmp_path):
    from connectonion.rem.files import state_path, write_json
    book(tmp_path)
    write_json(state_path(tmp_path, 'policy-changes.json'), {'at': '2026-11-30T03:00:00Z', 'policies': [
        {'node': 'people/mara', 'flows_by_itself': [], 'waits_for_you': [], 'waits_for_others': []},
        {'node': 'people/tomas', 'flows_by_itself': [], 'waits_for_you': ['pricing'], 'waits_for_others': []}]})

    assert [row['page'] for row in reader.snapshot(tmp_path, local=True)['policy_changes']['policies']] == ['people/tomas.md']


def test_a_topic_he_only_discussed_is_known_and_the_one_he_chose_is_auto(tmp_path):
    """Both were drawn as 自动 selected, so 24 topics the night read from his mail looked like 24 things REM had
    decided to send by itself. `known` has no choice selected; choosing 自动 on it makes it his."""
    from connectonion.network.trust import record
    book(tmp_path)
    sent = record.append(tmp_path, flow='tell', what=[{'title': 'Pilot pricing'}], to=['people/mara'], via='gmail',
                         decided_by='owner', outcome='allow', rule='observed', source='observed')
    nodes.add_open(tmp_path, 'people/mara', 'pilot pricing', ['pricing'], 'personal', sent['id'])
    nodes.set_topic(tmp_path, 'people/mara', 'usage export', ['usage'], 'auto')
    nodes.compile(tmp_path)

    rows = {row['topic']: row for row in records(tmp_path, local=True)['people/mara.md']['policy']['topics']}

    assert (rows['pilot pricing']['mode'], rows['usage export']['mode']) == ('known', 'auto')

    chosen = policy_view.edit(tmp_path, 'people/mara.md', 'topic', 'pilot pricing', 'auto', ['pricing'])
    assert {row['topic']: row['mode'] for row in chosen['policy']['topics']}['pilot pricing'] == 'auto'


def test_a_topic_he_changes_stays_on_its_line_and_a_new_one_goes_last(tmp_path):
    book(tmp_path)
    for topic, mode in (('pricing', 'ask'), ('pilot usage', 'auto'), ('renewal', 'ask')):
        policy_view.edit(tmp_path, 'people/tomas.md', 'topic', topic, mode)
    order = lambda: [row['topic'] for row in records(tmp_path, local=True)['people/tomas.md']['policy']['topics']]
    assert order() == ['pricing', 'pilot usage', 'renewal']

    policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'pricing', 'auto')
    policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'pilot usage', 'never')
    policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'handover', 'auto')

    assert order() == ['pricing', 'pilot usage', 'renewal', 'handover']
    assert modes(policy_view.policies(tmp_path)['people/tomas.md']) == {
        'pricing': 'auto', 'pilot usage': 'never', 'renewal': 'ask', 'handover': 'auto'}


def test_a_file_written_before_the_order_was_kept_still_keeps_each_topic_on_its_line(tmp_path):
    from connectonion.network.trust import record
    book(tmp_path)
    for topic in ('pricing', 'pilot usage', 'renewal'):
        sent = record.append(tmp_path, flow='tell', what=[{'title': topic}], to=['people/tomas'], via='gmail',
                             decided_by='owner', outcome='allow', rule='observed', source='observed')
        nodes.add_open(tmp_path, 'people/tomas', topic, [topic], 'personal', sent['id'])
    import yaml
    file = tmp_path / 'people/tomas.policy.md'
    config, body = nodes.parse_policy(file.read_text())
    del config['flow']['order']   # as the night's first runs wrote it
    file.write_text('---\n' + yaml.safe_dump(config, allow_unicode=True, sort_keys=False) + '---\n' + body + '\n')
    assert 'order' not in file.read_text()

    policy_view.edit(tmp_path, 'people/tomas.md', 'topic', 'pricing', 'auto', ['pricing'])

    assert [row['topic'] for row in policy_view.policies(tmp_path)['people/tomas.md']['topics']] == ['pricing', 'pilot usage', 'renewal']


# A project can be public: its page has the choice, a person's page says why something went, an agent says what it did

def test_a_project_page_carries_the_owners_choice_or_the_nights_reason_and_the_route_sets_it(host):
    page(host.root, 'projects/onion.md', 'Onion')
    nodes.suggest_public(host.root, 'projects/onion', {'repo': 'example/onion'})
    nodes.compile(host.root)
    cookie = f'co_rem={host.token}'
    assert records(host.root, local=True)['projects/onion.md']['policy'] == {
        'project': True, 'public': None, 'suggested': {'repo': 'example/onion'}}
    assert reader.snapshot(host.root, local=True)['policy_changes']['projects'] == [{'page': 'projects/onion.md', 'suggested_public': True}]

    status, _, body = call(host.routes, 'POST', '/rem/policy', cookie=cookie,
                           body=json.dumps({'page': 'projects/onion.md', 'action': 'public', 'mode': 'auto'}).encode())

    assert status == 200 and json.loads(body)['policy'] == {'project': True, 'public': 'auto', 'suggested': None}
    snapshot = reader.snapshot(host.root, local=True)
    assert snapshot['public_projects'] == [{'page': 'projects/onion.md', 'title': 'Onion'}]
    assert snapshot['policy_changes'] is None   # he chose: nothing waits
    assert reader.snapshot(host.root, local=True, public_only=True)['public_projects'] == []
    for bad in ({'page': 'people/mara.md', 'action': 'public', 'mode': 'auto'}, {'page': 'projects/onion.md', 'action': 'public', 'mode': 'all'}):
        assert call(host.routes, 'POST', '/rem/policy', cookie=cookie, body=json.dumps(bad).encode())[0] == 400


def test_an_agent_page_says_the_last_things_it_was_handed(tmp_path):
    from connectonion.network.trust import record
    book(tmp_path)
    for number in range(7):
        record.append(tmp_path, flow='hand', what=[{'title': f'task {number}'}], to=['agents/shared-desk'], via='task',
                      decided_by='rule', outcome='allow', at=f'2026-11-2{number}T01:00:00Z')

    handed = records(tmp_path, local=True)['agents/shared-desk.md']['policy']['handed']

    assert [row['title'] for row in handed] == ['task 6', 'task 5', 'task 4', 'task 3', 'task 2']
    assert 'handed' not in records(tmp_path, local=True)['people/mara.md']['policy']
