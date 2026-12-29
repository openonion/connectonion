"""co gdrive: mkdir, mv and unshare."""

import os
from unittest.mock import MagicMock, patch

import pytest
import typer

from connectonion.cli.commands import gdrive_commands
from tests.unit.test_gdrive import ENV, drive_with_service, file_resource

FOLDER = "application/vnd.google-apps.folder"


def drive_for(service):
    with patch.dict(os.environ, ENV, clear=False):
        return drive_with_service(service)


def service_with(*, folders=(), parents=("old",), permissions=()):
    service = MagicMock()
    files = service.files.return_value
    files.list.return_value.execute.return_value = {"files": list(folders)}
    files.get.return_value.execute.return_value = {"parents": list(parents)}
    files.create.return_value.execute.return_value = file_resource(id="new", name="Raw", mimeType=FOLDER)
    files.update.return_value.execute.return_value = file_resource(id="f1", name="b.pdf")
    service.permissions.return_value.list.return_value.execute.return_value = {"permissions": list(permissions)}
    return service


OWNER = {"id": "p0", "type": "user", "role": "owner", "emailAddress": "me@example.com"}
INTERN = {"id": "p1", "type": "user", "role": "writer", "emailAddress": "Intern@example.com"}


def test_a_folder_is_created_where_it_was_asked_for():
    service = service_with()
    assert drive_for(service).make_folder("Raw", "Folder_1")["id"] == "new"
    body = service.files.return_value.create.call_args.kwargs["body"]
    assert body == {"name": "Raw", "mimeType": FOLDER, "parents": ["Folder_1"]}


def test_running_mkdir_twice_does_not_leave_two_folders():
    service = service_with(folders=[file_resource(id="there", name="Raw", mimeType=FOLDER)])
    with pytest.raises(ValueError, match="there"):
        drive_for(service).make_folder("Raw")
    service.files.return_value.create.assert_not_called()


def test_a_move_leaves_the_old_folder():
    service = service_with(parents=("old",))
    drive_for(service).move("f1", folder="new")
    sent = service.files.return_value.update.call_args.kwargs
    assert (sent["addParents"], sent["removeParents"], sent["body"]) == ("new", "old", {})


def test_a_rename_stays_in_its_folder():
    service = service_with()
    drive_for(service).move("f1", name="b.pdf")
    sent = service.files.return_value.update.call_args.kwargs
    assert sent["body"] == {"name": "b.pdf"} and "addParents" not in sent


def test_unshare_removes_only_that_person_whatever_the_case():
    service = service_with(permissions=[OWNER, INTERN])
    assert drive_for(service).unshare("f1", "intern@example.com")["role"] == "writer"
    assert service.permissions.return_value.delete.call_args.kwargs["permissionId"] == "p1"


@pytest.mark.parametrize("who, why", [("me@example.com", "owns"), ("nobody@example.com", "not on the access list")])
def test_unshare_refuses_the_owner_and_a_stranger(who, why):
    service = service_with(permissions=[OWNER, INTERN])
    with pytest.raises(ValueError, match=why):
        drive_for(service).unshare("f1", who)
    service.permissions.return_value.delete.assert_not_called()


def test_mv_with_nothing_to_do_says_so_before_signing_in(capsys):
    with patch.object(gdrive_commands, "_gdrive") as signed_in, pytest.raises(typer.Exit) as stopped:
        gdrive_commands.handle_gdrive_mv("f1")
    assert stopped.value.exit_code == 2 and "--name" in capsys.readouterr().out
    signed_in.assert_not_called()


def test_mkdir_prints_the_id_a_script_needs(capsys):
    with patch.object(gdrive_commands, "_gdrive", return_value=drive_for(service_with())):
        gdrive_commands.handle_gdrive_mkdir("Raw")
    assert capsys.readouterr().out.splitlines()[0] == "created Raw\tnew"
