"""Zhihu, 知乎 (#4264): search it, and find questions worth answering, through its open data platform."""

import re
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import typer

from .api import ExperimentError, emit, group, key, request

PROFILE = "https://developer.zhihu.com/profile"
zhihu_app = group(
    "zhihu",
    "Zhihu (知乎), a Chinese question and answer site: search it, see the hot list, find questions worth answering, read "
    "what others answered, and your own posts with their numbers. Texts are summaries; the link leads to the whole.",
    f"sign in at {PROFILE} with your Zhihu account, create an Access Secret, then co env set ZHIHU_ACCESS_SECRET "
    "<secret> --secret. Each day has free calls; after them Zhihu takes money from your balance there, if it has any. "
    "co zhihu quota shows what is left",
    'questions "AI Agent"',
    writes="Read-only.",
)

API = "https://developer.zhihu.com/api/v1"
TYPES = ("all", "answer", "article", "zvideo", "pin", "question")
TIMES = ("EditTime", "CreateTime", "CreatedAt")
PICTURES = ("AuthorAvatar", "AuthorBadge", "ThumbnailUrl")
REFUSED = {
    10001: "The question, the link or another input is wrong, or it does not exist. Next: check it and run this again",
    20001: "The Access Secret is wrong or was replaced, or this computer's clock is more than 10 minutes off. "
           f"Next: copy it from {PROFILE}, then co env set ZHIHU_ACCESS_SECRET <secret> --secret",
    30001: "Too many calls at once, or today's calls are used up. Next: co zhihu quota",
    30002: "The calls you may make are used up. Next: co zhihu quota",
    30003: "Zhihu's risk control stopped this call. Next: do not repeat it; look at your account on " + PROFILE,
}
LIMIT, OFFSET = "How many", "Where to start: the number that the answer before names under next"


def _zhihu(path: str, kind: type = dict, **params):
    """The Data of one answer. The platform wraps it in Code and Message, and checks the time of each request."""
    try:
        answer = request(f"{API}/{path}", token=key("ZHIHU_ACCESS_SECRET"), params=params, whole=True,
                         headers={"X-Request-Timestamp": str(int(time.time()))}).json()
    except ExperimentError as error:
        code = {401: 20001, 429: 30001}.get(error.status)
        if not code:
            raise
        raise ExperimentError(REFUSED[code], status=error.status) from None
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or "Code" not in answer or not isinstance(answer.get("Data") or kind(), kind):
        raise ExperimentError("Zhihu gave an answer that is not from its API. Next: wait a minute and run this again")
    if answer["Code"] != 0:
        what = REFUSED.get(answer["Code"], "Next: wait a minute and run this again")
        raise ExperimentError(f"Zhihu refused ({answer['Code']}, {answer.get('Message')}). {what}")
    return answer.get("Data") or kind()


def _items(data: dict) -> list:
    """What Zhihu sent, without pictures, and with times a person can read."""
    kept = [{name: value for name, value in item.items() if name not in PICTURES and value not in ("", [], None)}
            for item in data.get("Items") or []]
    for item in kept:
        for name in TIMES:
            if item.get(name):
                item[name] = datetime.fromtimestamp(item[name], timezone.utc).isoformat()
    return kept


def _paged(data: dict, name: str, command: str) -> None:
    """Zhihu leaves out what it cannot show, so a short or empty page is no sign of the end. Only Paging is."""
    paging = data.get("Paging") or {}
    answer = {name: _items(data), "in_total": paging.get("Totals")}
    if paging.get("IsEnd") is False:
        following = paging.get("NextOffset")
        answer["next"] = f"{command} --offset {following}" if following else "There is more, but Zhihu did not say where."
    emit(answer)


def _question(value: str) -> str:
    match = re.fullmatch(r"(?:https://www\.zhihu\.com/question/)?(\d+)(?:[/?#].*)?", value.strip())
    if not match:
        raise typer.BadParameter(f"{value!r} is not a question number or a www.zhihu.com/question/ link.")
    return match[1]


def _post(value: Optional[str]) -> Optional[str]:
    parsed = urlparse(value or "https://www.zhihu.com")
    if parsed.scheme != "https" or parsed.hostname not in ("www.zhihu.com", "zhuanlan.zhihu.com"):
        raise typer.BadParameter(f"{value!r} is not a link to a post on www.zhihu.com or zhuanlan.zhihu.com.")
    return value


