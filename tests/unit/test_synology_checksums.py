"""Checksums come from the NAS, and only identical bytes count as verified."""
import hashlib
import json
from urllib.parse import parse_qsl

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import synology_commands as commands
from connectonion.cli.main import app
from connectonion.useful_tools.synology_files import FileMixin
from connectonion.useful_tools.synology_transfers import TransferMixin
from connectonion.useful_tools.synology_transport import SynologyError, SynologyTransport


class NAS(TransferMixin, FileMixin, SynologyTransport):
    """The real client in front of an in-memory File Station."""

    def __init__(self, files, **options):
        super().__init__('https://nas.test','one',sid='opaque',**options)
        self.files, self.calls, self.pending, self.corrupt = dict(files), [], 1, False
        self._paths = {f'SYNO.FileStation.{api}':{'path':'entry.cgi','minVersion':2,'maxVersion':2}
                       for api in ('List','MD5','Upload')}
        self._transport = httpx.MockTransport(self.answer)

    def folders(self):
        return {'/home'} | {path.rsplit('/',depth)[0] for path in self.files for depth in range(1,path.count('/'))}

    def entry(self, path):
        return {'path':path,'isdir':path in self.folders(),
                'additional':{'size':len(self.files.get(path,b'')),'real_path':'/volume1'+path}}

    def answer(self, request):
        if b'name="file"' in request.content:
            head, body = request.content.split(b'name="file"',1)
            folder = head.split(b'name="path"\r\n\r\n')[1].split(b'\r\n')[0].decode()
            name = body.split(b'filename="')[1].split(b'"')[0].decode()
            sent = body.split(b'\r\n\r\n',1)[1].rsplit(b'\r\n--',1)[0]
            self.files[f'{folder}/{name}'] = sent[:-1]+b'?' if self.corrupt else sent
            return httpx.Response(200,json={'success':True})
        form = dict(parse_qsl(request.content.decode()))
        method = form['method']
        self.calls.append((form['api'].rsplit('.')[-1],method))
        known = set(self.files) | self.folders()
        if method == 'getinfo':
            path = json.loads(form['path'])[0]
            return self.ok(files=[self.entry(path) if path in known else {'path':path,'code':408}])
        if method == 'list':
            parent = json.loads(form['folder_path'])
            found = [self.entry(path) for path in sorted(known) if path.rsplit('/',1)[0] == parent]
            return self.ok(files=found,total=len(found))
        if method == 'start':
            return self.ok(taskid=json.loads(form['file_path']))
        if method == 'status':
            if self.pending:
                self.pending -= 1
                return self.ok(finished=False)
            data = self.files[json.loads(form['taskid'])]
            return self.ok(finished=True,md5=hashlib.md5(data).hexdigest())
        return self.ok()

    @staticmethod
    def ok(**data):
        return httpx.Response(200,json={'success':True,'data':data})


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr('connectonion.useful_tools.synology_transfers.time.sleep',lambda seconds:None)


@pytest.fixture
def data(tmp_path):
    folder = tmp_path/'data'
    (folder/'deep').mkdir(parents=True)
    (folder/'a.db').write_bytes(b'alpha')
    (folder/'deep'/'b.db').write_bytes(b'bravo')
    return folder


def test_md5_waits_for_the_nas_to_finish():
    nas = NAS({'/home/x.db':b'alpha'})
    assert nas.md5('/home/x.db') == hashlib.md5(b'alpha').hexdigest()
    assert nas.calls == [('MD5','start'),('MD5','status'),('MD5','status')]


def test_a_checksum_that_runs_out_of_time_tells_the_nas_to_stop():
    nas = NAS({'/home/x.db':b'alpha'},timeout=1.5)
    nas.pending = 100
    with pytest.raises(SynologyError) as error:
        nas.md5('/home/x.db')
    assert error.value.code == 'timeout'
    assert nas.calls[-1] == ('MD5','stop')


def test_verify_matches_a_folder(data):
    nas = NAS({'/home/data/a.db':b'alpha','/home/data/deep/b.db':b'bravo'})
    result = nas.verify(str(data),'/home/data',recursive=True)
    assert result['verified'] and result['status'] == 'complete' and result['match'] == 2


def test_verify_names_truncated_corrupted_and_missing_files(data):
    (data/'gone.db').write_bytes(b'gamma')
    nas = NAS({'/home/data/a.db':b'alp','/home/data/deep/b.db':b'brav?'})
    result = nas.verify(str(data),'/home/data',recursive=True)
    assert {item['path']:item['status'] for item in result['items']} == {
        '/home/data/a.db':'differs','/home/data/deep/b.db':'differs','/home/data/gone.db':'missing'}
    assert result['status'] == 'partial' and not result['verified']
    # The truncated file is settled by its size; only one file had to be read.
    assert nas.calls.count(('MD5','start')) == 1


def test_verify_reports_a_folder_that_never_arrived(data):
    nas = NAS({})
    result = nas.verify(str(data),'/home/data',recursive=True)
    assert result['missing'] == 2 and not result['verified']


def test_verify_needs_recursive_for_a_folder(data):
    with pytest.raises(SynologyError) as error:
        NAS({}).verify(str(data),'/home/data')
    assert error.value.code == 'recursive_required'


def test_upload_verify_counts_a_bad_copy_as_failed(data):
    nas = NAS({})
    nas.corrupt = True
    result = nas.upload(str(data/'a.db'),'/home',verify=True)
    assert result['completed'] == [] and result['status'] == 'partial'
    assert result['failed'][0]['code'] == 'checksum_mismatch'


def test_upload_verify_accepts_a_good_copy(data):
    nas = NAS({})
    result = nas.upload(str(data/'a.db'),'/home',verify=True)
    assert result['status'] == 'complete' and 'MD5' in result['completed'][0]['evidence']
    assert ('MD5','start') in nas.calls


def test_plain_upload_never_asks_for_a_checksum(data):
    nas = NAS({})
    assert nas.upload(str(data/'a.db'),'/home')['status'] == 'complete'
    assert ('MD5','start') not in nas.calls


def test_commands_report_the_md5_and_fail_on_a_difference(data,monkeypatch):
    nas = NAS({'/home/data/a.db':b'alpha','/home/data/deep/b.db':b'brav'})
    monkeypatch.setattr(commands,'_syno',lambda *args,**options:nas)
    runner = CliRunner()
    info = runner.invoke(app,['syno','info','/home/data/a.db','--md5','--json'])
    assert info.exit_code == 0,info.output
    assert json.loads(info.stdout)['data']['md5'] == hashlib.md5(b'alpha').hexdigest()
    folder = runner.invoke(app,['syno','info','/home/data','--md5','--json'])
    assert folder.exit_code == 2 and json.loads(folder.stdout)['error']['code'] == 'invalid_input'
    verify = runner.invoke(app,['syno','verify',str(data),'/home/data','--recursive','--json'])
    assert verify.exit_code == 1
    assert json.loads(verify.stdout)['data']['differs'] == 1
