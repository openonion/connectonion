"""Read-first Dropbox, Figma and Shopify experiments."""

import re
from enum import Enum
from pathlib import Path
from typing import List, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import typer

from .api import ExperimentError, cache_name, emit, group, hosted, key, request, segment, with_cached_token
from .download import download

dropbox_app = group(
    "dropbox",
    "Dropbox: list folders, search, and download files.",
    "save DROPBOX_APP_KEY and DROPBOX_APP_SECRET from your app at dropbox.com/developers/apps, then co dropbox connect "
    "once; a DROPBOX_TOKEN from the app's page also works, for about four hours",
    "list",
)
figma_app = group(
    "figma",
    "Figma: read files, components and comments, and save a frame as an image.",
    "save FIGMA_TOKEN with co env set --secret; use a file key from its URL",
    "read <file-key>",
    writes="Read-only in Figma; export writes files on this computer.",
)
shopify_app = group(
    "shopify",
    "Shopify: read products and order status.",
    "save SHOPIFY_URL (https://store.myshopify.com) and SHOPIFY_TOKEN; token needs product/order read scopes",
    "products",
)


DROPBOX_TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"


def _dropbox_app_form(**fields) -> dict:
    return {**fields, "client_id": key("DROPBOX_APP_KEY"), "client_secret": key("DROPBOX_APP_SECRET")}


@dropbox_app.command("connect", epilog="Example: co dropbox connect  |  co dropbox connect <code>")
def connect(code: Optional[str] = typer.Argument(None, help="Code Dropbox shows after you approve; omit to get the link")):
    """Writes a sign-in that renews itself to the encrypted store. Without a code, only prints the approval link."""
    from ....environment import global_config_dir
    from ....secret_store import put

    if not code:
        query = urlencode({"client_id": key("DROPBOX_APP_KEY"), "response_type": "code", "token_access_type": "offline"})
        print(f"Open this, approve, and copy the code Dropbox shows:\nhttps://www.dropbox.com/oauth2/authorize?{query}\n"
              "Next: co dropbox connect <code>")
        return
    form = _dropbox_app_form(grant_type="authorization_code", code=code)
    answer = request(DROPBOX_TOKEN_URL, method="POST", form=form)
    if not answer.get("refresh_token"):
        raise ExperimentError("Dropbox returned no renewable sign-in. Next: co dropbox connect, and use the link it prints")
    put(global_config_dir(), "DROPBOX_REFRESH_TOKEN", answer["refresh_token"])
    print("Dropbox connected; it renews itself from now on. Next: co dropbox list")


def _dropbox(path: str, body: dict):
    """One read. A renewable sign-in wins; without one, DROPBOX_TOKEN is used as it is."""
    from ....environment import load_environment, setting

    load_environment()
    url = "https://api.dropboxapi.com/2/files/" + path
    refresh = setting("DROPBOX_REFRESH_TOKEN")
    if not refresh:
        if not setting("DROPBOX_TOKEN"):
            raise ExperimentError("Dropbox is not connected. Next: co dropbox connect")
        return request(url, token=key("DROPBOX_TOKEN"), method="POST", body=body)
    fetch = lambda: request(  # noqa: E731
        DROPBOX_TOKEN_URL, method="POST", form=_dropbox_app_form(grant_type="refresh_token", refresh_token=refresh))
    return with_cached_token(cache_name("dropbox", refresh), fetch,
                             lambda token: request(url, token=token, method="POST", body=body), retry=True)


@dropbox_app.command("list", epilog='Example: co dropbox list --path "/Reports"')
def folder(
    path: str = typer.Option("", help="Dropbox folder path; empty means root"),
    cursor: Optional[str] = typer.Option(None, help="cursor from a previous response with has_more"),
):
    """Read one folder page; use cursor while has_more is true. Read-only."""
    endpoint = "list_folder/continue" if cursor else "list_folder"
    body = {"cursor": cursor} if cursor else {"path": path, "limit": 100}
    emit(_dropbox(endpoint, body))


@dropbox_app.command("info", epilog='Example: co dropbox info "/Reports/report.pdf"')
def info(path: str = typer.Argument(..., help="Dropbox file path or id: identifier")):
    """Read file/folder metadata; does not download bytes. Read-only."""
    emit(_dropbox("get_metadata", {"path": path}))


@dropbox_app.command("search", epilog='Example: co dropbox search "lease 2026" --path "/Contracts"')
def search(
    words: Optional[str] = typer.Argument(None, help="Words to find; not needed with --cursor"),
    path: Optional[str] = typer.Option(None, help="Search only inside this Dropbox folder"),
    limit: int = typer.Option(20, min=1, max=1000, help="Matches per page"),
    cursor: Optional[str] = typer.Option(None, help="cursor from a previous response with has_more"),
):
    """Find files and folders; use cursor while has_more is true. A new file can take a while to appear. Read-only."""
    if cursor:
        emit(_dropbox("search/continue_v2", {"cursor": cursor}))
        return
    if not words:
        raise ExperimentError('Say what to search for. Next: co dropbox search "<words>"')
    options = {"max_results": limit, **({"path": path} if path else {})}
    emit(_dropbox("search_v2", {"query": words, "options": options}))


