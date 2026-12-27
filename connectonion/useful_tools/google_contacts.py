"""
Purpose: List, search and add Google Contacts through the People API, the Gmail counterpart of co outlook contact (#813)
LLM-Note:
  Dependencies: imports from [googleapiclient.discovery, useful_tools/gdrive.py, provider_credentials.py] | imported by [cli/commands/google_contacts_commands.py] | tested by [tests/unit/test_google_contacts.py]
  Data flow: the selected Google record → refreshed credentials (GDrive's refresh path) → people.connections.list / otherContacts.list / people.createContact → dicts {id, name, email, source}
  State/Effects: list() and search() only read; add() creates one saved contact, and returns the existing one instead when that address is already saved
  Integration: same Google sign-in as co gmail; list and search need contacts or contacts.readonly, add needs contacts; search also reads "other contacts" (people the owner wrote to) when contacts.other.readonly was granted
  Errors: ValueError naming the missing scope and the reconnect command; HttpError from the People API propagates to the CLI's google_errors

Most people keep few saved contacts, but Gmail remembers everyone they wrote
to as an "other contact" (on one real account: 0 saved, 385 other, #1867).
So search looks in both when it may, and says which one a row came from.
"""

from googleapiclient.discovery import build

from ..provider_credentials import resolve_provider_credentials
from .gdrive import GDrive

READ_SCOPES = {"contacts", "contacts.readonly"}
WRITE_SCOPE = "contacts"
OTHER_SCOPE = "contacts.other.readonly"
PERSON_FIELDS = "names,emailAddresses"
PAGE_SIZE = 1000


def _contact(person: dict, source: str) -> dict:
    name = ((person.get("names") or [{}])[0].get("displayName") or "").strip()
    email = ((person.get("emailAddresses") or [{}])[0].get("value") or "").strip()
    return {"id": person.get("resourceName", ""), "name": name, "email": email, "source": source}


class GoogleContacts(GDrive):
    """Google Contacts through the same sign-in as Gmail. Drive is not needed."""

    def __init__(self):
        self._credentials = resolve_provider_credentials("google")
        if not self._credentials.scopes:
            self._credentials.require_configured()
        self._service = None
        self._people_service = None

    def _require(self, needed: set[str], what: str) -> None:
        scopes = self._credentials.scopes
        if scopes and not scopes.intersection(needed):
            raise ValueError(
                f"Google Contacts permission missing: {what} needs {' or '.join(sorted(needed))}. "
                f"Reconnect Google to grant it. Next: {self._credentials.auth_command}"
            )

    def _may_read_other(self) -> bool:
        scopes = self._credentials.scopes
        # An unknown scope set (an old record without SCOPES) is tried; a
        # refusal there is the provider's answer, not a crash.
        return not scopes or OTHER_SCOPE in scopes

    def _people(self):
        if self._people_service is None:
            self._get_service()
            self._people_service = build("people", "v1", credentials=self._google_credentials,
                                         cache_discovery=False)
        return self._people_service

    def _saved(self):
        token = None
        while True:
            page = self._people().people().connections().list(
                resourceName="people/me", personFields=PERSON_FIELDS, pageSize=PAGE_SIZE,
                sortOrder="FIRST_NAME_ASCENDING", pageToken=token).execute()
            for person in page.get("connections", []):
                yield _contact(person, "saved")
            token = page.get("nextPageToken")
            if not token:
                return

    def _other(self):
        token = None
        while True:
            page = self._people().otherContacts().list(
                readMask=PERSON_FIELDS, pageSize=PAGE_SIZE, pageToken=token).execute()
            for person in page.get("otherContacts", []):
                yield _contact(person, "other")
            token = page.get("nextPageToken")
            if not token:
                return

    def list_contacts(self, max_results: int = 25) -> list:
        """List saved Google contacts as dicts with id, name, email and source. Read-only."""
        self._require(READ_SCOPES, "listing contacts")
        contacts = []
        if max_results < 1:
            return contacts
        for contact in self._saved():
            contacts.append(contact)
            if len(contacts) >= max_results:
                break
        return contacts

    def search_contacts(self, query: str, max_results: int = 25) -> list:
        """Find Google contacts whose name or email contains query, case-insensitively. Read-only.

        Saved contacts come first, then "other contacts" (people you wrote to)
        when that permission was granted. One address appears once.
        """
        self._require(READ_SCOPES, "searching contacts")
        needle = query.strip().casefold()
        if not needle or max_results < 1:
            return []
        sources = [self._saved()]
        if self._may_read_other():
            sources.append(self._other())
        matches, seen = [], set()
        for source in sources:
            for contact in source:
                key = contact["email"].casefold() or contact["id"]
                if key in seen or needle not in f"{contact['name']} {contact['email']}".casefold():
                    continue
                seen.add(key)
                matches.append(contact)
                if len(matches) >= max_results:
                    return matches
        return matches

    def find_saved(self, email: str) -> dict | None:
        """The saved contact with exactly this email address, or None. Read-only."""
        wanted = email.strip().casefold()
        for contact in self._saved():
            if contact["email"].casefold() == wanted:
                return contact
        return None

    def add_contact(self, name: str, email: str) -> dict:
        """Save a Google contact with a name and email address.

        When that address is already a saved contact, nothing is written and
        the existing contact is returned with created=False, so a repeated
        call never makes a duplicate.
        """
        self._require({WRITE_SCOPE}, "adding a contact")
        existing = self.find_saved(email)
        if existing:
            return {**existing, "created": False}
        body = {"names": [{"unstructuredName": name}], "emailAddresses": [{"value": email}]}
        person = self._people().people().createContact(body=body, personFields=PERSON_FIELDS).execute()
        return {**_contact(person, "saved"), "created": True}
