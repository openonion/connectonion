"""`co weread` (#4244), offline: WeRead's gateway with the fields its published skill 1.0.7 describes. Invented books."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
BOOK = {"bookId": "33", "title": "系统之书", "author": "某人", "category": "社科", "readUpdateTime": 1798214400,
        "finishReading": 1, "secret": 0, "readerLink": "https://weread.qq.com/web/reader/abc", "cover": "c.jpg"}
ALBUM = {"albumInfo": {"albumId": "a1", "name": "广播剧", "authorName": "台"},
         "albumInfoExtra": {"secret": 1, "lectureReadUpdateTime": 1798400000}}
CHAPTERS = [{"chapterUid": 7, "chapterIdx": 3, "title": "第一章"}, {"chapterUid": 2, "chapterIdx": 1, "title": "序"}]
MARKS = [{"markText": "later", "range": "800-810", "chapterUid": 7},
         {"markText": "first\nsecond", "range": "120-140", "chapterUid": 7},
         {"markText": "opening", "range": "5-9", "chapterUid": 2}]


def thought(number, chapter, place="", abstract="", content="my idea"):
    return {"review": {"reviewId": f"r{number}", "content": content, "abstract": abstract, "range": place,
                       "chapterUid": chapter, "createTime": 1798214400}}


@pytest.fixture
def weread(monkeypatch):
    """weread.answers maps an api_name to its answer, or to a list of pages; weread.asked holds the bodies sent."""
    weread = SimpleNamespace(asked=[], tokens=[], settings={"WEREAD_API_KEY": "wrk-12345"}, answers={
        "/book/bookmarklist": {"updated": MARKS, "chapters": CHAPTERS, "book": BOOK},
        "/review/list/mine": {"reviews": [], "hasMore": 0}})

    def respond(method, url, *, json, headers, **_):
        weread.asked.append(json)
        weread.tokens.append(headers["Authorization"])
        answer = weread.answers[json["api_name"]]
        return httpx.Response(200, json=answer.pop(0) if isinstance(answer, list) else answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: weread.settings.get(name))
    return weread


def co(*args):
    result = runner.invoke(app, ["weread", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def refused(*args):
    result = runner.invoke(app, ["weread", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_the_shelf_counts_audiobooks_and_the_article_folder_and_puts_the_last_read_first(weread):
    weread.answers["/shelf/sync"] = {"books": [BOOK], "albums": [ALBUM], "mp": {"title": "文章收藏"}}
    shelf = json.loads(co("shelf"))
    assert (shelf["total"], shelf["ebooks"], shelf["audiobooks"]) == (3, 1, 1)
    assert [(one["title"], one["private"]) for one in shelf["books"]] == [("广播剧", True), ("系统之书", False)]


def test_a_shelf_cut_short_says_how_many_are_missing(weread):
    weread.answers["/shelf/sync"] = {"books": [BOOK] * 5, "albums": []}
    shelf = json.loads(co("shelf", "-n", "2"))
    assert len(shelf["books"]) == 2 and shelf["not_shown"] == 3 and shelf["total"] == 5


def test_every_request_carries_the_key_and_the_version(weread):
    weread.answers["/shelf/sync"] = {}
    co("shelf")
    assert weread.tokens == ["Bearer wrk-12345"] and weread.asked == [{"api_name": "/shelf/sync", "skill_version": "1.0.7"}]


def test_a_search_sends_the_words_and_nothing_about_the_conversation(weread):
    weread.answers["/store/search"] = {"hasMore": 1, "results": [
        {"scope": 17, "books": [{"bookInfo": BOOK, "newRating": 91, "readingCount": 12}]}]}
    found = json.loads(co("search", "系统"))
    assert weread.asked[0]["context"] == weread.asked[0]["keyword"] == "系统" and weread.asked[0]["scope"] == 10
    assert found["books"][0]["book_id"] == "33" and "finished" not in found["books"][0] and found["more"] is True


def test_notes_follow_the_pages_until_the_limit(weread):
    page = [{"bookId": str(i), "book": BOOK, "noteCount": 4, "reviewCount": 2, "sort": 2000 - i} for i in range(100)]
    last = [{"bookId": "last", "book": BOOK, "noteCount": 1, "reviewCount": 0, "sort": 1000}]
    weread.answers["/user/notebooks"] = [{"totalBookCount": 101, "hasMore": 1, "books": page}, {"hasMore": 0, "books": last}]
    listed = json.loads(co("notes", "-n", "300"))
    assert len(listed["books"]) == 101 and listed["more"] is False
    assert weread.asked[1]["lastSort"] == 1901


def test_the_same_page_of_notes_again_ends_the_list(weread):
    page = {"hasMore": 1, "books": [{"bookId": "1", "sort": 5}]}
    weread.answers["/user/notebooks"] = [page, page]
    listed = json.loads(co("notes"))
    assert len(listed["books"]) == 1 and listed["more"] is True


def test_highlights_follow_the_book_and_a_note_stands_under_its_sentence(weread):
    weread.answers["/review/list/mine"] = {"hasMore": 0, "reviews": [
        thought(1, 7, "120-140", "first second"), thought(2, 7, "500-510", "elsewhere", "other idea"),
        thought(3, 0, content="a good book")]}
    assert co("highlights", "33").startswith("""# 系统之书

