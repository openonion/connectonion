"""Provider-safe recovery for the Gmail and Drive command surfaces."""

from functools import wraps
import json

import typer
from rich.console import Console


_LIMIT = "Google says this account reached a limit on requests or sent mail. Wait a while, then try again."
_SWITCHED_OFF = "This Google service is switched off for the project co signs in with. Signing in again does not change that."
_NOT_YOURS = "This Google account may not open or change that item. Ask the owner of the item for access."
# Google also answers 403 when signing in again would not help; its code says which.
_REFUSALS = {
    "rateLimitExceeded": _LIMIT, "userRateLimitExceeded": _LIMIT, "dailyLimitExceeded": _LIMIT,
    "quotaExceeded": _LIMIT, "RATE_LIMIT_EXCEEDED": _LIMIT, "RESOURCE_EXHAUSTED": _LIMIT,
    "storageQuotaExceeded": "The Google storage of this account is full. Free some space, then try again.",
    "accessNotConfigured": _SWITCHED_OFF, "SERVICE_DISABLED": _SWITCHED_OFF,
    "insufficientFilePermissions": _NOT_YOURS, "forbidden": _NOT_YOURS, "PERMISSION_DENIED": _NOT_YOURS,
    # Drive's answer to `share --no-notify` for an address without a Google account.
    "invalidSharingRequest": "Google did not share it with that address. An address without a Google account "
                             "needs the sharing email: leave out --no-notify.",
    "notFound": "Google has no such item, or this account may not see it.",
}


def google_refusal(exc) -> str | None:
    """Our sentence for the code in Google's answer; None for one we have no words for.

    Only the code is read. The rest of the answer can quote a mail or a token and is never shown.
    """
    try:
        error = json.loads(exc.content)["error"]
        rows = [*error.get("details", []), *error.get("errors", [])]
        code = next((row["reason"] for row in rows if "reason" in row), error.get("status"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return _REFUSALS.get(code)


def _raised_here(exc) -> bool:
    """True when co's own code raised this. A library's message can hold a mail's text or a token."""
    tb = exc.__traceback__
    while tb.tb_next:
        tb = tb.tb_next
    return tb.tb_frame.f_globals["__name__"].startswith("connectonion.") and not isinstance(exc, UnicodeError)


def google_errors(next_command: str):
    """Keep provider bodies out of errors and name one concrete recovery step.

    Write commands use an inspection command: a lost response does not prove
    that the provider rejected the write, so blindly retrying can duplicate it.
    """
    def decorate(handler):
        @wraps(handler)
        def guarded(*args, **kwargs):
            from googleapiclient.errors import HttpError
            from google.auth.exceptions import GoogleAuthError
            from httplib2 import HttpLib2Error
            from requests import RequestException

            from ...provider_credentials import ProviderCredentialError
            from ...credentials import AmbientCredentialError
            from .gmail_listings import ListingError
            from .gmail_draft_review import DraftReviewError

            from ...useful_tools.gmail_draft_mime import DraftFormatError
            recovery = next_command
            try:
                return handler(*args, **kwargs)
            except ProviderCredentialError as exc:
                cause = str(exc).split("\nNext:", 1)[0]
                recovery = exc.next_command
            except AmbientCredentialError as exc:
                cause = str(exc)
                recovery = "co auth"
            except ListingError as exc:
                cause = str(exc)
            except DraftReviewError as exc:
                cause = str(exc)
                recovery = exc.next_command or 'co gmail draft list'
            except DraftFormatError as exc:
                cause = str(exc)
                recovery = 'co gmail draft list'
            except json.JSONDecodeError:
                cause = "Saved listing numbers are unreadable; refresh the listing."
            except HttpError as exc:
                status = getattr(exc.resp, "status", None)
                cause = google_refusal(exc)
                if not cause:
                    cause = f"Google request failed (HTTP {status}). Inspect state before retrying a write."
                    if status in (401, 403):
                        recovery = "co auth google"
            except GoogleAuthError:
                cause = "Google authorization failed."
                recovery = "co auth google"
            except (RequestException, HttpLib2Error, OSError):
                cause = "Local I/O or Google connection failed. A write may have completed; inspect state before retrying."
            except ValueError as exc:
                cause = (_raised_here(exc) and str(exc)) or "Invalid input or unsupported file. Check the command arguments."
            from ...environment import selected_command
            recovery = selected_command(recovery)
            # stderr, so `co gsheet read … > rows.jsonl` does not put the failure in the file.
            Console(stderr=True).print(f"Error: {cause}\nNext: {recovery}", markup=False, highlight=False, soft_wrap=True)
            raise typer.Exit(1)
        return guarded
    return decorate
