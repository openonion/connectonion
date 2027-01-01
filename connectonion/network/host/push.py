"""
Purpose: Wake the owner's phone when an agent has a question
LLM-Note:
  Dependencies: imports from [httpx, time, address, backend.backend_url] | imported by [network/host/server.py, network/host/owner_question.py] | tested by [tests/unit/test_phone_approvals.py, tests/unit/test_owner_question.py]
  Data flow: wake(identity, targets) → POST /api/v1/auth → POST /api/v1/push {platform, token} for each phone → OpenOnion hands it to Apple or Google → the addresses that are gone (410)
  State/Effects: network only; nothing is stored and nothing is retried
  Security: the message carries no question, agent, name or id. The phone shows a fixed line and fetches the question itself over the sealed connection
  Errors: a failed wake is told to the caller's `tell` and dropped: the question stays open and shows as soon as the app is opened
"""

import time

from rich.console import Console

console = Console()


def _on_screen(error: Exception) -> None:
    console.print(f"[yellow]Could not wake the phone:[/yellow] {type(error).__name__}. "
                  "The question is still open in the app.")


def wake(identity: dict, targets: list[dict], tell=_on_screen) -> list[dict]:
    """Wake each phone, and return the addresses that no longer lead to one.

    `tell` hears of a phone that couldn't be woken. The Host has a screen that a person looks at.
    """
    import httpx

    from ... import address
    from ...backend import backend_url

    gone, failed = [], None
    stamp = f"ConnectOnion-Auth-{identity['address']}-{int(time.time())}"
    try:
        with httpx.Client(base_url=backend_url(), timeout=10) as client:
            signed_in = client.post("/api/v1/auth", json={
                "public_key": identity["address"], "message": stamp,
                "signature": address.sign(identity, stamp.encode()).hex()})
            signed_in.raise_for_status()
            headers = {"Authorization": f"Bearer {signed_in.json()['token']}"}
            for target in targets:
                # One phone that can't be reached must not keep the others asleep.
                try:
                    answer = client.post("/api/v1/push", json=target, headers=headers)
                    if answer.status_code == 410:
                        gone.append(target)
                    else:
                        answer.raise_for_status()
                except httpx.HTTPError as error:
                    failed = error
    except (httpx.HTTPError, KeyError, ValueError) as error:
        failed = error
    if failed:
        tell(failed)
    return gone
