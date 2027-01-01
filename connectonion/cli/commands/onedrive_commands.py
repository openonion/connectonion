"""
Purpose: `co onedrive` — your own OneDrive by path, and a OneDrive/SharePoint folder shared by link (#3679)
LLM-Note:
  Dependencies: imports from [json, shlex, sys, rich, useful_tools/onedrive.OneDrive, microsoft_errors, command_tips.print_tip] | imported by [cli/main.py] | tested by [tests/unit/test_onedrive.py, tests/unit/test_onedrive_own_files.py]
  Data flow: each handler builds OneDrive() from the `co auth microsoft` sign-in → one call, on a share link or (handle_onedrive_own_*, mkdir, mv, rm, search) a path in the owner's drive → prints the result and names the next command
  State/Effects: put adds one file (never replaces without --replace); get writes one local file (never overwrites); mkdir, mv and rm change the owner's drive, rm to its recycle bin; ls and search only read
  Errors: microsoft_errors prints the cause and a Next command on stderr, exit 1
"""

import json
import sys
from shlex import quote

from rich.console import Console

from .command_tips import print_tip
from .microsoft_errors import microsoft_errors

console = Console()


def _size(count) -> str:
    if not isinstance(count, int):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024


def _print_rows(items: list) -> None:
    for item in items:
        kind = "folder" if item["type"] == "folder" else _size(item["size"])
        # Plain print, not console.print: Rich expands \t into spaces and wraps a long name.
        print(f"{item.get('path') or item['name']}\t{kind}\t{(item['modified'] or '')[:16]}")


def _print_json(items: list) -> None:
    """One object per line, as `co gdrive list --json` prints."""
    for item in items:
        print(json.dumps(item, ensure_ascii=False))
    print(f"{len(items)} item(s)", file=sys.stderr)


@microsoft_errors("co onedrive ls <share-link>")
def handle_onedrive_ls(link: str, as_json: bool = False) -> None:
    from ...useful_tools.onedrive import OneDrive, file_dict
    items = [file_dict(item) for item in OneDrive().list_shared(link)]
    if as_json:
        return _print_json(items)
    if not items:
        console.print("The shared folder is empty.", markup=False)
    _print_rows(items)
    print_tip("Download one: co onedrive get <share-link> <name>  ·  Add a file: co onedrive put <file> --to <share-link>")


@microsoft_errors("co onedrive ls <share-link>")
def handle_onedrive_get(link: str, name: str = "", to: str = ".") -> None:
    from ...useful_tools.onedrive import OneDrive
    saved = OneDrive().download_shared(link, name, to)
    console.print(f"✓ Saved {saved}", markup=False, highlight=False, soft_wrap=True)
    print_tip("Send a file back: co onedrive put <file> --to <share-link>")


@microsoft_errors("co onedrive ls <share-link>")
def handle_onedrive_put(path: str, link: str, replace: bool = False) -> None:
    from ...useful_tools.onedrive import OneDrive
    item = OneDrive().upload_to_shared(path, link, replace=replace)
    console.print(f"✓ Uploaded {item.get('name', path)} ({_size(item.get('size'))}) into the shared folder",
                  markup=False, highlight=False)
    if item.get("webUrl"):
        console.print(f"  {item['webUrl']}", markup=False, highlight=False, soft_wrap=True)
    print_tip("Check the folder: co onedrive ls <share-link>")


def _place(path: str) -> str:
    """The folder an item is in, as the next command would name it."""
    return quote(path.rpartition("/")[0] or "/")


@microsoft_errors("co onedrive ls")
def handle_onedrive_own_ls(path: str = "/", as_json: bool = False) -> None:
    from ...useful_tools.onedrive import OneDrive
    items = OneDrive().list_onedrive(path)
    if as_json:
        return _print_json(items)
    if not items:
        console.print("This folder is empty.", markup=False)
    _print_rows(items)
    print_tip("Download one: co onedrive get <path>  ·  Open a folder: co onedrive ls <path>")


@microsoft_errors("co onedrive ls")
def handle_onedrive_search(words: str, last: int = 20, as_json: bool = False) -> None:
    from ...useful_tools.onedrive import OneDrive
    items = OneDrive().search_onedrive(words, last=last)
    if as_json:
        return _print_json(items)
    if not items:
        console.print(f"Nothing in your OneDrive matches {words}", markup=False, highlight=False)
        return print_tip("Look through the folders: co onedrive ls")
    _print_rows(items)
    print_tip("Download one: co onedrive get <path>")


@microsoft_errors("co onedrive ls")
def handle_onedrive_own_get(path: str, to: str = ".") -> None:
    from ...useful_tools.onedrive import OneDrive
    saved = OneDrive().download_from_onedrive(path, to)
    console.print(f"✓ Saved {saved}", markup=False, highlight=False, soft_wrap=True)
    print_tip("Send a file back: co onedrive put <file> --in <folder>")


@microsoft_errors("co onedrive ls")
def handle_onedrive_own_put(path: str, folder: str, replace: bool = False) -> None:
    from ...useful_tools.onedrive import OneDrive
    item = OneDrive().upload_to_onedrive(path, folder, replace=replace)
    console.print(f"✓ Uploaded {item['path']} ({_size(item['size'])})", markup=False, highlight=False, soft_wrap=True)
    if item["link"]:
        console.print(f"  {item['link']}", markup=False, highlight=False, soft_wrap=True)
    print_tip(f"Check the folder: co onedrive ls {_place(item['path'])}")


@microsoft_errors("co onedrive ls")
def handle_onedrive_mkdir(path: str) -> None:
    from ...useful_tools.onedrive import OneDrive
    made = OneDrive().make_onedrive_folder(path)
    print(f"created {made['path']}")
    print_tip(f"Put a file in it: co onedrive put <file> --in {quote(made['path'])}")


@microsoft_errors("co onedrive ls")
def handle_onedrive_mv(path: str, folder: str | None = None, name: str | None = None) -> None:
    from ...useful_tools.onedrive import OneDrive
    moved = OneDrive().move_in_onedrive(path, folder=folder, name=name)
    print(f"{'moved' if folder else 'renamed'} {path} to {moved['path']}")
    print_tip(f"See it there: co onedrive ls {_place(moved['path'])}")


@microsoft_errors("co onedrive ls")
def handle_onedrive_rm(path: str) -> None:
    from ...useful_tools.onedrive import OneDrive
    gone = OneDrive().trash_in_onedrive(path)
    print(f"moved {gone} to your OneDrive's recycle bin; restore it on onedrive.com if that was wrong")
    print_tip(f"Show what is left: co onedrive ls {_place(gone)}")
