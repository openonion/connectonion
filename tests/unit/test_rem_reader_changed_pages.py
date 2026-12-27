"""The reader counts a page as updated only when a run recorded that it changed it (#2629)."""

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "connectonion/rem/reader_ui/scripts"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _function(script, name):
    return re.search(r"^function " + name + r"\(.*?^\}|^function " + name + r"\(.*\}$",
                     (SCRIPTS / script).read_text(encoding="utf-8"), re.S | re.M).group(0)


def _run(body):
    done = subprocess.run(["node", "-e", body], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_newer_date_on_a_page_does_not_make_it_updated_last_night():
    settings = (SCRIPTS / "rail_and_settings.js").read_text(encoding="utf-8")
    override = re.search(r"^  lastPass = function\(\) \{.*?^  \};", settings, re.S | re.M).group(0)
    result = _run(r"""
      const HOUR = 3600e3, FAILED = /^failed/, STAMP = /^Investigation:[^\n]*$/m, byActivity = () => 0;
      const page = (path, day) => ({path, text: `# ${path}\n\nInvestigation: investigated ${day}\n`});
      const REM = {as_of: "2026-12-22T09:00:00Z",
        records: [page("people/run.md", "2026-12-22"), page("people/dated.md", "2026-12-22"), page("people/future.md", "2027-01-05")]};
      const byPath = path => REM.records.find(r => r.path === path), listedRecords = () => REM.records;
      const runTime = run => Date.parse(run.started_at), sourceName = name => name, sameClaim = () => false;
      const passRuns = () => [{started_at: "2026-12-22T03:00:00Z", outcome: "completed", items: 2, changed: ["people/run.md"]}];
      const localNightDay = ms => new Date(ms).toISOString().slice(0, 10), publicClosedRecord = () => false;
      let lastPass;
    """ + override + """
      const pass = lastPass(), paths = rows => rows.map(r => r.path);
      console.log(JSON.stringify({changed: paths(pass.changed), dated: paths(pass.stampChanged)}));
    """)
    assert result == {"changed": ["people/run.md"], "dated": ["people/dated.md"]}


def test_a_missing_contact_date_reads_unknown():
    result = _run("const el = (tag, attrs) => attrs.text, t = word => ({Unknown: '未知'})[word] || word, shortDate = day => day;"
                  + _function("page_facts_and_threads.js", "dateCell")
                  + "console.log(JSON.stringify([dateCell(''), dateCell('2026-09-20')]));")
    assert result == ["未知", "2026-09-20"]
