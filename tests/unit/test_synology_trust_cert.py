"""co syno login accepts one named certificate by its fingerprint, and only that one."""
import json
import socket

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import synology_commands
from connectonion.cli.main import app
from connectonion.useful_tools.synology_connection import fingerprint
from connectonion.useful_tools.synology_profiles import ProfileStore
from connectonion.useful_tools.synology_transport import SynologyError, SynologyTransport
from tests.unit.synology_certificates import certificates
from tests.unit.test_synology_connection_errors import no_proxy, serve  # noqa: F401 - fixtures


@pytest.fixture
def nas(tmp_path, serve, monkeypatch):  # noqa: F811
    """A NAS on a LAN address with a factory certificate: unknown signer, other name."""
    certificate, key, _ = certificates(tmp_path / 'factory', 'synology')
    monkeypatch.setattr('connectonion.useful_tools.synology.Synology.connectivity',
                        lambda self: self._json_request('GET', '/webapi/query.cgi'))
    return f'https://127.0.0.1:{serve(certificate, key)}', certificate.read_text()


def login(url, *flags):
    return CliRunner().invoke(app, ['syno', 'login', '--url', url, '--username', 'alice', '--password-stdin',
                                    '--credential-store', 'file', *flags], input='secret\n')


def ask(url, trusted):
    client = SynologyTransport(url, 'alice', sid='opaque', trusted_cert=trusted)
    try:
        return client._json_request('GET', '/webapi/query.cgi')
    finally:
        client._close_client()


def test_login_without_a_terminal_prints_the_fingerprint_and_saves_nothing(nas):
    url, certificate = nas
    result = login(url, '--json')
    error = json.loads(result.stdout)['error']
    assert result.exit_code == 1 and error['code'] == 'tls_error'
    assert fingerprint(certificate) in error['message'] and '--trust-cert' in error['message']
    assert ProfileStore().list()['items'] == []


@pytest.mark.parametrize('typed', [str, str.lower, lambda text: text.replace(':', '')])
def test_the_matching_fingerprint_signs_in_and_later_commands_use_it(nas, typed):
    url, certificate = nas
    result = login(url, '--trust-cert', typed(fingerprint(certificate)), '--json')
    assert result.exit_code == 0, result.output
    profile = ProfileStore().selected()
    assert ask(url, profile['trusted_cert'])['success'] is True
    listed = CliRunner().invoke(app, ['syno', 'nas', 'list', '--json'])
    item = json.loads(listed.stdout)['data']['items'][0]
    assert item['certificate_sha256'] == fingerprint(certificate) and 'trusted_cert' not in item


def test_another_fingerprint_is_refused_before_the_password_is_used(nas, monkeypatch):
    url, certificate = nas
    monkeypatch.setattr('connectonion.useful_tools.synology.Synology.connectivity',
                        lambda self: pytest.fail('signed in with an unconfirmed certificate'))
    result = login(url, '--trust-cert', 'AB' * 32, '--json')
    assert result.exit_code == 1
    assert fingerprint(certificate) in json.loads(result.stdout)['error']['message']
    assert ProfileStore().list()['items'] == []


@pytest.mark.parametrize('answer,saved', [(True, 1), (False, 0)])
def test_a_person_is_asked_once(nas, monkeypatch, answer, saved):
    url, certificate = nas
    asked = []
    monkeypatch.setattr(synology_commands, 'interactive', lambda options: True)
    monkeypatch.setattr(synology_commands.typer, 'confirm', lambda text, **kwargs: asked.append(text) or answer)
    login(url)
    assert len(asked) == 1 and fingerprint(certificate) in asked[0]
    assert len(ProfileStore().list()['items']) == saved


def test_a_changed_certificate_stops_the_connection(tmp_path, serve, nas):  # noqa: F811
    _, accepted = nas
    # Same name and same signer details, another key.
    certificate, key, _ = certificates(tmp_path / 'renewed', 'synology')
    with pytest.raises(SynologyError) as error:
        ask(f'https://127.0.0.1:{serve(certificate, key)}', accepted)
    assert (error.value.code, error.value.reason) == ('tls_error', 'certificate_changed')


def test_an_expired_certificate_is_refused_even_when_accepted(tmp_path, serve):  # noqa: F811
    certificate, key, _ = certificates(tmp_path / 'old', 'synology', days=-1)
    with pytest.raises(SynologyError) as error:
        ask(f'https://127.0.0.1:{serve(certificate, key)}', certificate.read_text())
    assert error.value.reason == 'certificate_expired'


def test_a_closed_port_is_still_reported_as_a_closed_port(serve, tmp_path):  # noqa: F811
    with socket.create_server(('127.0.0.1', 0)) as listener:
        port = listener.getsockname()[1]
    result = login(f'https://127.0.0.1:{port}', '--trust-cert', 'AB' * 32, '--json')
    assert json.loads(result.stdout)['error']['reason'] == 'refused'


@pytest.mark.parametrize('flags', [['--ca-cert', 'ca.pem'], ['--quickconnect', 'mynas']])
def test_the_option_belongs_to_one_url(flags):
    target = [] if '--quickconnect' in flags else ['--url', 'https://nas.example:5001']
    result = CliRunner().invoke(app, ['syno', 'login', *target, *flags, '--username', 'alice', '--password-stdin',
                                      '--trust-cert', 'AB' * 32, '--json'], input='secret\n')
    assert result.exit_code == 2 and json.loads(result.stdout)['error']['code'] == 'invalid_input'
