"""An interrupted night said no translations were waiting (#3980)."""

from connectonion.rem import catchup, native_round
from connectonion.rem.files import state_path, write_json


def test_interrupted_round_counts_live_backlog(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    write_json(state_path(tmp_path, 'round.json'), {'catchup_night': 2, 'pending': 'unfinished'})
    monkeypatch.setattr(native_round, 'translations_waiting', lambda root: 314)
    assert catchup._counts(tmp_path, 2)['translations_waiting'] == 314