某人

## 序

> opening

## 第一章

> first
> second

**My note** (2026-12-26): my idea

> elsewhere

**My note** (2026-12-26): other idea

> later

## About the whole book

**My note** (2026-12-26): a good book
""")


def test_a_note_in_a_chapter_without_a_highlight_finds_its_chapter(weread):
    weread.answers["/review/list/mine"] = {"hasMore": 0, "reviews": [thought(1, 5, "300-310", "quoted")]}
    weread.answers["/book/chapterinfo"] = {"chapters": [*CHAPTERS, {"chapterUid": 5, "chapterIdx": 2, "title": "引子"}]}
    text = co("highlights", "33")
    assert text.index("## 序") < text.index("## 引子") < text.index("> quoted") < text.index("## 第一章")


def test_the_table_of_contents_is_not_asked_for_without_need(weread):
    co("highlights", "33")
    assert [body["api_name"] for body in weread.asked] == ["/book/bookmarklist", "/review/list/mine"]


def test_thoughts_come_from_every_page(weread, tmp_path):
    weread.answers["/review/list/mine"] = [{"hasMore": 1, "synckey": 9, "reviews": [thought(1, 7)]},
                                           {"hasMore": 0, "reviews": [thought(2, 7)]}]
    saved = tmp_path / "notes.md"
    assert json.loads(co("highlights", "33", "--output", str(saved)).splitlines()[0])["thoughts"] == 2
    assert weread.asked[-1]["synckey"] == 9 and saved.read_text(encoding="utf-8").count("My note") == 2


def test_a_page_that_repeats_writes_no_half_export(weread, tmp_path):
    page = {"hasMore": 1, "synckey": 0, "reviews": [thought(1, 7)]}
    weread.answers["/review/list/mine"] = [page, page]
    assert "incomplete" in refused("highlights", "33", "--output", str(tmp_path / "notes.md"))
    assert not (tmp_path / "notes.md").exists()


def test_an_existing_file_or_a_missing_folder_stops_it_before_anything_is_asked(weread, tmp_path):
    (tmp_path / "mine.md").write_text("mine", encoding="utf-8")
    assert "already exists" in refused("highlights", "33", "--output", str(tmp_path / "mine.md"))
    assert "does not exist" in refused("highlights", "33", "--output", str(tmp_path / "no" / "x.md"))
    assert "book_id" in refused("highlights", "系统之书")
    assert not weread.asked


def test_a_book_without_notes_says_so(weread):
    weread.answers["/book/bookmarklist"] = {"updated": []}
    assert "no highlights or notes" in refused("highlights", "33")


def test_stats_of_a_past_month_ask_for_a_moment_inside_it(weread):
    weread.answers["/readdata/detail"] = {
        "totalReadTime": 43500, "readDays": 2, "dayAverageReadTime": 1403, "shareInfo": {"finishReadingCount": 1},
        "readTimes": {"1764604800": 5400, "1764518400": 1800},
        "readLongest": [{"book": BOOK, "readTime": 3600}, {"albumInfo": {"name": "广播剧"}, "readTime": 600}]}
    stats = json.loads(co("stats", "--month", "2025-12"))
    assert weread.asked[0]["mode"] == "monthly" and 1764518400 < weread.asked[0]["baseTime"] < 1767196800
    assert stats["time"] == "12 h 5 min" and stats["minutes"] == {"2025-12-01": 30, "2025-12-02": 90}
    assert stats["most_read"] == [{"title": "系统之书", "time": "1 h 0 min"}, {"title": "广播剧", "time": "10 min"}]


@pytest.mark.parametrize("args, mode", [([], "monthly"), (["--all"], "overall")])
def test_the_current_period_is_zero(weread, args, mode):
    weread.answers["/readdata/detail"] = {}
    assert json.loads(co("stats", *args))["time"] == "0 min"
    assert (weread.asked[0]["mode"], weread.asked[0]["baseTime"]) == (mode, 0)


@pytest.mark.parametrize("args, said", [(["--month", "12"], "2026-12"), (["--month", "2099-01"], "not started"),
                                        (["--month", "2025-12", "--all"], "Give one")])
def test_a_wrong_period_is_refused_before_anything_is_asked(weread, args, said):
    assert said in refused("stats", *args)
    assert not weread.asked


def test_an_error_inside_a_normal_answer_names_the_key_page(weread):
    weread.answers["/shelf/sync"] = {"errcode": -2012, "errmsg": "登录超时"}
    message = refused("shelf")
    assert "登录超时" in message and "co env set WEREAD_API_KEY" in message


def test_without_a_key_the_setting_is_named(weread):
    weread.settings.clear()
    assert "co env set WEREAD_API_KEY" in refused("shelf")
