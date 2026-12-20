"""Google Contacts through the People API: list, search (saved, then people you wrote to), add without duplicates (#813)."""

import os
from unittest.mock import MagicMock, patch

import pytest

from connectonion.useful_tools.google_contacts import GoogleContacts

BASE = {"GOOGLE_ACCESS_TOKEN": "test-token", "GOOGLE_REFRESH_TOKEN": "test-refresh"}


def person(resource, name, email):
    return {"resourceName": resource, "names": [{"displayName": name}], "emailAddresses": [{"value": email}]}


SAVED = [person("people/c1", "Nadia Marsh", "marsh@example.com"),
         person("people/c2", "Sam Lee", "sam@example.com")]
OTHER = [person("otherContacts/c9", "Samira Khan", "samira@example.com"),
         person("otherContacts/c8", "Sam Lee", "SAM@example.com")]


def contacts(scopes="gmail.readonly,contacts,contacts.other.readonly", saved=SAVED, other=OTHER, pages=False):
    with patch.dict(os.environ, {**BASE, "GOOGLE_SCOPES": scopes}, clear=False):
        tool = GoogleContacts()
    people = MagicMock()
    tool._people_service = people
    connections = people.people.return_value.connections.return_value
    if pages:
        connections.list.return_value.execute.side_effect = [
            {"connections": saved[:1], "nextPageToken": "next"}, {"connections": saved[1:]}]
    else:
        connections.list.return_value.execute.return_value = {"connections": saved}
    people.otherContacts.return_value.list.return_value.execute.return_value = {"otherContacts": other}
    return tool, people


def test_list_returns_saved_contacts_across_pages_up_to_the_limit():
    tool, people = contacts(pages=True)
    assert tool.list_contacts(max_results=5) == [
        {"id": "people/c1", "name": "Nadia Marsh", "email": "marsh@example.com", "source": "saved"},
        {"id": "people/c2", "name": "Sam Lee", "email": "sam@example.com", "source": "saved"}]
    people.otherContacts.assert_not_called()
    first_only, _ = contacts(pages=True)
    assert [c["id"] for c in first_only.list_contacts(max_results=1)] == ["people/c1"]


def test_search_reads_saved_then_people_you_wrote_to_and_shows_an_address_once():
    tool, _ = contacts()
    found = tool.search_contacts("sam")
    assert [(c["email"], c["source"]) for c in found] == [("sam@example.com", "saved"),
                                                          ("samira@example.com", "other")]


def test_search_skips_other_contacts_without_that_permission():
    tool, people = contacts(scopes="contacts.readonly")
    assert [c["email"] for c in tool.search_contacts("SAM")] == ["sam@example.com"]
    people.otherContacts.assert_not_called()


def test_an_empty_query_reads_nothing():
    tool, people = contacts()
    assert tool.search_contacts("  ") == []
    people.people.assert_not_called()


def test_add_creates_a_contact():
    tool, people = contacts()
    create = people.people.return_value.createContact
    create.return_value.execute.return_value = person("people/c3", "Ada Wong", "ada@example.com")
    added = tool.add_contact("Ada Wong", "ada@example.com")
    assert added == {"id": "people/c3", "name": "Ada Wong", "email": "ada@example.com",
                     "source": "saved", "created": True}
    assert create.call_args.kwargs["body"] == {"names": [{"unstructuredName": "Ada Wong"}],
                                               "emailAddresses": [{"value": "ada@example.com"}]}


def test_add_leaves_an_address_already_saved_as_it_is():
    tool, people = contacts()
    added = tool.add_contact("Nadia", "MARSH@example.com")
    assert added["created"] is False and added["id"] == "people/c1"
    people.people.return_value.createContact.assert_not_called()


def test_adding_needs_the_write_permission():
    tool, people = contacts(scopes="contacts.readonly")
    with pytest.raises(ValueError, match="contacts"):
        tool.add_contact("Ada", "ada@example.com")
    people.people.assert_not_called()


def test_reading_without_a_contacts_permission_names_the_reconnect_command():
    tool, _ = contacts(scopes="gmail.readonly")
    with pytest.raises(ValueError, match="co auth google"):
        tool.list_contacts()
