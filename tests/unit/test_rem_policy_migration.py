import json

import yaml

from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.network.trust import nodes, record
from connectonion.rem import policy_migration


def test_preflight_round_trips_policy_and_names_unbound_authority(tmp_path):
    node = "people/mira"
    nodes.set_topic(tmp_path, node, "product", ["product"], "auto")
    nodes.set_never(tmp_path, node, "private note")
    nodes.compile(tmp_path)
    observed = record.append(tmp_path, flow="tell", what=[{"title": "shipping"}], to=[node],
                             decided_by="owner", outcome="allow")
    unrelated = record.append(tmp_path, flow="open", what=[{"title": "other", "tags": ["other"]}],
                              to=[node], decided_by="owner", outcome="allow")
    nodes.add_open(tmp_path, node, "shipping", ["shipping"], "personal", observed["id"])
    nodes.add_open(tmp_path, node, "finance", ["finance"], "personal", unrelated["id"])
    # Leave the old compiled limit in place but take away both durable sources.
    file = tmp_path / (node + nodes.SUFFIX)
    config, body = nodes.parse_policy(file.read_text(encoding="utf-8"))
    config["flow"].pop("never")
    file.write_text("---\n" + yaml.safe_dump(config) + "---\n" + body, encoding="utf-8")
    ledger = tmp_path / ".state" / "flows.jsonl"
    ledger.write_text("".join(json.dumps(row) + "\n" for row in record.rows(tmp_path) if row.get("flow") != "never"))
    cached = nodes.index(tmp_path)
    assert cached["nodes"][node]["never"] == ["private note"]
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "--json", "policy", "migrate", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"] == {"policy_files": 1, "flows": 3, "explicit_open": 1,
                                                 "observed_only": 1, "unbound_open": 1, "cache_only_never": 1}
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before


def test_preflight_rejects_duplicate_flow_ids(tmp_path):
    import pytest

    from connectonion.rem.files import RemError

    record.append(tmp_path, flow="tell")
    ledger = tmp_path / ".state" / "flows.jsonl"
    ledger.write_bytes(ledger.read_bytes() * 2)
    with pytest.raises(RemError, match="row 2 repeats an id"):
        policy_migration.dry_run(tmp_path)
