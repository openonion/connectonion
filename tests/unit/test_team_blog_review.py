"""Exercise the actual workflow shell using synthetic GitHub responses."""
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/blog-gate.yml").read_text()
STEPS = yaml.safe_load(WORKFLOW)["jobs"]["blog-gate"]["steps"]


def test_review_stays_with_the_team():
    assert [step.get("name") for step in STEPS] == [
        "Require a docs/blog/ file in the diff (or the no-blog label)", "Checkout", "Audit each changed post for AI language"]
    assert "OPENONION_API_KEY" not in WORKFLOW
    for path in (".github/pull_request_template.md", "connectonion/useful_skills/review-pr/SKILL.md"):
        content = (ROOT / path).read_text()
        assert "review-pr" in content and "revise" in content


@pytest.mark.skipif(not shutil.which("bash"), reason="GitHub workflow runs on Ubuntu")
@pytest.mark.parametrize("labels,files,success", [
    ("", "docs/blog/article.md", True),
    ("", "docs/blog/drafts/future.md", False),
    ("", "docs/blog/photo.png", False),
    ("", "README.md", False),
    ("no-blog", "", True),
    ("no-blog-extra", "", False),
])
def test_presence_check(labels, files, success):
    mock = """
    gh() {
        case "$2" in
            */files) echo "$FILES" ;;
            *) echo "$LABELS" ;;
        esac
    }
    """
    result = subprocess.run(["bash", "-e", "-c", mock + STEPS[0]["run"]],
                            env={"LABELS": labels, "FILES": files}, capture_output=True)
    assert (result.returncode == 0) == success, result.stderr


@pytest.mark.skipif(not shutil.which("bash"), reason="GitHub workflow runs on Ubuntu")
@pytest.mark.parametrize("files,success", [
    ("", True),
    ("README.md", True),
    ("docs/blog/clean.md", True),
    ("docs/blog/clean.md\ndocs/blog/dashed.md", False),
])
def test_the_audit_step_runs_the_script_on_the_changed_posts(tmp_path, files, success):
    (tmp_path / "docs/blog").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/blog_audit.py", tmp_path / "scripts")
    (tmp_path / "docs/blog/clean.md").write_text("# A post\n\nThe command now says which file it read.\n")
    (tmp_path / "docs/blog/dashed.md").write_text("# A post\n\nIt worked — mostly.\n")
    mock = 'gh() { echo "$FILES"; }\n'
    result = subprocess.run(["bash", "-e", "-c", mock + STEPS[2]["run"]], cwd=tmp_path,
                            env={"FILES": files, "PATH": "/usr/bin:/bin:/usr/local/bin"}, capture_output=True, text=True)
    assert (result.returncode == 0) == success, result.stdout + result.stderr
