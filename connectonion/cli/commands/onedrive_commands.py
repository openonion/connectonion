"""
Purpose: `co onedrive` — list, download and upload files in a OneDrive/SharePoint folder shared by link (#3679)
LLM-Note:
  Dependencies: imports from [rich, useful_tools/onedrive.OneDrive, microsoft_errors, command_tips.print_tip] | imported by [cli/main.py] | tested by [tests/unit/test_onedrive.py]
  Data flow: each handler builds OneDrive() from the `co auth microsoft` sign-in → one share-link call → prints the result and names the next command
  State/Effects: put adds one file to the shared folder (never replaces without --replace); get writes one local file (never overwrites); ls only reads
  Errors: microsoft_errors prints the cause and a Next command on stderr, exit 1
"""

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


@microsoft_errors("co onedrive ls <share-link>")
def handle_onedrive_ls(link: str) -> None:
    from ...useful_tools.onedrive import OneDrive
    items = OneDrive().list_shared(link)
    if not items:
        console.print("The shared folder is empty.", markup=False)
    for item in items:
        kind = "folder" if "folder" in item else _size(item.get("size"))
        # Plain print, not console.print: Rich expands \t into spaces and wraps a long name.
        print(f"{item.get('name', '')}\t{kind}\t{(item.get('lastModifiedDateTime') or '')[:16]}")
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
