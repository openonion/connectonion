"""scripts/blog_audit.py: the English half of the ai-language-fix scan, run by the blog gate."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("blog_audit", ROOT / "scripts/blog_audit.py")
blog_audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blog_audit)


def failing(tmp_path, text):
    post = tmp_path / "post.md"
    post.write_text(text, encoding="utf-8")
    return [number for number, level, _, hits in blog_audit.audit(post) if hits and level == blog_audit.FAIL]


@pytest.mark.parametrize("text,number", [
    ("It worked — mostly.", "#1"),
    ("Which version was installed? Turns out it was the old one.", "#2"),
    ("That is not an interruption of the work. It is the work.", "#3"),
    ("Sound familiar? It did to us.", "#11"),
    ("We delve into the logs.", "#13"),
    ("No retry, no second endpoint, no request leaving the machine.", "#16"),
    ("## Final thoughts", "#40"),
    ("What most people don't realize is that the port was open.", "#43"),
    ("The timeout was the tip of the iceberg.", "#69d"),
])
def test_each_zero_tolerance_pattern_fails(tmp_path, text, number):
    assert number in failing(tmp_path, f"# Post\n\n{text}\n")


def test_a_phrase_broken_across_two_lines_is_still_caught(tmp_path):
    assert failing(tmp_path, "# Post\n\nNo retry, no second\nendpoint, and no request leaving the machine.\n") == ["#16"]


def test_code_and_quotes_are_not_the_authors_prose(tmp_path):
    text = ("# Post\n\nThe flag is `--a -- b` here, and \"tip of the iceberg\" is on the list.\n\n> It worked — said the user.\n\n"
            "```\necho done — really\n```\n\n    indented — code\n")
    assert failing(tmp_path, text) == []


def test_plain_writing_passes_and_says_so(tmp_path, capsys):
    post = tmp_path / "post.md"
    post.write_text("# A task is a tab group\n\nThree agents share one browser. The window shows eleven tabs, and"
                    "\nnobody can tell which belong to the price comparison.\n", encoding="utf-8")
    assert blog_audit.main([str(post)]) == 0
    assert "no AI language found" in capsys.readouterr().out


def test_a_failing_post_names_the_line_and_the_rule(tmp_path, capsys):
    post = tmp_path / "post.md"
    post.write_text("# Post\n\nFirst paragraph.\n\nIt worked — mostly.\n", encoding="utf-8")
    assert blog_audit.main([str(post)]) == 1
    said = capsys.readouterr().out
    assert "❌ #1 em dash: 1" in said and "line 5:" in said


def test_a_warning_alone_does_not_fail(tmp_path):
    assert failing(tmp_path, "# Post\n\nArguably the cache was the slow part.\n") == []
