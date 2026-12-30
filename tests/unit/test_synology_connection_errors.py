"""Why a NAS connection failed, and which certificate --ca-cert accepts."""
import errno
import json
import socket
import ssl
import threading
from unittest.mock import Mock

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import synology_commands
from connectonion.cli.main import app
from connectonion.useful_tools import synology_connection
from connectonion.useful_tools.synology_discovery import pick_reachable
from connectonion.useful_tools.synology_transport import SynologyError, SynologyTransport
from tests.unit.synology_certificates import certificates


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    for name in ('HTTPS_PROXY', 'https_proxy', 'ALL_PROXY', 'all_proxy'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def serve():
    """An HTTPS port that presents one certificate and answers DSM's first question."""
    listeners, threads = [], []

    def start(certificate, key):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate, key)
        listener = socket.create_server(('127.0.0.1', 0))
        listener.settimeout(.05)
        listeners.append(listener)

        def run():
            while True:
                try:
                    raw, _ = listener.accept()
                except TimeoutError:
                    continue
                except OSError:
                    return
                raw.settimeout(5)
                try:
                    with context.wrap_socket(raw, server_side=True) as peer:
                        peer.recv(65536)
                        body = b'{"success":true,"data":{}}'
                        peer.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s' % (len(body), body))
                except OSError:
                    raw.close()
        threads.append(threading.Thread(target=run, daemon=True))
        threads[-1].start()
        return listener.getsockname()[1]
    yield start
    for listener in listeners:
        listener.close()
    for thread in threads:
        thread.join()


def ask(url, ca=None, **kwargs):
    nas = SynologyTransport(url, 'one', sid='opaque', ca_cert=str(ca) if ca else None, **kwargs)
    try:
        return nas._json_request('GET', '/webapi/query.cgi')
    finally:
        nas._close_client()


@pytest.mark.parametrize('trusted', ['nas.pem', 'ca.pem'])
def test_the_named_certificate_is_accepted_whether_it_is_the_ca_or_the_nas_itself(tmp_path, serve, trusted, monkeypatch):
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    certificate, key, _ = certificates(tmp_path, 'localhost')
    port = serve(certificate, key)
    assert ask(f'https://localhost:{port}', tmp_path / trusted)['success'] is True
    assert pick_reachable([f'https://localhost:{port}'], ca_cert=str(tmp_path / trusted))


@pytest.mark.parametrize('trusted', ['nas.pem', 'ca.pem'])
def test_a_wrong_host_name_is_refused_even_for_the_named_certificate(tmp_path, serve, trusted):
    certificate, key, _ = certificates(tmp_path, 'nas.example')
    port = serve(certificate, key)
    with pytest.raises(SynologyError) as error:
        ask(f'https://localhost:{port}', tmp_path / trusted)
    assert (error.value.code, error.value.reason) == ('tls_error', 'hostname_mismatch')
    assert f'localhost:{port}' in str(error.value)


def test_another_certificate_and_an_expired_one_are_refused_and_told_apart(tmp_path, serve):
    certificate, key, _ = certificates(tmp_path / 'a', 'localhost')
    other = certificates(tmp_path / 'b', 'localhost')
    port = serve(certificate, key)
    with pytest.raises(SynologyError) as error:
        ask(f'https://localhost:{port}', other[0])
    assert (error.value.code, error.value.reason) == ('tls_error', 'certificate_untrusted')
    old = certificates(tmp_path / 'old', 'localhost', days=-1)
    with pytest.raises(SynologyError) as error:
        ask(f'https://localhost:{serve(old[0], old[1])}', old[2])
    assert (error.value.code, error.value.reason) == ('tls_error', 'certificate_expired')


def test_a_closed_port_is_reported_as_refused_with_its_address():
    with socket.create_server(('127.0.0.1', 0)) as listener:
        port = listener.getsockname()[1]
    with pytest.raises(SynologyError) as error:
        ask(f'https://127.0.0.1:{port}')
    assert (error.value.code, error.value.reason) == ('network_error', 'refused')
    assert f'127.0.0.1:{port} refused' in str(error.value)


def fail_with(cause, kind=httpx.ConnectError):
    error = kind('private transport detail')
    error.__cause__ = cause
    return error


@pytest.mark.parametrize('error,reason', [
    (fail_with(socket.gaierror(8, 'x')), 'dns_failed'),
    (fail_with(OSError(errno.EHOSTUNREACH, 'x')), 'no_route'),
    (httpx.ReadTimeout('x'), 'timeout'),
    (httpx.RemoteProtocolError('x'), 'reset'),
    (httpx.ReadError('x'), 'reset')])
def test_each_kind_of_failure_has_its_own_reason(error, reason, monkeypatch):
    monkeypatch.setattr(synology_connection.sys, 'platform', 'linux')
    code, found, message = synology_connection.failure(error, 'https://nas.test:5001')
    assert (code, found) == ('network_error', reason)
    assert 'nas.test:5001' in message and 'private transport detail' not in message


