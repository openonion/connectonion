"""
LLM-Note: Image result formatter plugin.

Purpose: Remove raw base64 image payloads from the tool message, add a
multimodal image message so the LLM can see the image, and send image results to
frontend IO when available. Image bytes are uploaded to oo-api (content-addressed
GCS) and referenced by URL, so screenshots never bloat the replayed message
history. Requires OPENONION_API_KEY (set up by `co init`).

Data flow: after_tools event -> scan successful tool_result trace entries ->
detect image data URL or raw base64 -> upload to oo-api -> replace the matching
tool message with a short placeholder -> insert a user message containing
image_url -> shorten the trace result.

State/Effects: mutates agent.current_session["messages"] and trace entries;
optionally calls agent.io.send_image(image_url). Non-image tool results are ignored.

Test coverage: tests/unit/test_image_result_formatter.py and
tests/e2e/test_image_formatter_plugin.py.
"""

import base64
import binascii
import os
import re
from typing import TYPE_CHECKING

import requests

from ..backend import backend_url
from ..core.events import after_tools
from ..credentials import require_ambient_api_key

if TYPE_CHECKING:
    from ..core.agent import Agent


def _is_base64_image(text: str) -> tuple[bool, str, str]:
    """
    Check if text contains base64 image data.

    Returns:
        (is_image, mime_type, base64_data)
    """
    if not isinstance(text, str):
        return False, "", ""

    # Check for data URL format: data:image/png;base64,iVBORw0KGgo...
    data_url_pattern = r'data:image/(png|jpeg|jpg|gif|webp);base64,([A-Za-z0-9+/=]+)'
    for match in re.finditer(data_url_pattern, text):
        image_type = match.group(1)
        base64_data = match.group(2)
        mime_type = f"image/{image_type}"
        if _decode_complete_image(base64_data, mime_type) is not None:
            return True, mime_type, base64_data

    # Check if entire result is base64 (common for screenshot tools)
    # Base64 strings are typically long and contain only valid base64 characters
    if len(text) > 32 and re.fullmatch(r'[A-Za-z0-9+/=\s]+', text):
        # Likely a base64 image, default to PNG
        base64_data = "".join(text.split())
        if _decode_complete_image(base64_data, "image/png") is not None:
            return True, "image/png", base64_data

    return _image_from_path(text)


def _decode_complete_image(base64_data: str, mime_type: str) -> bytes | None:
    """Decode only a complete image, not a base64-looking text fragment."""
    try:
        image = base64.b64decode(base64_data, validate=True)
    except (binascii.Error, ValueError):
        return None

    if mime_type == "image/png":
        complete = image.startswith(b"\x89PNG\r\n\x1a\n") and image.endswith(
            b"IEND\xaeB`\x82"
        )
    elif mime_type in {"image/jpeg", "image/jpg"}:
        complete = image.startswith(b"\xff\xd8\xff") and image.endswith(b"\xff\xd9")
    elif mime_type == "image/gif":
        complete = image.startswith((b"GIF87a", b"GIF89a")) and image.endswith(b";")
    elif mime_type == "image/webp":
        complete = (
            len(image) >= 12
            and image.startswith(b"RIFF")
            and image[8:12] == b"WEBP"
            and int.from_bytes(image[4:8], "little") + 8 == len(image)
        )
    else:
        complete = False
    return image if complete else None


# `co browser take_screenshot` deliberately returns a path rather than base64 —
# the daemon strips the payload so the CLI stays readable. Agents driving the
# browser through the CLI would otherwise be blind to their own screenshots,
# and the user would never see them either.
# Anchored to the daemon's exact output, not "any image path anywhere". A loose
# scan turned `ls` and `git status` output into screenshots whenever the listing
# happened to name a real .png — uploading unrelated user files and replacing
# the tool result with an image placeholder.
_PATH_PATTERN = re.compile(
    r'^\s*(?:screenshot\s+)?saved to:\s*([^\n]+?\.(?:png|jpe?g|gif|webp))\s*$',
    re.IGNORECASE,
)
_MAX_IMAGE_BYTES = 20 * 1024 * 1024
_EXT_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
             "gif": "image/gif", "webp": "image/webp"}


