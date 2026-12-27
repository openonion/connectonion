"""co gdrive: checksums, full listings, verify, share and access (#3574, #3735)."""

import hashlib
import os
from unittest.mock import MagicMock, patch

import pytest

from connectonion.useful_tools import gdrive
from tests.unit.test_gdrive import ENV, drive_with_service, file_resource


def listing(*pages):
    service = MagicMock()
    service.files.return_value.list.return_value.execute.side_effect = list(pages)
    return service


def test_checksums_and_ownership_ride_along_when_drive_sends_them():
    service = listing({"files": [file_resource(md5Checksum="abc", sha256Checksum="def", ownedByMe=False)]})
    with patch.dict(os.environ, ENV, clear=False):
        item = drive_with_service(service).list_files()[0]
    assert (item["md5"], item["sha256"], item["owned_by_me"]) == ("abc", "def", False)
    assert "md5Checksum" in service.files.return_value.list.call_args.kwargs["fields"]


def test_all_pages_to_the_end_with_filters():
    service = listing({"files": [file_resource(id="a")], "nextPageToken": "p2"},
                      {"files": [file_resource(id="b")]})
    with patch.dict(os.environ, ENV, clear=False):
        files = drive_with_service(service).list_files(last=None, kind="video", folder="Folder_1", mine=True)
    assert [f["id"] for f in files] == ["a", "b"]
    query = service.files.return_value.list.call_args.kwargs["q"]
    assert query == ("trashed = false and mimeType contains 'video/' and 'Folder_1' in parents "
                     "and 'me' in owners")


def test_a_folder_id_cannot_break_out_of_the_query():
    with pytest.raises(ValueError):
        gdrive._query(folder="x' or name contains '")


def test_verify_tells_a_backup_from_a_shared_copy_and_a_different_file(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"footage")
    md5 = hashlib.md5(b"footage").hexdigest()
    other = tmp_path / "other.mp4"
    other.write_bytes(b"other")
    gone = tmp_path / "gone.mp4"
    gone.write_bytes(b"gone")

    answers = {
        "clip.mp4": [file_resource(id="shared", name="clip.mp4", size="7", md5Checksum=md5, ownedByMe=False),
                     file_resource(id="mine", name="clip.mp4", size="7", md5Checksum=md5, ownedByMe=True)],
        "other.mp4": [file_resource(id="o", name="other.mp4", size="9", md5Checksum="x", ownedByMe=True)],
        "gone.mp4": [],
    }
    with patch.dict(os.environ, ENV, clear=False):
        drive = drive_with_service(MagicMock())
    drive._list = lambda query, last: [gdrive.GDrive._file_dict(f) for f in
                                       answers[query.split("'")[1]]]

    rows = {r["path"].rsplit("/", 1)[-1]: r for r in drive.verify([str(clip), str(other), str(gone)])}
    assert rows["clip.mp4"]["status"] == "on_drive" and rows["clip.mp4"]["drive_id"] == "mine"
    assert rows["other.mp4"]["status"] == "differs"
    assert rows["gone.mp4"]["status"] == "missing" and "drive_id" not in rows["gone.mp4"]

    answers["clip.mp4"] = answers["clip.mp4"][:1]
    assert drive.verify([str(clip)])[0]["status"] == "shared_copy"


def test_verify_counts_a_file_in_the_shared_drive_folder_it_was_asked_about(tmp_path):
    """Drive sends no ownedByMe for a shared drive, where nobody owns a file."""
    film = tmp_path / "film.mp4"
    film.write_bytes(b"footage")
    there = file_resource(id="s", name="film.mp4", size="7", md5Checksum=hashlib.md5(b"footage").hexdigest(),
                          driveId="team")
    with patch.dict(os.environ, ENV, clear=False):
        drive = drive_with_service(listing({"files": [there]}, {"files": [there]}))
    assert drive.verify([str(film)], folder="Folder_1")[0]["status"] == "on_drive"
    assert drive.verify([str(film)])[0]["status"] == "shared_copy"


def test_share_grants_one_person_and_can_skip_the_email():
    service = MagicMock()
    service.permissions.return_value.create.return_value.execute.return_value = {
        "id": "p1", "role": "writer", "emailAddress": "intern@example.com"}
    with patch.dict(os.environ, ENV, clear=False):
        granted = drive_with_service(service).share("file-1", "intern@example.com", role="writer", notify=False)
    assert granted == {"id": "p1", "role": "writer", "email": "intern@example.com"}
    kwargs = service.permissions.return_value.create.call_args.kwargs
    assert kwargs["body"] == {"type": "user", "role": "writer", "emailAddress": "intern@example.com"}
    assert kwargs["sendNotificationEmail"] is False


def test_share_refuses_an_unknown_role_or_a_non_address_before_calling_drive():
    service = MagicMock()
    with patch.dict(os.environ, ENV, clear=False):
        drive = drive_with_service(service)
    with pytest.raises(ValueError, match="role"):
        drive.share("file-1", "a@example.com", role="owner")
    with pytest.raises(ValueError, match="not an email"):
        drive.share("file-1", "everyone")
    service.permissions.assert_not_called()


def test_access_lists_people_domains_and_links():
    service = MagicMock()
    service.permissions.return_value.list.return_value.execute.return_value = {"permissions": [
        {"id": "1", "type": "user", "role": "owner", "emailAddress": "me@example.com", "displayName": "Me"},
        {"id": "2", "type": "domain", "role": "reader", "domain": "example.com"},
        {"id": "3", "type": "anyone", "role": "reader"}]}
    with patch.dict(os.environ, ENV, clear=False):
        people = drive_with_service(service).access("file-1")
    assert [p["who"] for p in people] == ["me@example.com", "example.com", "anyone with the link"]


def test_access_reads_every_page():
    service = MagicMock()
    service.permissions.return_value.list.return_value.execute.side_effect = [
        {"permissions": [{"id": "1", "type": "user", "role": "writer", "emailAddress": "first@example.com"}],
         "nextPageToken": "page-2"},
        {"permissions": [{"id": "2", "type": "user", "role": "writer", "emailAddress": "last@example.com"}]}]
    with patch.dict(os.environ, ENV, clear=False):
        people = drive_with_service(service).access("file-1")
    assert [p["who"] for p in people] == ["first@example.com", "last@example.com"]
    assert service.permissions.return_value.list.call_args.kwargs["pageToken"] == "page-2"
