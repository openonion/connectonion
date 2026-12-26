"""`co article` (#4269): invented articles, real files."""

import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import article
from connectonion.cli.main import app

runner = CliRunner()
JPG, PNG = b"\xff\xd8\xff" + b"0" * 20, b"\x89PNG\r\n\x1a\n" + b"0" * 20
SUMMARY = "字" * 60


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "a.png").write_bytes(PNG)
    (tmp_path / "图 2.jpg").write_bytes(JPG)
    return tmp_path


def co(*args):
    result = runner.invoke(app, ["article", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.stdout.startswith("{") else str(result.exception)


def write(folder, text):
    (folder / "post.md").write_text(text, encoding="utf-8")
    return folder / "post.md"


def text_for(folder, text):
    """The Markdown that CSDN gets, which has no limits that a short test text breaks."""
    code, _ = co("prepare", write(folder, text), "--for", "csdn", "--title", "T")
    assert code == 0
    return (folder / "post-ready/csdn/article.md").read_text(encoding="utf-8")


def test_each_site_gets_a_folder_with_what_it_asks_for(folder):
    post = write(folder, "# 标题\n\n正文 **粗**\n\n![图](a.png)\n")
    code, made = co("prepare", post, "--for", "juejin,csdn,zhihu", "--summary", SUMMARY, "--tags", "Python, AI", "--cover",
                    folder / "图 2.jpg")
    ready = folder / "post-ready"
    assert code == 0 and set(made) == {"juejin", "csdn", "zhihu", "note"}
    assert (ready / "juejin/title.txt").read_text(encoding="utf-8") == "标题"
    assert (ready / "juejin/tags.txt").read_text(encoding="utf-8") == "Python\nAI"
    assert (ready / "juejin/picture-1.png").read_bytes() == PNG and (ready / "csdn/cover.jpg").read_bytes() == JPG
    assert "<strong>粗</strong>" in (ready / "zhihu/article.html").read_text(encoding="utf-8")
    assert not (ready / "zhihu/summary.txt").exists() and (ready / "zhihu/tags.txt").exists()
    assert "https://juejin.cn/editor/drafts/new" in made["juejin"]["steps"][0]


def test_the_title_is_not_repeated_in_the_text(folder):
    co("prepare", write(folder, "# T #\n\nx\n"), "--for", "csdn")
    assert (folder / "post-ready/csdn/article.md").read_text(encoding="utf-8") == "x\n"


def test_a_picture_becomes_a_numbered_line_and_keeps_its_number(folder):
    assert text_for(folder, "![甲](a.png) ![](<图 2.jpg>) ![](a.png)") == "【图 1：甲】 【图 2】 【图 1】\n"


def test_code_is_never_touched(folder):
    code = "```md\n![x](a.png)\n```bash\n[y](b.md)\n```\n\n`[z](c.md)`\n\n- a\n\n  ~~~\n  [w](d.md)\n  ~~~\n"
    assert text_for(folder, code) == code


def test_a_link_to_a_file_here_loses_its_address_and_is_named(folder):
    post = write(folder, "# T\n\n[a](./a.md) [b](#b) [c](https://example.com/c) [d](mailto:x@example.com)")
    _, report = co("check", post, "--for", "csdn")
    assert report["csdn"]["changed"] == ["link removed, its text stays: ./a.md", "link removed, its text stays: #b"]
    assert text_for(folder, post.read_text()).endswith("a b [c](https://example.com/c) [d](mailto:x@example.com)\n")


def test_the_original_and_the_ai_line_close_the_text(folder):
    _, made = co("prepare", write(folder, "# T\n\nx"), "--for", "csdn,zhihu", "--original", "https://example.com/p", "--ai")
    text = (folder / "post-ready/csdn/article.md").read_text(encoding="utf-8")
    assert text.endswith("原文链接：https://example.com/p\n\n" + article.AI_LINE + "\n")
    assert any("创作声明" in step for step in made["zhihu"]["steps"]) and "note" not in made


def test_front_matter_can_hold_a_part_for_one_site(folder):
    post = write(folder, f"---\ntitle: 长\nsummary: {SUMMARY}\ntags: [a, b]\njuejin: {{title: 短, tags: a}}\n---\nx")
    _, report = co("check", post, "--for", "juejin,csdn")
    assert (report["juejin"]["title"], report["juejin"]["tags"]) == ("短", ["a"])
    assert (report["csdn"]["title"], report["csdn"]["tags"]) == ("长", ["a", "b"])


@pytest.mark.parametrize("options, said", [
    (("--summary", "短"), "summary: Juejin (掘金) takes 50 to 100 characters, and this has 1"),
    (("--summary", "字" * 101), "and this has 101"),
    (("--summary", SUMMARY, "--tags", "a,b,c"), "tags: Juejin (掘金) takes 1 to 2 tags, and this has 3"),
    (("--summary", SUMMARY), "and this has 0"),
])
def test_a_broken_limit_is_named_and_nothing_is_written(folder, options, said):
    post = write(folder, "# T\n\nx")
    code, report = co("check", post, "--for", "juejin", *options)
    assert code == 1 and said in " ".join(report["juejin"]["problems"])
    code, error = co("prepare", post, "--for", "juejin,csdn", *options)
    assert code == 1 and said in error and not (folder / "post-ready").exists()


@pytest.mark.parametrize("text, said", [
    ("# T\n\n![](gone.png)", "gone.png is missing"),
    ("# T\n\n![](post.md)", "is no jpg, png, gif or webp picture"),
    ('# T\n\n<img src="a.png">', "a.png points to this computer"),
    ("# T\n\n[x][1]\n\n[1]: other.md", "other.md points to this computer"),
    ("x", "there is no title"),
    ("# T\n", "no text under the title"),
    ("---\ncover: gone.png\n---\n# T\n\nx", "cover gone.png is missing"),
    ("---\noriginal: example.com\n---\n# T\n\nx", "original must be a web address"),
])
def test_what_would_break_on_the_site_is_a_problem(folder, text, said):
    code, report = co("check", write(folder, text), "--for", "zhihu")
    assert code == 1 and said in " ".join(report["zhihu"]["problems"])


def test_a_folder_that_exists_is_left_alone(folder):
    post = write(folder, "# T\n\nx")
    assert co("prepare", post, "--for", "csdn")[0] == 0
    (folder / "post-ready/csdn/article.md").write_text("edited", encoding="utf-8")
    code, error = co("prepare", post, "--for", "csdn")
    assert code == 1 and "--out" in error and (folder / "post-ready/csdn/article.md").read_text() == "edited"
    assert co("prepare", post, "--for", "csdn", "--out", folder / "second")[0] == 0


def test_an_unquoted_colon_in_the_front_matter_is_located(folder):
    code, error = co("check", write(folder, "---\ntags: a\ntitle: one: two\n---\nx"), "--for", "csdn")
    assert code == 1 and "not valid YAML in line 3" in error


def test_other_foreseeable_mistakes_are_one_line(folder):
    (folder / "old.md").write_bytes("# 标题".encode("gbk"))
    assert "not UTF-8" in co("check", folder / "old.md", "--for", "csdn")[1]
    assert "There is no file" in co("check", folder / "gone.md", "--for", "csdn")[1]
    assert "No rules for toutiao. Next: --for juejin,csdn,zhihu" in co("check", folder / "old.md", "--for", "toutiao")[1]
