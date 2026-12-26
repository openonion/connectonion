"""SMZDM (什么值得买, #4278), through Haina (海纳), the platform its maker opened for agents.

Inputs and answers: https://ai.zhidemai.com/haina-platform. Haina has an MCP server too. Its tool names are shown only
to a key, while these four addresses are documented field by field, take the same key and cost the same.
"""

import ast
import re
import uuid
from datetime import datetime
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, request

smzdm_app = group(
    "smzdm",
    "SMZDM (什么值得买): is this a good price in China? Compare products, deals, reviews and rankings.",
    "sign in at https://ai.zhidemai.com/haina-platform with a mainland China phone number, apply for a key, switch on "
    "商品检索 Pro, 好价检索 Pro, 商品评论信息 and 热榜检索 for it, and run co env set HAINA_API_KEY <key> --secret",
    'search "降噪耳机" --max 1000',
    writes="Read-only: a person buys in the shop behind the link. Each command is one call on the key: free up to a "
           "monthly number, then paid from the account's balance.",
)

HOST = "https://gw-openapi.zhidemai.com"
KEYS_PAGE = "https://ai.zhidemai.com/haina-platform"
REFUSED = {
    401: f"The Haina key was refused. Next: copy it again from {KEYS_PAGE}, then co env set HAINA_API_KEY <key> --secret",
    403: f"This key may not do this. Next: at {KEYS_PAGE}, under API Key 管理, check that the key is not paused and "
         "switch this ability on for it (the API switch, not the MCP one)",
    429: "Haina took no more calls from this key: either too many in one second, or the free calls or the balance are "
         f"used up. Next: run it again in a few seconds, and if that fails too, look at 使用统计 on {KEYS_PAGE}",
}

WORDS = typer.Argument(..., help="What to look for, best in Chinese, such as 降噪耳机")
LIMIT = typer.Option(10, "--limit", "-n", min=1, max=50, help="How many to show")
MAX = typer.Option(None, "--max", min=0, help="Highest price in yuan")


def _ask(path: str, body: dict) -> dict:
    try:
        response = request(f"{HOST}/{path}", method="POST", body=body, headers={"x-api-key": key("HAINA_API_KEY")}, whole=True)
    except ExperimentError as error:
        if error.status in REFUSED:
            raise ExperimentError(REFUSED[error.status], status=error.status) from None
        raise
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or not isinstance(answer.get("data") or {}, dict):
        raise ExperimentError("Haina sent something that is not its usual answer. Next: run the same command again in a minute")
    failed = answer.get("error") or (answer.get("error_msg") if answer.get("error_code") else None)
    if failed or answer.get("success") is False:
        raise ExperimentError(f"Haina could not answer: {str(failed)[:300]}. Next: try other words, or again in a minute")
    return answer


def _list(answer: dict, name: str) -> list:
    return [row for row in answer.get(name) or [] if isinstance(row, dict)]


def _search(path: str, words: str) -> list:
    answer = _ask(path, {"product_query": _words(words), "request_from": "haina", "question_id": uuid.uuid4().hex})
    return _list(answer.get("data") or {}, "rows")


def _words(value: str) -> str:
    if not value.strip() or len(value) > 200:
        raise ExperimentError("Give 1 to 200 characters to look for, such as 降噪耳机")
    return value.strip()


def _given(value):
    """Haina writes a missing value as an empty text or as the word null."""
    return None if value in ("", "null") else value


def _yuan(value) -> Optional[float]:
    """5999.0 from the ¥5999.0 or 5999.0 that Haina sends as text; None for a price told in words."""
    found = re.fullmatch(r"[¥￥]?\s*(\d+(?:\.\d+)?)\s*元?", str(value).replace(",", "").strip())
    return float(found[1]) if found else None


def _usual(tags) -> Optional[dict]:
    """The usual and the lowest prices by name. They come as the text of a Python list, which json cannot read."""
    try:
        return {tag["title"]: _yuan(tag["price"]) for tag in ast.literal_eval(str(tags))} or None
    except (ValueError, SyntaxError, TypeError, KeyError):
        return None


