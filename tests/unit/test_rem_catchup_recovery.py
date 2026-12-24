"""Previously a transient workspace lookup ended the night before a turn started."""
import ssl
from unittest.mock import Mock

import pytest
import requests

from connectonion.rem import catchup, native_round, org_links, runner, schedule
from connectonion.rem.files import state_path, write_json
from connectonion.useful_tools.gmail_mailbox import GmailMailbox, MailboxError


def test_interrupted_round_counts_live_backlog(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'round.json'), {'catchup_night': 2, 'pending': 'unfinished'})
    monkeypatch.setattr(native_round, 'translations_waiting', lambda root: 314)
    assert catchup._counts(tmp_path, 2)['translations_waiting'] == 314


def test_dated_activity_is_not_a_job():
    who = '## Who they are\n- 2026-11-04: Studying on weekends. [1]'
    assert not org_links.org_errors('people/a.md', who, '')
    assert org_links.org_errors('people/a.md', who.replace('2026-11-04', '2024–2026'), '')


@pytest.mark.parametrize('recovered', [False, True])
def test_only_retry_workspace_failure_before_start(monkeypatch, tmp_path, recovered):
    monkeypatch.setattr('time.sleep', lambda _: None)
    error = runner.WorkspaceUnavailable('offline')
    work = Mock(side_effect=[error, {'usage': None} if recovered else error])
    monkeypatch.setattr(runner, 'run_task', work)
    native = Mock(TaskFault=ValueError)
    native.settle.return_value = {'outcome': 'accepted'}
    task = dict(id='pending', material=str(tmp_path), stage='translate')
    if recovered:
        assert schedule._run_one(tmp_path, native, runner, task, {}, {})['outcome'] == 'accepted'
        native.settle.assert_called_once()
    else:
        with pytest.raises(runner.WorkspaceUnavailable):
            schedule._run_one(tmp_path, native, runner, task, {}, {})
        native.settle.assert_not_called()
    assert work.call_count == 2
    native.park.assert_not_called()


def test_retry_gmail_read_transport_only(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)
    mailbox = GmailMailbox()
    mailbox._mailbox_read = Mock(side_effect=[requests.exceptions.SSLError(), {'id': 'a'},
                                             MailboxError('permission_denied', 'forbidden')])
    assert mailbox._mailbox_get('messages') == {'id': 'a'}
    with pytest.raises(MailboxError):
        mailbox._mailbox_get('messages')
    assert mailbox._mailbox_read.call_count == 3


def test_dated_note_keeps_explicit_organisation_links():
    who = '## Who they are\n- 2026-11-04: Joined [Acme](../orgs/acme.md). [1]'
    assert org_links.new_org_links('', who) == [{'title': 'Acme', 'record': 'orgs/acme.md'}]


def test_depth_summary_includes_distinct_causes(tmp_path):
    rounds = [{'enrich': 'refused', 'enrich_cause': 'no organisation'}, {'enrich': 'failed: offline'}]
    row = catchup._depth_counts(tmp_path, {'rounds': rounds, 'stopped': ''}, {})
    assert 'offline' in row['not_deepened_reason'] and 'no organisation' in row['not_deepened_reason']


def test_gmail_account_discovery_retries_only_transient_errors(monkeypatch):
    from connectonion.provider_credentials import ProviderCredentialError
    from connectonion.useful_tools.gmail import Gmail
    monkeypatch.setattr('time.sleep', lambda _: None)
    gmail = Gmail.__new__(Gmail)
    service = Mock()
    service.users().getProfile.return_value.execute.return_value = {'emailAddress': 'me@example.test'}
    gmail._get_service = Mock(side_effect=[ProviderCredentialError('network_error', 'offline', ''), service])
    assert gmail.get_account_email() == 'me@example.test'
    assert gmail._get_service.call_count == 2


def test_retry_respects_overnight_cutoff(monkeypatch, tmp_path):
    monkeypatch.setattr('time.sleep', lambda _: None)
    monkeypatch.setattr(native_round, 'overnight_wave_policy', lambda config: 'stop')
    work = Mock(side_effect=runner.WorkspaceUnavailable('offline'))
    monkeypatch.setattr(runner, 'run_task', work)
    task = dict(id='pending', material=str(tmp_path), stage='translate')
    with pytest.raises(runner.WorkspaceUnavailable, match='deferred'):
        schedule._run_one(tmp_path, Mock(TaskFault=ValueError), runner, task, {}, {})
    work.assert_called_once()


@pytest.mark.parametrize("failure", [ConnectionResetError(), TimeoutError(), ssl.SSLEOFError()])
def test_gmail_profile_retries_socket_failures(monkeypatch, failure):
    from connectonion.useful_tools.gmail import Gmail
    monkeypatch.setattr('time.sleep', lambda _: None)
    gmail = Gmail.__new__(Gmail)
    gmail._get_service = Mock()
    fetch = gmail._get_service().users().getProfile.return_value.execute
    fetch.side_effect = [failure, {'emailAddress': 'me@example.test'}]
    assert gmail.get_account_email() == 'me@example.test'
    assert fetch.call_count == 2
