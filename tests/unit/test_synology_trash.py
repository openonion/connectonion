"""co syno trash moves things into the Recycle Bin and can never delete them for good."""
import json
from pathlib import PurePosixPath

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import synology_commands
from connectonion.cli.main import app
from connectonion.useful_tools.synology_files import FileMixin
from connectonion.useful_tools.synology_operations import OperationMixin
from connectonion.useful_tools.synology_state import SynologyState
from connectonion.useful_tools.synology_transfers import TransferMixin
from connectonion.useful_tools.synology_transport import SynologyError


class NAS(OperationMixin, TransferMixin, FileMixin):
    """The real planning code over a small tree of paths instead of DSM."""

    def __init__(self, tmp_path, tree):
        self.state = SynologyState('one', tmp_path)
        self.tree = dict(tree)
        self.methods = []

    def _remaining(self):
        return 10

    def _api(self, api, version=None):
        return api, version

    def _entry(self, path):
        if path not in self.tree:
            return {'path': path, 'code': 408}
        return {'path': path, 'isdir': self.tree[path] == 'dir',
                'additional': {'size': 1, 'real_path': '/volume1' + path}}

    def _request(self, api, method, version=None, **params):
        self.methods.append(method)
        if method == 'getinfo':
            return {'files': [self._entry(path) for path in params['path']]}
        if method == 'list':
            found = [self._entry(path) for path in sorted(self.tree)
                     if str(PurePosixPath(path).parent) == params['folder_path']]
            return {'files': found[params['offset']:params['offset'] + params['limit']], 'total': len(found)}
        if method == 'create':
            self.tree[f"{params['folder_path'][0]}/{params['name'][0]}"] = 'dir'
        elif method == 'start':
            source, folder = params['path'][0], params['dest_folder_path']
            assert params['remove_src'] is True and self.tree[folder] == 'dir'
            self._rename(source, f'{folder}/{PurePosixPath(source).name}')
            return {'taskid': 'task'}
        elif method == 'rename':
            source = PurePosixPath(params['path'][0])
            self._rename(str(source), str(source.with_name(params['name'][0])))
        elif method == 'status':
            return {'finished': True}
        elif method == 'delete':  # Only the empty staging folder may ever go this way.
            stage = params['path'][0]
            assert '/.co-operation-' in stage and params['recursive'] is False
            assert not [path for path in self.tree if path.startswith(stage + '/')]
            del self.tree[stage]
        return {}

    def _rename(self, source, target):
        for path in [p for p in self.tree if p == source or p.startswith(source + '/')]:
            self.tree[target + path[len(source):]] = self.tree.pop(path)


TREE = {'/home': 'dir', '/home/#recycle': 'dir', '/home/docs': 'dir', '/home/docs/a.txt': 'file',
        '/home/docs/sub': 'dir', '/home/docs/sub/b.txt': 'file'}


def test_a_file_goes_to_the_same_path_in_the_recycle_bin(tmp_path):
    nas = NAS(tmp_path, TREE)
    result = nas.trash('/home/docs/a.txt')
    assert result['status'] == 'complete' and result['recycle_path'] == '/home/#recycle/docs/a.txt'
    assert '/home/#recycle/docs/a.txt' in nas.tree and '/home/docs/a.txt' not in nas.tree
    assert 'delete' not in nas.methods


def test_a_folder_needs_recursive_and_goes_whole(tmp_path):
    nas = NAS(tmp_path, TREE)
    with pytest.raises(SynologyError) as error:
        nas.trash('/home/docs')
    assert error.value.code == 'recursive_required' and nas.tree == TREE
    result = nas.trash('/home/docs', recursive=True)
    assert result['files'] == 2 and '/home/docs' not in nas.tree
    assert nas.tree['/home/#recycle/docs/sub/b.txt'] == 'file'


def test_a_name_already_in_the_bin_is_kept(tmp_path):
    nas = NAS(tmp_path, {**TREE, '/home/#recycle/docs': 'dir', '/home/#recycle/docs/a.txt': 'older'})
    result = nas.trash('/home/docs/a.txt')
    assert result['status'] == 'complete' and result['recycle_path'] != '/home/#recycle/docs/a.txt'
    assert nas.tree['/home/#recycle/docs/a.txt'] == 'older' and nas.tree[result['recycle_path']] == 'file'
    assert not [path for path in nas.tree if '.co-operation-' in path]


@pytest.mark.parametrize('path,code', [
    ('/home', 'invalid_path'), ('/', 'invalid_path'), ('/home/#recycle', 'invalid_path'),
    ('/home/#recycle/docs', 'invalid_path'), ('/home/none.txt', 'not_found')])
def test_what_cannot_be_trashed(tmp_path, path, code):
    nas = NAS(tmp_path, TREE)
    with pytest.raises(SynologyError) as error:
        nas.trash(path, recursive=True)
    assert error.value.code == code and nas.tree == TREE


def test_without_a_recycle_bin_nothing_moves_and_the_setting_is_named(tmp_path):
    tree = {path: kind for path, kind in TREE.items() if '#recycle' not in path}
    nas = NAS(tmp_path, tree)
    with pytest.raises(SynologyError, match='Enable Recycle Bin') as error:
        nas.trash('/home/docs/a.txt')
    assert error.value.code == 'recycle_bin_unavailable' and nas.tree == tree


def test_a_large_folder_needs_its_exact_count(tmp_path):
    nas = NAS(tmp_path, {**TREE, **{f'/home/docs/{n}': 'file' for n in range(101)}})
    before = dict(nas.tree)
    for given in (None, 102):
        with pytest.raises(SynologyError, match='--expect-files 103'):
            nas.trash('/home/docs', recursive=True, expect_files=given)
    assert nas.tree == before
    assert nas.trash('/home/docs', recursive=True, expect_files=103)['status'] == 'complete'


def test_a_dry_run_shows_the_count_and_the_place_and_changes_nothing(tmp_path):
    nas = NAS(tmp_path, TREE)
    assert nas.trash('/home/docs', recursive=True, dry_run=True) == {
        'dry_run': True, 'source': '/home/docs', 'recycle_path': '/home/#recycle/docs', 'files': 2}
    assert nas.tree == TREE and set(nas.methods) <= {'getinfo', 'list'}


def test_the_command_needs_yes_without_a_terminal(tmp_path, monkeypatch):
    nas = NAS(tmp_path, TREE)
    monkeypatch.setattr(synology_commands, '_syno', lambda *a, **k: nas)
    refused = CliRunner().invoke(app, ['syno', 'trash', '/home/docs/a.txt', '--json'])
    assert json.loads(refused.stdout)['error']['code'] == 'confirmation_required' and nas.tree == TREE
    done = CliRunner().invoke(app, ['syno', 'trash', '/home/docs/a.txt', '--yes', '--json'])
    assert done.exit_code == 0 and json.loads(done.stdout)['data']['recycle_path'] == '/home/#recycle/docs/a.txt'