def _show(words: str, results: list, limit: int, highest: float = None, note: str = None) -> None:
    kept = [row for row in results if highest is None or (row["price_yuan"] is not None and row["price_yuan"] <= highest)]
    more = {"above_the_price_or_without_one": len(results) - len(kept)} if len(results) > len(kept) else {}
    if not results:
        note = "Nothing found. Next: try a shorter or a more exact product name, in Chinese"
    emit({"read_at": datetime.now().astimezone().isoformat(timespec="seconds"), "words": words, "results": kept[:limit],
          "not_shown": max(0, len(kept) - limit), **more, **({"note": note} if note else {}),
          "source": "什么值得买 (SMZDM)"})


@smzdm_app.command("search", epilog='Example: co smzdm search "降噪耳机" --max 1000')
def search(words: str = WORDS, highest: Optional[float] = MAX, limit: int = LIMIT):
    """Find a product in China's shops with today's price beside its usual and lowest ones. Read-only."""
    found = [{"title": row.get("title"), "price_yuan": _yuan(_given(row.get("price")) or row.get("page_price")),
              "compare_yuan": _usual(row.get("price_tags")), "mall": _given(row.get("mall_name")),
              "shop": _given(row.get("shop_name")), "sold": _given(row.get("sales_cnt")),
              "comments": _given(row.get("comment_cnt")), "url": _given(row.get("url"))}
             for row in _search("product/v1", words)]
    _show(words, found, limit, highest)


@smzdm_app.command("deals", epilog='Example: co smzdm deals "降噪耳机" --max 1000')
def deals(words: str = WORDS, highest: Optional[float] = MAX, limit: int = LIMIT):
    """List good prices that people checked, with the coupon and the steps to get each one. Read-only."""
    found = [{"title": row.get("title"), "price_yuan": _yuan(_given(row.get("digital_price")) or row.get("price")),
              "price": _given(row.get("price")), "coupon": _given(row.get("coupon")), "offer": _given(row.get("activity")),
              "steps": _given(row.get("product_buy_step")), "why": _given(row.get("bl_reason")),
              "mall": _given(row.get("mall_name")), "posted": _given(row.get("pubdate")), "article": _given(row.get("url")),
              "buy_at": _given(row.get("direct_link"))} for row in _search("hj-search/discount/v2", words)]
    _show(words, found, limit, highest, "Deals end without notice. Compare posted with today, and check the price in the shop.")


@smzdm_app.command("reviews", epilog='Example: co smzdm reviews "索尼 WH-1000XM5"')
def reviews(product: str = typer.Argument(..., help="An exact product, such as 索尼 WH-1000XM5; a kind of product finds nothing"),
            limit: int = typer.Option(5, "--limit", "-n", min=1, max=50, help="How many points of each kind")):
    """Sum up what buyers liked and disliked about one product, with quotes and the articles they come from. Read-only."""
    found = []
    for item in _list(_ask("kg_comment/api/v1/search", {"query": _words(product)}), "search_result"):
        kinds = {}  # Haina sends every like before the first dislike, so each kind gets its own limit
        for point in _list(item, "entity_comments"):
            kinds.setdefault(point.get("attribute_name"), []).append({
                "point": point.get("attribute_value"), "about": point.get("dimension"),
                "said": (point.get("attribute_description") or [])[:3], "articles_count": point.get("count"),
                "articles": (point.get("list_link") or [])[:3]})
        found.append({"product": item.get("entity_name"), "points": {kind: points[:limit] for kind, points in kinds.items()},
                      "points_not_shown": {kind: len(points) - limit for kind, points in kinds.items() if len(points) > limit}})
    _show(product, found, 5)


@smzdm_app.command("top", epilog='Example: co smzdm top "防晒霜 油皮"')
def top(words: str = typer.Argument(..., help="A kind of product, with its use if you like, such as 防晒霜 油皮"), limit: int = LIMIT):
    """List what ranks high for a kind of product, with the ranking it comes from and its price. Read-only."""
    answer = _ask("hn_ranking/v1/search", {"query": _words(words)})
    found = [{"title": item.get("title"), "price_yuan": item.get("price"), "best_rank": item.get("best_rank"),
              "rankings": item.get("boards"), "brand": _given(item.get("brand")), "mall": _given(item.get("platform")),
              "url": _given(item.get("url"))} for item in _list(answer, "items")]
    no_ranking = "no_board_matched" in (answer.get("degradations") or [])
    _show(words, found, limit, note="No ranking matches these words, so these are single products that do." if no_ranking else None)
