"""WeRead (#4244): your shelf, highlights and reading time, through the interface WeRead publishes for agents.

Field meanings follow WeRead's own skill, version 1.0.7: https://github.com/Tencent/WeChatReading
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, request

weread_app = group(
    "weread",
    "WeRead (微信读书): your shelf, highlights and reading time.",
    "sign in at https://weread.qq.com/r/weread-skills, copy your API key and run co env set WEREAD_API_KEY <key> "
    "--secret. The text of books is not available",
    "highlights <book-id> --output notes.md",
    writes="Read-only.",
)

GATEWAY = "https://i.weread.qq.com/api/agent/gateway"
SKILL_VERSION = "1.0.7"  # WeRead asks every client to send the version it was written against.
CHINA = timezone(timedelta(hours=8))  # WeRead's days and months start at midnight in China.
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=1000, help="Most books to list")


def _ask(api_name: str, **fields) -> dict:
    answer = request(GATEWAY, method="POST", token=key("WEREAD_API_KEY"),
                     body={"api_name": api_name, "skill_version": SKILL_VERSION, **fields})
    if not isinstance(answer, dict):
        raise ExperimentError("WeRead sent an answer of an unknown shape. Next: try again later")
    if answer.get("errcode"):
        raise ExperimentError(f"WeRead refused: {answer.get('errmsg') or 'no reason given'} (errcode "
                              f"{answer['errcode']}). If it is about the key, copy a new one at "
                              "https://weread.qq.com/r/weread-skills. Next: co env set WEREAD_API_KEY <key> --secret")
    return answer


def _day(stamp) -> Optional[str]:
    return datetime.fromtimestamp(int(stamp), CHINA).strftime("%Y-%m-%d") if stamp else None


def _time(seconds) -> str:
    hours, minutes = divmod(int(seconds or 0) // 60, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _ebook(book: dict) -> dict:
    return {"book_id": book.get("bookId"), "title": book.get("title"), "author": book.get("author"), "kind": "ebook",
            "category": book.get("category"), "finished": book.get("finishReading") == 1,
            "last_read": _day(book.get("readUpdateTime")), "private": book.get("secret") == 1,
            "link": book.get("readerLink") or book.get("deepLink")}


def _audiobook(album: dict) -> dict:
    info, mine = album.get("albumInfo") or {}, album.get("albumInfoExtra") or {}
    return {"album_id": info.get("albumId"), "title": info.get("name"), "author": info.get("authorName"),
            "kind": "audiobook", "last_read": _day(mine.get("lectureReadUpdateTime")), "private": mine.get("secret") == 1}


@weread_app.command("shelf", epilog="Example: co weread shelf -n 50")
def shelf(limit: int = LIMIT):
    """List your shelf, last read first, with each book_id. private marks books you hide from friends. Read-only."""
    answer = _ask("/shelf/sync")
    books = [_ebook(book) for book in answer.get("books") or []]
    albums = [_audiobook(album) for album in answer.get("albums") or []]
    items = sorted(books + albums, key=lambda item: item["last_read"] or "", reverse=True)
    saved = 1 if answer.get("mp") else 0  # WeRead counts the folder of saved articles as one item of the shelf
    emit({"total": len(items) + saved, "ebooks": len(books), "audiobooks": len(albums), "saved_articles_folder": saved,
          "books": items[:limit], "not_shown": max(0, len(items) - limit)})


@weread_app.command("search", epilog='Example: co weread search "三体"')
def search(words: str = typer.Argument(..., help="Title, author or topic; WeRead gets these words and nothing else"),
           limit: int = typer.Option(10, "--limit", "-n", min=1, max=50, help="Most books to list")):
    """Find a book in WeRead's store and its book_id. Read-only."""
    # WeRead wants the user's whole question as context. It gets the search words, so no conversation leaves here.
    answer = _ask("/store/search", keyword=words, context=words, scope=10, count=limit)
    found = [{**_ebook(one.get("bookInfo") or {}), "rating_of_100": one.get("newRating"),
              "readers_now": one.get("readingCount")}
             for part in answer.get("results") or [] for one in part.get("books") or []]
    mine = ("finished", "last_read", "private")  # known only for your own shelf
    emit({"books": [{name: value for name, value in book.items() if name not in mine} for book in found[:limit]],
          "more": bool(answer.get("hasMore")) or len(found) > limit})