def _words(value: Optional[str]) -> Optional[str]:
    if value is not None and not value.strip():
        raise typer.BadParameter("it is empty.")
    return value


@zhihu_app.command("search", epilog='Example: co zhihu search "AI agent 框架" -n 5')
def search(words: str = typer.Argument(..., callback=_words, help="What to look for"),
           limit: int = typer.Option(10, "--limit", "-n", min=1, max=10, help=f"{LIMIT}; Zhihu gives 10 at most")):
    """Search Zhihu's questions, answers and articles, with votes, comments and the start of each text. Read-only."""
    data = _zhihu("content/zhihu_search", Query=words, Count=limit)
    answer = {"found": _items(data)}
    emit(answer if answer["found"] else {**answer, "reason": data.get("EmptyReason") or "Zhihu gave no reason."})


@zhihu_app.command("hot", epilog="Example: co zhihu hot -n 10")
def hot(limit: int = typer.Option(30, "--limit", "-n", min=1, max=30, help=LIMIT)):
    """List the hot list (热榜) as it is now, in its own order. Read-only."""
    emit({"hot": _items(_zhihu("content/hot_list", Limit=limit))})


@zhihu_app.command("questions", epilog='Example: co zhihu questions "AI Agent" -n 10  |  co zhihu questions')
def questions(topic: Optional[str] = typer.Argument(None, callback=_words, help="A topic. Without one, Zhihu goes by your own profile"),
              limit: int = typer.Option(5, "--limit", "-n", min=1, max=20, help=LIMIT)):
    """List questions that Zhihu suggests you answer. See what is already said there with co zhihu answers. Read-only."""
    emit({"questions": _items(_zhihu("user/question_recommendations", Query=topic, Count=limit))})


@zhihu_app.command("answers", epilog="Example: co zhihu answers https://www.zhihu.com/question/123 -n 10")
def answers(question: str = typer.Argument(..., callback=_question, help="The question's number, or its link"),
            limit: int = typer.Option(20, "--limit", "-n", min=1, max=50, help=LIMIT),
            offset: int = typer.Option(0, "--offset", min=0, help=OFFSET)):
    """Read summaries of the answers a question already has, each with its link. Read-only."""
    data = _zhihu("content/question_answers", QuestionUrl=f"https://www.zhihu.com/question/{question}", Limit=limit, Offset=offset)
    _paged(data, "answers", f"co zhihu answers {question} -n {limit}")


@zhihu_app.command("mine", epilog="Example: co zhihu mine --type article --top  |  co zhihu mine https://zhuanlan.zhihu.com/p/123")
def mine(post: Optional[str] = typer.Argument(None, callback=_post, help="A link to one post of yours, for all its numbers, reads included"),
         content: str = typer.Option("all", "--type", help="all, answer, article, zvideo (video), pin (short post) or question"),
         top: bool = typer.Option(False, "--top", help="The most liked first; otherwise the newest"),
         limit: int = typer.Option(20, "--limit", "-n", min=1, max=50, help=LIMIT),
         offset: int = typer.Option(0, "--offset", min=0, help=OFFSET)):
    """List your own posts with their likes, comments and favourites, or give one post's numbers in full. Read-only."""
    if post:
        found = _items(_zhihu("user/creator_content_stats", ContentUrl=post))
        return emit({"post": found[0] if found else None, **({} if found else {"note": "Zhihu has no numbers for it yet."})})
    if content not in TYPES:
        raise typer.BadParameter(f"{content!r} is not one of {', '.join(TYPES)}.", param_hint="--type")
    data = _zhihu("user/contents", ContentType=content, SortField="like_count" if top else "ts", Limit=limit, Offset=offset)
    _paged(data, "posts", f"co zhihu mine --type {content}{' --top' if top else ''} -n {limit}")


@zhihu_app.command("quota", epilog="Example: co zhihu quota")
def quota():
    """Show today's free calls for each service, used and left. Zhihu starts them again at midnight in Beijing. Costs no call. Read-only."""
    emit({"today": _zhihu("quota", kind=list)})