def _image_from_path(text: str) -> tuple[bool, str, str]:
    """Read an image file named in tool output, e.g. 'Screenshot saved to: a.png'."""
    match = _PATH_PATTERN.match(text)
    if not match:
        return False, "", ""

    path = os.path.expanduser(match.group(1).strip())
    if not os.path.isfile(path):
        return False, "", ""

    # A screenshot is well under this; anything larger is not one, and
    # base64-ing it would balloon the request.
    if os.path.getsize(path) > _MAX_IMAGE_BYTES:
        return False, "", ""

    ext = path.rsplit(".", 1)[-1].lower()
    with open(path, "rb") as f:
        return True, _EXT_MIME[ext], base64.b64encode(f.read()).decode()


def _format_image_result(agent: 'Agent') -> None:
    """Replace image tool result text with a multimodal image message."""
    trace = agent.current_session.get('trace', [])
    messages = agent.current_session['messages']

    for trace_entry in trace:
        if trace_entry.get('type') != 'tool_result' or trace_entry.get('status') != 'success':
            continue

        tool_call_id = trace_entry.get('tool_id')
        result = trace_entry.get('result')
        tool_name = trace_entry.get('name', 'unknown')

        is_image, mime_type, base64_data = _is_base64_image(result)
        if not is_image:
            continue

        image_url = _upload_to_oo_api(base64_data, mime_type)
        # Newest match, not first: providers that reuse or omit call ids
        # (co/gemini sent the same id every turn) made the first match an old
        # tool message, so a screenshot rewrote history mid-session and the
        # provider's prompt cache was rebuilt from that point (#1322).
        tool_message_index = next(
            i for i in range(len(messages) - 1, -1, -1)
            if messages[i].get('role') == 'tool' and messages[i].get('tool_call_id') == tool_call_id
        )

        if image_url is None:
            # The words stay, a file's path among them; raw base64 never does. Written to the trace too, so
            # the next step does not send the same image again.
            kept = "" if base64_data in "".join(result.split()) else f"{result.strip()}\n"
            note = f"{kept}{NOT_SHOWN}"
            messages[tool_message_index]['content'] = trace_entry['result'] = note
            agent.logger.print(f"[yellow]{NOT_SHOWN}[/yellow]")
            continue

        messages[tool_message_index]['content'] = "Tool returned an image (provided below)"
        messages.insert(tool_message_index + 1, {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Here is the image from '{tool_name}':"
                },
                {
                    "type": "image_url",
                    "image_url": {"url": image_url}
                }
            ]
        })

        if agent.io:
            agent.io.send_image(image_url)

        trace_entry['result'] = f"Tool '{tool_name}' returned image ({mime_type})"
        agent.logger.print(f"[dim]Formatted '{tool_name}' result as image[/dim]")


NOT_SHOWN = "The image is not shown: this account has used its image upload quota. Continue without images."


def _upload_to_oo_api(base64_data: str, mime_type: str) -> str | None:
    """Upload image bytes to oo-api and return the stable /img URL, or None once the account's upload quota is used.

    oo-api stores the image in content-addressed GCS and materializes it per
    provider at call time (e.g. inlines it for Gemini, which can't fetch URLs).
    Keeping only a ~70-byte URL in the message history stops screenshots from
    bloating the replayed context.

    Fails loudly on upload error: silently reverting to base64 would hide a
    broken image pipeline while re-inflating the context. A used quota (429) is
    not that: raising there ended every run that took a screenshot (oo-api#192).
    """
    base = backend_url()
    token = require_ambient_api_key()
    resp = requests.post(
        f"{base}/api/v1/images",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("screenshot", base64.b64decode(base64_data, validate=True), mime_type)},
        timeout=30,
    )
    if resp.status_code == 429:
        return None
    resp.raise_for_status()
    return resp.json()["url"]


# Plugin is an event list
# Uses after_tools because message modification can only happen after all tools finish
image_result_formatter = [after_tools(_format_image_result)]
