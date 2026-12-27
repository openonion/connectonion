"""A folder of thousands of files over real HTTPS, against a small DSM stand-in.

The upload that never worked had 2,805 files: one new connection and one question
per file, a single slow reply that ended everything, and 60 seconds for the lot.
"""
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from connectonion.useful_tools import synology_transport
from connectonion.useful_tools.synology_files import FileMixin
from connectonion.useful_tools.synology_transfers import TransferMixin
from connectonion.useful_tools.synology_transport import SynologyError, SynologyTransport
from tests.unit.synology_certificates import certificates


class NAS(TransferMixin, FileMixin, SynologyTransport):
    pass


class DSM(ThreadingHTTPServer):
    """Just enough File Station: list, getinfo, create folder, upload, download."""
    daemon_threads = False  # server_close() then waits for every reply

    def __init__(self, files):
        cert, key, _ = files
        super().__init__(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        self.tree = {'/home': None, '/home/docs': None}
        self.connections, self.calls = 0, []
        self.delays, self.over = {}, threading.Event()

    def handle_error(self, request, client_address):
        pass  # a client that gave up on a slow reply

    def entry(self, path):
        content = self.tree[path]
        return {'path': path, 'isdir': content is None, 'additional': {
            'size': None if content is None else len(content), 'real_path': '/volume1' + path,
            'mount_point_type': '', 'time': {'mtime': 1}}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    wbufsize = -1  # one packet per reply, not two that wait for each other
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.server.connections += 1

    def log_message(self, *args):
        pass

    def answer(self, body, kind='application/json'):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.answer({'success': True, 'data': {
            f'SYNO.FileStation.{name}': {'path': 'entry.cgi', 'minVersion': 1, 'maxVersion': 2}
            for name in ('List', 'Upload', 'Download', 'CreateFolder')}})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length'])) if 'Content-Length' in self.headers else b''
        tree = self.server.tree
        if self.headers['Content-Type'].startswith('multipart/'):
            message = message_from_bytes(b'Content-Type: ' + self.headers['Content-Type'].encode() + b'\r\n\r\n' + raw)
            parts = {part.get_param('name', header='content-disposition'): part for part in message.get_payload()}
            path = parts['path'].get_payload() + '/' + parts['file'].get_filename()
            self.called('upload')
            tree[path] = parts['file'].get_payload(decode=True)
            return self.answer({'success': True, 'data': {}})
        fields = {key: value[0] for key, value in parse_qs(raw.decode()).items()}
        self.called(fields['method'])
        if fields['method'] == 'getinfo':
            path = json.loads(fields['path'])[0]
            found = self.server.entry(path) if path in tree else {'path': path, 'code': 408}
            return self.answer({'success': True, 'data': {'files': [found]}})
        if fields['method'] == 'list':
            folder = json.loads(fields['folder_path'])
            names = sorted(path for path in tree if path.rsplit('/', 1)[0] == folder)
            start = int(fields['offset'])
            page = names[start:start + int(fields['limit'])]
            return self.answer({'success': True, 'data': {
                'files': [self.server.entry(path) for path in page], 'total': len(names)}})
        if fields['method'] == 'create':
            tree[json.loads(fields['folder_path'])[0] + '/' + json.loads(fields['name'])[0]] = None
            return self.answer({'success': True, 'data': {}})
        self.answer(tree[json.loads(fields['path'])[0]], 'application/octet-stream')

    def called(self, method):
        self.server.calls.append(method)
        delays = self.server.delays.get(method)
        if delays:
            self.server.over.wait(delays.pop(0))


@pytest.fixture
def dsm(tmp_path, monkeypatch):
    for name in ('HTTPS_PROXY', 'https_proxy', 'ALL_PROXY', 'all_proxy'):
        monkeypatch.delenv(name, raising=False)
    made = certificates(tmp_path / 'tls', 'localhost')
    server = DSM(made)
    loop = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
    loop.start()
    server.ca, server.url = str(made[2]), f'https://localhost:{server.server_address[1]}'
    yield server
    server.over.set()
    server.shutdown()
    server.server_close()
    loop.join()


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / 'photos'
    for album in range(6):
        (root / f'album{album}').mkdir(parents=True)
        for number in range(50):
            (root / f'album{album}' / f'{number}.txt').write_bytes(b'%d-%d' % (album, number))
    return root


def nas_for(dsm, **kwargs):
    return NAS(dsm.url, 'one', sid='opaque', ca_cert=dsm.ca, **kwargs)


def test_a_folder_is_planned_over_one_connection_without_asking_about_every_file(dsm, folder):
    result = nas_for(dsm).upload(str(folder), '/home/docs', recursive=True, dry_run=True)
    assert len(result['plan']) == 307 and {step['action'] for step in result['plan']} == {'create'}
    assert dsm.connections == 1
    # Nothing of it is on the NAS yet, so the two folders and the target are all there is to ask.
    assert len(dsm.calls) <= 4


def test_a_rerun_lists_each_remote_folder_once_and_skips_what_is_there(dsm, folder):
    assert nas_for(dsm).upload(str(folder), '/home/docs', recursive=True)['status'] == 'complete'
    assert dsm.tree['/home/docs/photos/album3/7.txt'] == b'3-7'
    del dsm.tree['/home/docs/photos/album3/7.txt']
    dsm.calls.clear(); dsm.connections = 0
    result = nas_for(dsm).upload(str(folder), '/home/docs', recursive=True, skip_existing=True)
    assert [item['path'] for item in result['completed']] == ['/home/docs/photos/album3/7.txt']
    assert dsm.calls.count('list') == 7 and dsm.calls.count('upload') == 1
    assert dsm.connections == 1


def test_an_existing_file_is_still_a_conflict_before_anything_is_sent(dsm, folder):
    dsm.tree.update({'/home/docs/photos': None, '/home/docs/photos/album2': None,
                     '/home/docs/photos/album2/9.txt': b'keep'})
    with pytest.raises(SynologyError) as error:
        nas_for(dsm).upload(str(folder), '/home/docs', recursive=True)
    assert error.value.code == 'conflict' and 'upload' not in dsm.calls
    assert dsm.tree['/home/docs/photos/album2/9.txt'] == b'keep'


def test_one_slow_answer_to_a_question_does_not_sink_the_folder(dsm, folder, monkeypatch):
    monkeypatch.setattr(synology_transport, 'FIRST_READ_SECONDS', .3)
    dsm.delays['getinfo'] = [0, 0, 1]
    result = nas_for(dsm).upload(str(folder), '/home/docs', recursive=True)
    assert result['status'] == 'complete' and len(result['completed']) == 307


def test_a_slow_upload_is_never_sent_twice(dsm, tmp_path):
    source = tmp_path / 'a.txt'; source.write_bytes(b'new')
    dsm.delays['upload'] = [3]
    result = nas_for(dsm, timeout=1).upload(str(source), '/home/docs')
    assert dsm.calls.count('upload') == 1
    assert result['failed'][0]['code'] == 'submission_unknown' and result['failed'][0]['reason'] == 'timeout'


@pytest.mark.parametrize('given', [False, True])
def test_a_transfer_that_keeps_moving_outlives_the_wait_unless_a_limit_was_given(dsm, folder, monkeypatch, given):
    """Ten uploads of 0.2 seconds against a wait of one second."""
    monkeypatch.setattr(synology_transport, 'DEFAULT_TIMEOUT', 1)
    small = folder / 'album0'
    for path in list(small.iterdir())[10:]:
        path.unlink()
    dsm.delays['upload'] = [.2] * 10
    nas = nas_for(dsm, timeout=1) if given else nas_for(dsm)
    result = nas.upload(str(small), '/home/docs', recursive=True)
    if given:
        assert result['status'] == 'partial' and result['not_started']
    else:
        assert result['status'] == 'complete' and len(result['completed']) == 11


def test_a_transfer_that_stops_moving_stops_and_says_so(dsm, tmp_path, monkeypatch):
    monkeypatch.setattr(synology_transport, 'DEFAULT_TIMEOUT', .5)
    dsm.tree['/home/docs/a.txt'] = b'abc'
    dsm.delays['download'] = [3]
    started = time.monotonic()
    result = nas_for(dsm).download('/home/docs/a.txt', str(tmp_path))
    assert time.monotonic() - started < 2.5
    assert result['status'] == 'partial' and result['failed'][0]['code'] in {'timeout', 'network_error'}
    assert not (tmp_path / 'a.txt').exists() and not list(tmp_path.glob('.co-download-*'))


def test_ordinary_commands_keep_one_limit_for_everything(dsm, monkeypatch):
    monkeypatch.setattr(synology_transport, 'DEFAULT_TIMEOUT', .5)
    dsm.delays['getinfo'] = [2]
    with pytest.raises(SynologyError):
        nas_for(dsm).info('/home/docs')


def test_the_connection_is_closed_when_the_command_ends(dsm):
    nas = nas_for(dsm)
    nas.info('/home/docs')
    assert nas._shared is None