@weread_app.command("notes", epilog="Example: co weread notes -n 100")
def notes(limit: int = LIMIT):
    """List the books you have marked or written in, latest first, with counts. Read-only."""
    books, cursor, answer = [], {}, {"hasMore": 1}
    while answer.get("hasMore") and len(books) < limit:
        answer = _ask("/user/notebooks", count=min(100, limit - len(books)), **cursor)
        page = answer.get("books") or []
        if not page or page[-1].get("sort") == cursor.get("lastSort"):
            break
        books += page
        cursor = {"lastSort": page[-1].get("sort")}
    emit({"books_with_notes": answer.get("totalBookCount"), "books": [
        {"book_id": one.get("bookId"), "title": (one.get("book") or {}).get("title"),
         "author": (one.get("book") or {}).get("author"), "highlights": one.get("noteCount"),
         "thoughts": one.get("reviewCount"), "bookmarks": one.get("bookmarkCount"),
         "last_note": _day(one.get("sort"))} for one in books[:limit]],
        "more": bool(answer.get("hasMore")) or len(books) > limit})


def _thoughts(book_id: str) -> list:
    """Every thought and review you wrote on one book; WeRead sends them in pages."""
    found, answer = {}, {"hasMore": 1, "synckey": 0}
    while answer.get("hasMore"):
        answer = _ask("/review/list/mine", bookid=book_id, count=100, synckey=answer.get("synckey") or 0)
        page = {one["review"].get("reviewId"): one["review"] for one in answer.get("reviews") or [] if one.get("review")}
        if answer.get("hasMore") and not set(page) - set(found):
            raise ExperimentError("WeRead sent the same page of thoughts twice, so the export would be incomplete. "
                                  "Next: try again later")
        found.update(page)
    return list(found.values())


def _place(item: dict) -> int:
    start = re.match(r"\d+", str(item.get("range") or ""))
    return int(start[0]) if start else -1


def _quote(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in str(text).strip().splitlines())


def _markdown(book: dict, chapters: list, highlights: list, thoughts: list) -> str:
    """Chapters in the book's order; a thought goes under the highlight it was written on."""
    pieces = {}  # chapter uid -> [(place, text)]
    marked = {(one.get("chapterUid"), one.get("range")) for one in highlights if one.get("range")}
    for one in highlights:
        pieces.setdefault(one.get("chapterUid"), []).append((_place(one), 0, _quote(one.get("markText") or "")))
    for one in thoughts:
        own = "" if (one.get("chapterUid"), one.get("range")) in marked or not one.get("abstract") else \
            _quote(one["abstract"]) + "\n\n"
        text = f"{own}**My note** ({_day(one.get('createTime'))}): {str(one.get('content') or '').strip()}"
        pieces.setdefault(one.get("chapterUid"), []).append((_place(one), 1, text))
    names = {one.get("chapterUid"): one.get("title") for one in sorted(chapters, key=lambda c: c.get("chapterIdx") or 0)}
    lines = [f"# {book.get('title') or 'Untitled'}", book.get("author") or ""]
    for uid in [*names, *(uid for uid in pieces if uid not in names)]:
        if uid in pieces:
            lines.append(f"## {names.get(uid) or ('Another chapter' if uid else 'About the whole book')}")
            lines += [text for _, _, text in sorted(pieces[uid], key=lambda piece: piece[:2])]
    return "\n\n".join(line for line in lines if line) + "\n"


