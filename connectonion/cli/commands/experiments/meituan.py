"""Meituan (美团) travel search through Meituan's own CLI, ht-ai-open.

ht-ai-open makes the request; co only hands it the question and the token.
Meituan's sign-in helper, pt-passport, is left out on purpose: the package it
bundles, @sec/cliguard, keeps a background process that reports a device
fingerprint. The user makes a token on developer.meituan.com instead.
"""

import os

import typer

from .api import group, key
from .native import run

meituan_app = group(
    "meituan",
    "Meituan / 美团: search hotels, sights, trains and flights in China, through ht-ai-open.",
    "npm install -g @meituan-travel/ht-ai-open@0.0.4, create a token on developer.meituan.com (console > personal "
    "developer > Token), then save it as MEITUAN_HT_TOKEN with co env set --secret",
    'search "广州塔附近的景点" --city 广州',
)


@meituan_app.command("search", epilog='Example: co meituan search "外滩附近的酒店" --city 上海')
def search(
    query: str = typer.Argument(..., help="What to find, in plain words; Chinese works best"),
    city: str = typer.Option(..., help="City to search in, such as 广州; Meituan would otherwise assume Beijing"),
):
    """Find hotels, sights and their tickets, trains, flights and holiday packages. Read-only; books nothing.

    An answer can take two minutes. Not covered: restaurants, sports venues, gaming places and group deals.
    """
    # --name=value keeps a query that starts with a dash from being read as an option.
    run("ht-ai-open", ["query", f"--city={city}", f"--query={query}", "-o", "json"], timeout=130,
        env={**os.environ, "MEITUAN_HT_TOKEN": key("MEITUAN_HT_TOKEN")})