@dropbox_app.command("get", epilog='Example: co dropbox get "/Reports/report.pdf" --to Downloads')
def get(
    path: str = typer.Argument(..., help="Dropbox file path or id: identifier"),
    to: str = typer.Option(".", "--to", help="Local folder, or a new file path"),
):
    """Download one file. Writes one local file and never replaces one; changes nothing in Dropbox."""
    found = _dropbox("get_temporary_link", {"path": path})
    target = Path(to).expanduser()
    target = target / Path(found["metadata"]["name"]).name if target.is_dir() else target
    try:
        _download(found["link"], target)
    except OSError as error:   # already there, or a folder that is missing or cannot be written
        raise ExperimentError(f"Nothing was saved: {error.strerror}: {target}\nNext: co dropbox get --help") from None
    emit({"saved": str(target), "bytes": target.stat().st_size})


def _download(link: str, target: Path) -> None:
    """Stream link into a new file. A download cut off part way leaves nothing behind."""
    with target.open("xb") as out:
        try:
            with httpx.stream("GET", link, timeout=60, follow_redirects=True) as response:
                if not response.is_success:
                    # The link opens the file without a sign-in, so it stays out of the message.
                    raise ExperimentError(f"Dropbox did not send the file (HTTP {response.status_code}); "
                                          "nothing was saved. Try again.")
                for chunk in response.iter_bytes():
                    out.write(chunk)
        except BaseException:
            out.close()
            target.unlink(missing_ok=True)
            raise


@figma_app.command("read", epilog="Example: co figma read <file-key> --depth 2")
def file_read(
    file: str = typer.Argument(..., help="File key from the Figma URL"),
    depth: int = typer.Option(2, min=1, max=20, help="Document tree depth; keep output small"),
):
    """Read a Figma file tree to the requested depth. Read-only."""
    emit(
        request(
            f"https://api.figma.com/v1/files/{segment(file)}",
            headers={"X-Figma-Token": key("FIGMA_TOKEN")},
            params={"depth": depth},
        )
    )


@figma_app.command("comments", epilog="Example: co figma comments <file-key>")
def comments(file: str = typer.Argument(..., help="Figma file key")):
    """Read comments on a Figma file. Read-only."""
    emit(
        request(
            f"https://api.figma.com/v1/files/{segment(file)}/comments", headers={"X-Figma-Token": key("FIGMA_TOKEN")}
        )
    )


@figma_app.command("components", epilog="Example: co figma components <file-key>")
def components(file: str = typer.Argument(..., help="Figma file key")):
    """Read published components belonging to a file. Read-only."""
    emit(
        request(
            f"https://api.figma.com/v1/files/{segment(file)}/components", headers={"X-Figma-Token": key("FIGMA_TOKEN")}
        )
    )


Kind = Enum("Kind", {kind: kind for kind in ("png", "jpg", "svg", "pdf")}, type=str)
NODE = re.compile(r"I?\d+:\d+(;\d+:\d+)*")  # 12:34, or I12:34;5:6 for a layer inside an instance


def _file_and_nodes(file: str, nodes: list) -> tuple:
    """(file key, node IDs), each node once. A pasted link brings its own node; its IDs are written 12-34."""
    link = urlparse(file)
    if link.scheme:
        parts = link.path.strip("/").split("/")
        if link.hostname not in ("figma.com", "www.figma.com") or len(parts) < 2:
            raise ExperimentError("That is not a link to a Figma file. Next: in Figma, right-click the frame, then "
                                  "Copy/Paste as > Copy link to selection")
        file = parts[3] if parts[2:3] == ["branch"] and len(parts) > 3 else parts[1]
        nodes = parse_qs(link.query).get("node-id", []) + nodes
    found = list(dict.fromkeys(node.replace("-", ":") for node in nodes))
    wrong = [node for node in found if not NODE.fullmatch(node)]
    if wrong or not found:
        raise ExperimentError((f"{wrong[0]} is not a node ID such as 12:34." if wrong else "Say which frame to export.")
                              + " Next: paste a link with node-id in it, or find IDs with co figma read <file-key>")
    return file, found


def _targets(nodes: list, output: Path, kind: Optional[Kind]) -> tuple:
    """(kind, {node: path}). --output login.png names one file and its kind; anything else is a folder."""
    ending = output.suffix.lower().lstrip(".").replace("jpeg", "jpg")
    if ending not in Kind.__members__ or output.is_dir():
        kind = kind or Kind.png
        return kind, {node: output / f"{node.replace(':', '-')}.{kind.value}" for node in nodes}
    if len(nodes) > 1:
        raise ExperimentError(f"{output} is one file, and there are {len(nodes)} nodes. Next: --output <folder>")
    if kind and kind.value != ending:
        raise ExperimentError(f"--format {kind.value} does not fit {output}. Next: leave --format out, or change the name")
    return Kind[ending], {nodes[0]: output}