def test_a_mac_without_local_network_permission_is_told_where_to_allow_it(monkeypatch):
    monkeypatch.setattr(synology_connection.sys, 'platform', 'darwin')
    monkeypatch.setattr(synology_connection.sys, 'executable', '/opt/co/bin/python')
    blocked = fail_with(OSError(errno.EHOSTUNREACH, 'x'))
    code, reason, message = synology_connection.failure(blocked, 'https://192.0.2.10:5001')
    assert (code, reason) == ('local_network_blocked', 'no_route')
    for part in ('192.0.2.10:5001', 'Privacy & Security', 'Local Network', '/opt/co/bin/python'):
        assert part in message
    # The same error for an address outside the home network is not that permission.
    assert synology_connection.failure(blocked, 'https://8.8.8.8:5001')[0] == 'network_error'


def test_a_question_is_asked_again_after_a_reset_and_a_change_is_not(monkeypatch):
    monkeypatch.setattr('connectonion.useful_tools.synology_transport.time.sleep', lambda seconds: None)
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadError('x')
        return httpx.Response(200, json={'success': True, 'data': {}})
    nas = SynologyTransport('https://nas.test', 'one', sid='opaque')
    nas._paths = {f'SYNO.FileStation.{name}': {'path': 'entry.cgi', 'minVersion': 1, 'maxVersion': 2}
                  for name in ('List', 'CreateFolder')}
    nas._transport = httpx.MockTransport(handle)
    assert nas._request('SYNO.FileStation.List', 'getinfo') == {} and len(calls) == 2
    calls.clear()
    with pytest.raises(SynologyError) as error:
        nas._request('SYNO.FileStation.CreateFolder', 'create')
    assert len(calls) == 1 and error.value.code == 'submission_unknown'


def test_a_login_whose_answer_was_lost_is_not_repeated():
    calls = []

    def handle(request):
        calls.append(request)
        raise httpx.ReadTimeout('x')
    nas = SynologyTransport('https://nas.test', 'one', 'password')
    nas._paths = {'SYNO.API.Auth': {'path': 'entry.cgi', 'minVersion': 1, 'maxVersion': 6}}
    nas._transport = httpx.MockTransport(handle)
    with pytest.raises(SynologyError):
        nas._login()
    assert len(calls) == 1


def test_a_failed_search_for_the_nas_lists_what_was_tried():
    with socket.create_server(('127.0.0.1', 0)) as listener:
        port = listener.getsockname()[1]
    with pytest.raises(SynologyError, match=f'127.0.0.1:{port} .refused.'):
        pick_reachable([f'https://127.0.0.1:{port}'])


def test_json_output_carries_the_reason(monkeypatch):
    nas = Mock()
    nas.list_page.side_effect = SynologyError('192.0.2.10:5001 refused the connection.', 'network_error', 'refused')
    monkeypatch.setattr(synology_commands, '_syno', lambda *a, **k: nas)
    result = CliRunner().invoke(app, ['syno', 'ls', '/home', '--json'])
    assert json.loads(result.stdout)['error'] == {
        'code': 'network_error', 'message': '192.0.2.10:5001 refused the connection.', 'reason': 'refused'}


@pytest.mark.parametrize('flags,given', [([], None), (['--timeout', '60'], 60.0), (['--timeout=5'], 5.0)])
def test_only_a_typed_timeout_is_a_limit_for_the_whole_transfer(monkeypatch, flags, given):
    made = Mock()
    monkeypatch.setattr('connectonion.useful_tools.synology.Synology', made)
    CliRunner().invoke(app, ['syno', 'ls', '/home', '--json', *flags])
    assert made.call_args.kwargs['timeout'] == given

@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]", "localhost.", "127.0.0.2"])
def test_only_loopback_endpoints_bypass_proxy(host):
    from connectonion.useful_tools.synology_connection import is_loopback

    assert is_loopback(f"https://{host}:5001")
    assert not is_loopback("https://localhost.example.com")
    assert not is_loopback("https://192.168.1.5")


def test_loopback_loads_the_same_environment_ca_as_external_connections(tmp_path, monkeypatch):
    _, _, ca = certificates(tmp_path, 'localhost')
    monkeypatch.setenv('SSL_CERT_FILE', str(ca))
    # The fixture CA lacks the extensions required for a strict TLS handshake.
    # Compare the loaded roots and policy without relaxing verification.
    local = synology_connection.tls_context(None, loopback=True)
    normal = httpx.create_ssl_context(trust_env=True)
    assert local.get_ca_certs(binary_form=True) == [ssl.PEM_cert_to_DER_cert(ca.read_text())]
    assert local.verify_flags == normal.verify_flags
    assert local.check_hostname and local.verify_mode == ssl.CERT_REQUIRED
