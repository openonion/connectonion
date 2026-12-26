"""`co wordpress` (#4377), offline: what each command asks the site, and what it says when that fails.

The answers copy the shapes WordPress 7.2 returned.
"""

import json
import shlex
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
SEEN = "2026-12-26T05:44:49"


def post(number=42, kind="post", status="draft", title="Old title", content="<p>Old</p>", version=SEEN):
    return {"id": number, "type": kind, "status": status, "title": {"raw": title}, "content": {"raw": content},
            "link": f"https://site.example/?p={number}", "modified_gmt": version, "generated_slug": "old-title",
            "permalink_template": "https://site.example/2026/%postname%/"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    """A site whose answers a test can replace: (method, path) -> response or exception."""
    monkeypatch.chdir(tmp_path)
    site = SimpleNamespace(
        settings={"WORDPRESS_URL": "https://site.example", "WORDPRESS_USERNAME": "writer",
                  "WORDPRESS_APP_PASSWORD": "fake secret"},
        calls=[],
        answers={
            ("GET", "users/me"): httpx.Response(200, json={"capabilities": {"edit_others_pages": True}}),
            ("GET", "posts"): httpx.Response(200, json=[post(1, version="2026-01-01T00:00:00")]),
            ("GET", "pages"): httpx.Response(200, json=[post(2, "page", version="2026-02-02T00:00:00")]),
            ("GET", "posts/42"): httpx.Response(200, json=post()),
            ("POST", "posts"): httpx.Response(201, json=post()),
            ("POST", "posts/42"): httpx.Response(200, json=post(version="2026-12-26T06:00:00")),
            ("POST", "media"): httpx.Response(201, json={"id": 7, "source_url": "https://site.example/up/sun.png"}),
        },
        folder=tmp_path,
    )

    def respond(method, url, **sent):
        path = sent["params"]["rest_route"].removeprefix("/wp/v2/")
        site.calls.append((method, path, sent))
        answer = site.answers.get((method, path)) or httpx.Response(404, json={"message": "Invalid post ID."})
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: site.settings.get(name))
    return site


def run(*args):
    result = runner.invoke(app, ["wordpress", *args])
    assert result.exception is None, result.exception
    return json.loads(result.stdout.splitlines()[0])