@weread_app.command("highlights", epilog="Example: co weread highlights 3300045871 --output notes.md")
def highlights(book_id: str = typer.Argument(..., help="book_id from shelf, notes or search"),
               output: Optional[Path] = typer.Option(None, help="Save to this new Markdown file instead of printing")):
    """Print your highlights and your own notes in one book as Markdown, chapter by chapter. Read-only for WeRead."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", book_id):
        raise ExperimentError('Give the book_id, not the title. Next: co weread notes, or co weread search "<title>"')
    if output and output.exists():
        raise ExperimentError(f"--output {output} already exists. Next: choose a new name")
    if output and not output.absolute().parent.is_dir():
        raise ExperimentError(f"The folder for --output {output} does not exist. Next: create it, or choose another")
    answer = _ask("/book/bookmarklist", bookId=book_id)
    marks, thoughts = answer.get("updated") or [], _thoughts(book_id)
    if not marks and not thoughts:
        raise ExperimentError("You have no highlights or notes in this book. Next: co weread notes")
    chapters = answer.get("chapters") or []
    if {one.get("chapterUid") for one in thoughts if one.get("chapterUid")} - {one.get("chapterUid") for one in chapters}:
        chapters = _ask("/book/chapterinfo", bookId=book_id).get("chapters") or chapters  # a note without a highlight
    text = _markdown(answer.get("book") or {}, chapters, marks, thoughts)
    if not output:
        print(text)
        return
    output.write_text(text, encoding="utf-8")
    emit({"saved": str(output), "highlights": len(marks), "thoughts": len(thoughts)})


def _period(month: Optional[str], year: Optional[int], everything: bool) -> tuple:
    """(WeRead's mode, a timestamp inside the period or 0 for the current one, its name)"""
    if sum([month is not None, year is not None, everything]) > 1:
        raise ExperimentError("Give one of --month, --year and --all. Next: co weread stats --help")
    if everything:
        return "overall", 0, "all time"
    now = datetime.now(CHINA)
    text = str(year) if year is not None else month or now.strftime("%Y-%m")
    shape, mode = ("%Y", "annually") if year is not None else ("%Y-%m", "monthly")
    try:
        start = datetime.strptime(text, shape).replace(tzinfo=CHINA)
    except ValueError:
        raise ExperimentError(f"{text} is not a month such as 2026-12. Next: co weread stats --help") from None
    if start > now:
        raise ExperimentError(f"{text} has not started yet. Next: co weread stats")
    current = start.strftime(shape) == now.strftime(shape)
    return mode, 0 if current else int((start + timedelta(days=14)).timestamp()), start.strftime(shape)


@weread_app.command("stats", epilog="Example: co weread stats --month 2026-12  |  co weread stats --year 2026")
def stats(month: Optional[str] = typer.Option(None, help="A month, such as 2026-12; this month if you give nothing"),
          year: Optional[int] = typer.Option(None, min=2015, max=2100, help="A whole year, such as 2026"),
          everything: bool = typer.Option(False, "--all", help="All years together")):
    """Tell how long you read in a month, a year or in all, on how many days, and which books most. Read-only."""
    mode, moment, name = _period(month, year, everything)
    answer = _ask("/readdata/detail", mode=mode, baseTime=moment)
    size = {"monthly": 10, "annually": 7, "overall": 4}[mode]  # 2026-12-01, 2026-12 or 2026
    top = [{"title": (one.get("book") or {}).get("title") or (one.get("albumInfo") or {}).get("name"),
            "time": _time(one.get("readTime"))} for one in answer.get("readLongest") or []]
    emit({"period": name, "time": _time(answer.get("totalReadTime")), "seconds": answer.get("totalReadTime") or 0,
          "days_read": answer.get("readDays"), "average_per_day": _time(answer.get("dayAverageReadTime")),
          "books_finished": (answer.get("shareInfo") or {}).get("finishReadingCount"), "most_read": top,
          "minutes": {_day(start)[:size]: round(seconds / 60)
                      for start, seconds in sorted((answer.get("readTimes") or {}).items(), key=lambda one: int(one[0]))}})