def _drawn(file: str, nodes: list, kind: Kind, scale: float) -> dict:
    """{node: link or None}, in one request for all nodes, because Figma counts requests."""
    try:
        answer = request(f"https://api.figma.com/v1/images/{segment(file)}", headers={"X-Figma-Token": key("FIGMA_TOKEN")},
                         params={"ids": ",".join(nodes), "format": kind.value, "scale": scale}, timeout=120)
    except ExperimentError as error:
        if error.status != 429:
            raise
        said = str(error).partition("\nNext:")[0]
        raise ExperimentError(f"{said} Figma gives View and Collab seats 20 of these requests a month, and Dev and Full "
                              "seats 10 to 20 a minute. Next: wait as long as it says, then name all nodes in one "
                              "command, which counts once", status=429) from None
    return answer.get("images") or {}


def _keep(node: str, link: str, path: Path) -> bool:
    """Save one image. When that fails, print the link, so the request that made it is not wasted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        download(link, path, "Figma", "fetch the link yourself")
    except ExperimentError as error:
        emit({"node": node, "link": link, "problem": str(error)})
        return False
    emit({"node": node, "saved": str(path), "bytes": path.stat().st_size})
    return True


@figma_app.command("export", epilog='Example: co figma export "https://www.figma.com/design/<file-key>/App?node-id=12-34" --output login.png')
def export(
    file: str = typer.Argument(..., help="A Figma link, or the file key from it"),
    nodes: Optional[List[str]] = typer.Argument(None, help="Node IDs such as 12:34; a link with node-id needs none"),
    kind: Optional[Kind] = typer.Option(None, "--format", help="Left out: from the --output name, else png"),
    scale: float = typer.Option(1, min=0.01, max=4, help="2 gives twice the pixels"),
    output: Path = typer.Option(Path("."), "--output", "-o", help="A file for one node, or a folder"),
    yes: bool = typer.Option(False, help="Replace files that are already there"),
):
    """Save frames, icons or other layers as images and print their paths. Read-only in Figma; a file already here is kept unless --yes."""
    file, wanted = _file_and_nodes(file, nodes or [])
    kind, targets = _targets(wanted, output.expanduser(), kind)
    there = [str(path) for path in targets.values() if path.exists()]
    if there and not yes:
        raise ExperimentError(f"{', '.join(there)} already here, so Figma was not asked. Next: add --yes to replace, or "
                              "choose another --output")
    links = _drawn(file, wanted, kind, scale)
    drawn = [node for node in wanted if links.get(node)]
    lost = [node for node in drawn if not _keep(node, links[node], targets[node])]
    if missing := [node for node in wanted if node not in drawn]:
        raise ExperimentError(f"Figma could not draw {', '.join(missing)}: no such node, or it is hidden or empty. "
                              "Next: check the ID with co figma read <file-key>, and that the layer is visible")
    if lost:
        raise ExperimentError(f"Figma drew {', '.join(lost)}, but the download failed. Next: fetch the links above, "
                              "which work for 30 days; asking Figma again uses another request")


def shopify(query: str, variables: dict):
    result = request(
        hosted("SHOPIFY_URL", "myshopify.com") + "/admin/api/2026-07/graphql.json",
        headers={"X-Shopify-Access-Token": key("SHOPIFY_TOKEN")},
        method="POST",
        body={"query": query, "variables": variables},
    )
    if result.get("errors"):
        raise ExperimentError("Shopify rejected the GraphQL query. Check app scopes and API access.")
    return result


@shopify_app.command("products", epilog="Example: co shopify products --limit 10")
def products(
    limit: int = typer.Option(20, min=1, max=100, help="Page size"),
    after: Optional[str] = typer.Option(None, help="pageInfo.endCursor when hasNextPage is true"),
):
    """Read product IDs, titles and status with cursor paging. Read-only."""
    query = """query($first: Int!, $after: String) { products(first: $first, after: $after) {
      nodes { id title handle status } pageInfo { hasNextPage endCursor } } }"""
    emit(shopify(query, {"first": limit, "after": after}))


@shopify_app.command("orders", epilog="Example: co shopify orders --limit 10")
def orders(
    limit: int = typer.Option(20, min=1, max=100, help="Page size"),
    after: Optional[str] = typer.Option(None, help="pageInfo.endCursor when hasNextPage is true"),
):
    """Read recent order IDs and fulfilment/financial status, subject to app access. Read-only."""
    query = """query($first: Int!, $after: String) { orders(first: $first, after: $after) {
      nodes { id name displayFinancialStatus displayFulfillmentStatus }
      pageInfo { hasNextPage endCursor } } }"""
    emit(shopify(query, {"first": limit, "after": after}))