def failure(*args):
    error = runner.invoke(app, ["wordpress", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake secret" not in str(error)
    return str(error)


def article(site, text, name="article.md"):
    (site.folder / name).write_text(text, encoding="utf-8")
    return name


def writes(site):
    return [(path, sent) for method, path, sent in site.calls if method != "GET"]


def sent_html(site, text):
    run("draft", article(site, f"# T\n\n{text}"))
    return writes(site)[-1][1]["json"]["content"]


def test_posts_and_pages_are_one_list_with_the_last_change_first(site):
    assert [(one["id"], one["type"]) for one in run("pages", "--search", "price")] == [(2, "page"), (1, "post")]
    assert site.calls[-1][2]["params"]["search"] == "price"


def test_a_page_is_found_by_its_id_when_no_post_has_it(site):
    site.answers["GET", "pages/2"] = httpx.Response(200, json=post(2, "page", content="<p>你好</p>"))
    assert run("read", "2")["content"] == "<p>你好</p>"


def test_an_id_nobody_has_names_the_list(site):
    assert "no post or page 9" in failure("read", "9")


def test_the_first_heading_is_the_title_and_leaves_the_text(site):
    answer = run("draft", article(site, "# *洋葱* & more\n\n## Part\n\nText\n"))
    path, sent = writes(site)[0]
    assert (path, sent["json"]["title"], sent["json"]["status"]) == ("posts", "洋葱 & more", "draft")
    assert sent["json"]["content"] == "<h2>Part</h2>\n<p>Text</p>\n"
    assert answer["preview"].endswith("&preview=true")


def test_title_overrides_the_heading(site):
    run("draft", article(site, "# A\n\nText"), "--title", "B")
    assert writes(site)[0][1]["json"]["title"] == "B"


def test_a_file_without_a_title_is_not_sent(site):
    assert "--title" in failure("draft", article(site, "Text"))
    assert not site.calls


def test_a_wrapped_line_stays_one_line(site):
    assert sent_html(site, "One\ntwo\n") == "<p>One two</p>\n"


def test_a_table_is_written_as_a_table_block(site):
    html = sent_html(site, "| a | b |\n|---|--:|\n| 1 | 2 |\n")
    assert html.startswith('<!-- wp:table -->\n<figure class="wp-block-table">')
    assert html.endswith("</table></figure>\n<!-- /wp:table -->\n")
    assert '<td class="has-text-align-right" data-align="right">2</td>' in html


def test_a_picture_is_uploaded_once_and_the_article_points_at_it(site):
    (site.folder / "太阳 1.png").write_bytes(b"png")
    text = "![Sun](太阳%201.png) ![Sun](太阳%201.png) ![Far](https://far.example/x.png)"
    html = sent_html(site, text)
    assert [path for path, _ in writes(site)] == ["media", "posts"]
    assert writes(site)[0][1]["files"]["file"] == ("太阳 1.png", b"png", "image/png")
    assert writes(site)[0][1]["data"] == {"alt_text": "Sun"}
    assert html.count('src="https://site.example/up/sun.png" alt="Sun" class="wp-image-7"') == 2
    assert 'src="https://far.example/x.png"' in html


def test_a_missing_picture_stops_everything_before_it_starts(site):
    assert "gone.png" in failure("draft", article(site, "# T\n\n![x](gone.png)"))
    assert not site.calls


def test_a_private_file_named_as_a_picture_is_not_uploaded(site):
    (site.folder / "salary.pdf").write_bytes(b"pdf")
    assert "salary.pdf" in failure("draft", article(site, "# T\n\n![x](salary.pdf)"))
    assert not site.calls


def test_a_picture_with_its_data_inside_stays_as_it_is(site):
    inside = "data:image/png;base64," + "A" * 400
    assert f'src="{inside}"' in sent_html(site, f"![x]({inside})")


def test_a_refused_picture_is_named_and_no_draft_is_made(site):
    (site.folder / "big.png").write_bytes(b"png")
    site.answers["POST", "media"] = httpx.Response(500, json={"message": "exceeds upload_max_filesize"})
    said = failure("draft", article(site, "# T\n\n![x](big.png)"))
    assert "big.png was not taken" in said and "upload_max_filesize" in said
    assert [path for path, _ in writes(site)] == ["media"]


def test_update_previews_and_writes_nothing(site):
    answer = run("update", "42", article(site, "New"), "--version", SEEN)
    assert answer["target"]["title"] == "Old title" and "no visitor sees it" in answer["note"]
    assert not writes(site) and not list(site.folder.glob("wordpress-*"))


def test_a_text_somebody_changed_since_is_left_alone(site):
    assert "was changed on the site" in failure("update", "42", article(site, "New"), "--version", "2026-01-01T00:00:00", "--yes")
    assert not writes(site)


def test_update_saves_the_old_text_and_its_put_back_command_restores_it(site):
    site.answers["GET", "posts/42"] = httpx.Response(200, json=post(status="publish", content="<p>旧\n\n</p>"))
    answer = run("update", "42", article(site, "# New\n\nText"), "--version", SEEN, "--yes")
    site.answers["GET", "posts/42"] = httpx.Response(200, json=post(version="2026-12-26T06:00:00"))
    run(*shlex.split(answer["put_back"])[2:])
    assert [sent["json"] for _, sent in writes(site)] == [
        {"title": "New", "content": "<p>Text</p>\n"}, {"title": "Old title", "content": "<p>旧\n\n</p>"}]


def test_publish_previews_the_title_and_the_address(site):
    answer = run("publish", "42")
    assert answer["target"]["address_when_published"] == "https://site.example/2026/old-title/"
    assert answer["target"]["title"] == "Old title" and "unpublish 42" in answer["note"]
    assert not writes(site)


def test_publish_and_unpublish_change_only_the_status(site):
    run("publish", "42", "--yes")
    site.answers["GET", "posts/42"] = httpx.Response(200, json=post(status="publish"))
    run("unpublish", "42", "--yes")
    assert [sent["json"] for _, sent in writes(site)] == [{"status": "publish"}, {"status": "draft"}]


def test_a_wrong_password_is_named_and_not_a_wrong_parameter(site):
    site.answers["GET", "users/me"] = httpx.Response(401, json={"message": "You are not currently logged in."})
    assert "application password" in failure("pages")


def test_a_user_who_may_not_see_drafts_is_told_which_role_can(site):
    site.answers["GET", "users/me"] = httpx.Response(200, json={"capabilities": {"edit_posts": True}})
    assert "Editor role" in failure("pages")


@pytest.mark.parametrize("answer, said", [
    (httpx.ConnectError("refused"), "not answering"),
    (httpx.ReadTimeout("slow"), "may still have been made"),
    (httpx.RemoteProtocolError("Server disconnected"), "may still have been made"),
    (httpx.Response(301, headers={"location": "https://www.site.example/"}), "not as WordPress"),
    (httpx.Response(200, text="<html>"), "not as WordPress"),
])
def test_a_site_that_does_not_answer_as_wordpress(site, answer, said):
    site.answers["GET", "posts/42"] = answer
    assert said in failure("read", "42")


@pytest.mark.parametrize("name", ["gone.md", "photo.png"])
def test_a_file_that_is_no_article_is_refused_first(site, name):
    (site.folder / "photo.png").write_bytes(b"png")
    assert name in failure("draft", name)
    assert not site.calls
